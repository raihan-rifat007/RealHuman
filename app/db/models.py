from datetime import datetime

from sqlalchemy import BIGINT, BOOLEAN, INTEGER, LargeBinary, REAL, TEXT, TIMESTAMP, BigInteger, Column, ForeignKey
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.sql import func


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    banned: Mapped[bool] = mapped_column(BOOLEAN, nullable=False, default=False)
    username: Mapped[str | None] = mapped_column(TEXT, nullable=True, comment="юзернейм в тг (@handle)")
    first_name: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    last_name: Mapped[str | None] = mapped_column(TEXT, nullable=True)


class UserBehavior(Base):
    __tablename__ = "user_behaviors"

    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id", ondelete="CASCADE"), primary_key=True)
    behavior_summary: Mapped[str | None] = mapped_column(TEXT, nullable=True, comment="краткое описание поведения пользователя")
    preferences: Mapped[str | None] = mapped_column(TEXT, nullable=True, comment="предпочтения пользователя (стиль, темы, требования)")
    last_proactive_check: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True), nullable=True)
    last_activity_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True), nullable=True)
    total_interactions: Mapped[int] = mapped_column(INTEGER, nullable=False, default=0)
    rating: Mapped[float | None] = mapped_column(REAL, nullable=True, comment="оценка пользователя нейронкой 0-10")
    detected_gender: Mapped[str | None] = mapped_column(TEXT, nullable=True, comment="определённый пол: male/female/unknown")
    nsfw_allowed: Mapped[bool] = mapped_column(BOOLEAN, nullable=False, default=False, comment="разрешена ли отправка NSFW контента")
    writing_style: Mapped[str | None] = mapped_column(TEXT, nullable=True, comment="анализ стиля письма пользователя (JSON): эмодзи, ошибки, длина сообщений")
    style_adaptations: Mapped[str | None] = mapped_column(TEXT, nullable=True, comment="адаптации под стиль и жалобы пользователя (JSON): что подстраиваем, от чего отказались")
    sympathy: Mapped[float | None] = mapped_column(REAL, nullable=True, default=65.0, comment="симпатия вики к пользователю 0-100")
    sympathy_ban_until: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True), nullable=True, comment="до когда вика заблокировала пользователя (игнор)")
    last_proactive_sent_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True), nullable=True, comment="когда в последний раз отправлено проактивное сообщение")
    last_proactive_message_text: Mapped[str | None] = mapped_column(TEXT, nullable=True, comment="текст последнего проактивного сообщения (для дедупликации)")
    last_nudge_sent_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True), nullable=True, comment="когда отправлен 'че не пишешь?' (грустный nudge)")
    updated_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False)
    role: Mapped[str] = mapped_column(TEXT, nullable=False)
    content: Mapped[str] = mapped_column(TEXT, nullable=False)
    content_compressed: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, comment="ZSTD-сжатое содержимое (когда compressed=True)")
    compressed: Mapped[bool] = mapped_column(BOOLEAN, nullable=False, default=False, comment="сжато ли содержимое через ZSTD")
    tokens: Mapped[int] = mapped_column(INTEGER, nullable=False, default=0)
    tool_call_id: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    tool_name: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    collapsed: Mapped[bool] = mapped_column(BOOLEAN, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)


class ScheduledMessage(Base):
    __tablename__ = "scheduled_messages"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False)
    text: Mapped[str] = mapped_column(TEXT, nullable=False)
    send_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), nullable=False)
    sent: Mapped[bool] = mapped_column(BOOLEAN, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
