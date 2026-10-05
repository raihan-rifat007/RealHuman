import asyncio
from dataclasses import dataclass
from typing import Any

import aiohttp

from app.config import settings


@dataclass
class ChoiceMessage:
    content: str | None
    role: str
    tool_calls: list[dict[str, Any]] | None = None


@dataclass
class CompletionResponse:
    choices: list[dict[str, Any]]
    usage: dict[str, int] | None

    @property
    def first_choice_message(self) -> ChoiceMessage:
        if not self.choices:
            raise RuntimeError("LLM returned empty choices")
        msg = self.choices[0].get("message", {})
        return ChoiceMessage(
            content=msg.get("content"),
            role=msg.get("role", "assistant"),
            tool_calls=msg.get("tool_calls"),
        )

    @property
    def prompt_tokens(self) -> int:
        if self.usage:
            return self.usage.get("prompt_tokens", 0)
        return 0

    @property
    def completion_tokens(self) -> int:
        if self.usage:
            return self.usage.get("completion_tokens", 0)
        return 0


class LLMClient:
    def __init__(self):
        self._session: aiohttp.ClientSession | None = None
        self._headers: dict[str, str] = {
            "Authorization": f"Bearer {settings.api_key}",
            "Content-Type": "application/json",
        }

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(headers=self._headers)
        return self._session

    async def chat_completion(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = settings.llm_max_tokens,
        temperature: float = 0.9,
        model: str | None = None,
        provider_order: list[str] | None = None,
        timeout_seconds: float = 120,
    ) -> CompletionResponse:
        session = await self._get_session()

        if provider_order is None:
            provider_order = [settings.provider]

        payload: dict[str, Any] = {
            "model": model or settings.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if provider_order:
            payload["provider"] = {
                "order": provider_order,
                "allow_fallbacks": True,
            }
        else:
                                                                                  
            payload["provider"] = {"allow_fallbacks": True}
        if tools:
            payload["tools"] = tools

        url = f"{settings.base_url.rstrip('/')}/chat/completions"

        for attempt in range(3):
            try:
                async with session.post(url, json=payload, timeout=aiohttp.ClientTimeout(total=timeout_seconds)) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        if "choices" not in data or not data["choices"]:
                            raise RuntimeError(f"LLM API returned malformed response: {data}")
                        return CompletionResponse(
                            choices=data["choices"],
                            usage=data.get("usage"),
                        )
                    if resp.status in (429, 502, 503, 504):
                        wait = 2 ** attempt
                        await asyncio.sleep(wait)
                        continue
                    error_body = await resp.text()
                    raise RuntimeError(f"LLM API error {resp.status}: {error_body}")
            except asyncio.TimeoutError:
                if attempt < 2:
                    await asyncio.sleep(2 ** attempt)
                    continue
                raise RuntimeError("LLM API timeout after 3 retries")
            except aiohttp.ClientError as e:
                if attempt < 2:
                    await asyncio.sleep(2 ** attempt)
                    continue
                raise RuntimeError(f"LLM API connection error: {e}")

        raise RuntimeError("LLM API failed after 3 retries")

    async def close(self):
        if self._session is not None and not self._session.closed:
            await self._session.close()
