import asyncio
import logging
import random
from typing import Callable

from sqlalchemy.ext.asyncio import async_sessionmaker, AsyncSession

from app.services.message_sender import MessageSender

from app.llm.client import LLMClient
from app.services.chat_service import process_user_message

logger = logging.getLogger(__name__)


class MessageBatcher:
    """
    Собирает быстрые сообщения от пользователя в батч,
    затем отправляет разом в нейронку.
    Блокирует повторную обработку пока текущий ответ не отправлен + 0.5s кулдаун.

    Во время ожидания конца серии — показывает typing.
    После ответа — таймер на уход из сети (15с бездействия → set_offline).

    Тактика ожидания:
    - После каждого сообщения чекает is_typing_fn(user_id) раз в 0.5с
    - Если пользователь печатает → ждёт
    - Если пришло новое сообщение → добавляет к батчу, ждёт 2с, продолжает чекать
    - Когда печатание прекратилось + 2с тишины → обрабатывает батч
    """

    _OFFLINE_TIMEOUT = 15.0                                                  

    def __init__(
        self,
        sender: MessageSender,
        session_factory: async_sessionmaker[AsyncSession],
        llm_client: LLMClient,
        is_typing_fn: Callable[[int], bool] | None = None,
    ):
        self._sender = sender
        self._session_factory = session_factory
        self._llm_client = llm_client
        self._is_typing_fn = is_typing_fn                                

                                                                                             
        self._pending: dict[int, list[tuple[str, int]]] = {}
                                                                                            
        self._blocked: dict[int, asyncio.Event] = {}
                                                                   
        self._burst_tasks: dict[int, asyncio.Task] = {}
                                                
        self._typing_tasks: dict[int, asyncio.Task] = {}
                                                           
        self._new_msg_events: dict[int, asyncio.Event] = {}
                                                             
        self._queued: dict[int, list[tuple[str, int]]] = {}
                                                                 
        self._offline_timer: asyncio.Task | None = None

    async def submit(self, user_id: int, chat_id: int, text: str) -> None:
        """Отправить сообщение от пользователя в батчер."""
                                                        
        self._cancel_offline_timer()

                                                             
        if user_id in self._blocked and self._blocked[user_id].is_set():
            if user_id not in self._queued:
                self._queued[user_id] = []
            self._queued[user_id].append((text, chat_id))
            logger.debug("User %d is blocked, queued message", user_id)
            return

                                                           
        if user_id not in self._pending:
            self._pending[user_id] = []
                                                                     
            self._new_msg_events[user_id] = asyncio.Event()
                                                      
            self._typing_tasks[user_id] = asyncio.create_task(
                self._show_typing(user_id, chat_id)
            )
                                                         
            self._burst_tasks[user_id] = asyncio.create_task(
                self._await_burst_end(user_id)
            )

        self._pending[user_id].append((text, chat_id))

                                                           
        self._new_msg_events[user_id].set()

    def _cancel_offline_timer(self) -> None:
        """Отменить таймер ухода из сети."""
        if self._offline_timer is not None:
            self._offline_timer.cancel()
            self._offline_timer = None

    def _reset_offline_timer(self) -> None:
        """Запустить таймер: через OFFLINE_TIMEOUT секунд уйти из сети."""
        self._cancel_offline_timer()
        self._offline_timer = asyncio.create_task(self._go_offline_after_timeout())

    async def _go_offline_after_timeout(self) -> None:
        """Подождать OFFLINE_TIMEOUT, затем уйти из сети."""
        try:
            await asyncio.sleep(self._OFFLINE_TIMEOUT)
            if hasattr(self._sender, 'set_offline'):
                await self._sender.set_offline()
                logger.info("Offline timer fired: went OFFLINE after %.0fs of inactivity",
                            self._OFFLINE_TIMEOUT)
        except asyncio.CancelledError:
            pass

    _MAX_TYPING_DURATION = 30.0                                          

    async def _show_typing(self, user_id: int, chat_id: int) -> None:
        """Показывать typing каждые 4 сек пока идёт сбор серии.
        Автоматически останавливается через MAX_TYPING_DURATION секунд, чтобы
        не висеть в 'печатает' бесконечно при багах.
        """
        try:
            deadline = asyncio.get_event_loop().time() + self._MAX_TYPING_DURATION
            while asyncio.get_event_loop().time() < deadline:
                try:
                    await self._sender.send_chat_action(chat_id, "typing")
                except Exception:
                    pass
                await asyncio.sleep(4)
                                                  
            logger.warning("Typing timeout for user %d: stopped after %.0fs",
                           user_id, self._MAX_TYPING_DURATION)
            await self._sender.stop_typing(chat_id)
        except asyncio.CancelledError:
                                                      
            try:
                await self._sender.stop_typing(chat_id)
            except Exception:
                pass

    _MAX_TYPING_WAIT = 60.0                                              

    async def _await_burst_end(self, user_id: int) -> None:
        """Ждёт пока пользователь перестанет печатать, затем обрабатывает батч.

        Polling-цикл (опрос каждые 0.5с):
        - Фаза 1: пока пользователь печатает → ждём (но если новое сообщение — сразу в Фазу 2).
          Есть защита: максимум 60с ожидания, затем форсированная обработка.
        - Фаза 2: пользователь перестал → ждём 2с тишины
          Если за 2с пришло новое сообщение или печатание возобновилось → обратно в Фазу 1
        - Если 2с тишины → обрабатываем батч
        """
        new_msg_event = self._new_msg_events[user_id]                         
        is_typing = self._is_typing_fn
        phase1_deadline = asyncio.get_event_loop().time() + self._MAX_TYPING_WAIT

        try:
            while True:
                                                               
                while is_typing and is_typing(user_id):
                                                                  
                    if asyncio.get_event_loop().time() > phase1_deadline:
                        logger.warning(
                            "User %d: typing wait timeout (%.0fs), forcing processing",
                            user_id, self._MAX_TYPING_WAIT,
                        )
                        break
                    new_msg_event.clear()
                    try:
                        await asyncio.wait_for(new_msg_event.wait(), timeout=0.5)
                                                                 
                        break
                    except asyncio.TimeoutError:
                        pass                    

                                                
                new_msg_event.clear()
                silence_ok = True
                for _ in range(4):                 
                    try:
                        await asyncio.wait_for(new_msg_event.wait(), timeout=0.5)
                                                                                      
                        silence_ok = False
                        break
                    except asyncio.TimeoutError:
                        if is_typing and is_typing(user_id):
                                                                                  
                            silence_ok = False
                            break

                if silence_ok:
                                                                 
                    break
        except asyncio.CancelledError:
            self._cleanup_burst_state(user_id)
            raise

                               
        try:
            items = self._pending.pop(user_id, [])
            if not items:
                return

            texts = [t for (t, _) in items]
            last_chat_id = items[-1][1]                                   
                                                                           
            merged_text = "\n|||\n".join(texts)

            logger.info("Burst ended for user %d: %d messages merged",
                        user_id, len(items))

                                                       
            if user_id not in self._blocked:
                self._blocked[user_id] = asyncio.Event()
            self._blocked[user_id].set()

            try:
                async with self._session_factory() as session:
                    await process_user_message(
                        sender=self._sender,
                        session=session,
                        llm_client=self._llm_client,
                        user_id=user_id,
                        chat_id=last_chat_id,
                        text=merged_text,
                    )
            except Exception as e:
                logger.error("Error processing burst for user %d: %s", user_id, e)
            finally:
                                                    
                await asyncio.sleep(0.5)
                self._blocked[user_id].clear()

                                                                                  
                self._reset_offline_timer()

                                                               
                if user_id in self._queued and self._queued[user_id]:
                    queued = self._queued.pop(user_id, [])
                    logger.debug("User %d: processing %d queued messages",
                                 user_id, len(queued))
                    for qtext, qchat_id in queued:
                        await self.submit(user_id, qchat_id, qtext)
        finally:
                                                              
            self._cleanup_burst_state(user_id)

    def _cleanup_burst_state(self, user_id: int) -> None:
        """Очищает состояние после завершения серии.

        Важно: НЕ чистит если уже стартовала новая серия для того же пользователя.
        Иначе гонка: старый _await_burst_end удалит/отменит состояние нового батча.
        """
                                                      
        if user_id in self._pending:
            return
        if user_id in self._typing_tasks:
            self._typing_tasks[user_id].cancel()
            del self._typing_tasks[user_id]
        if user_id in self._burst_tasks:
            del self._burst_tasks[user_id]
        self._new_msg_events.pop(user_id, None)
