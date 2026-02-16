# llm_passthrough.py
import time
import re
import logging
from typing import Any, Optional
import httpx

from livekit.agents.llm import (
    LLM,
    LLMStream,
    ChatContext,
    ChatChunk,
    ChoiceDelta,
    CompletionUsage,
)
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS, NOT_GIVEN

logger = logging.getLogger(__name__)

# allow ASCII + Devanagari + common whitespace
RE_ALLOWED = re.compile(r"[^\u0009\u000A\u000D\u0020-\u007E\u0900-\u097F]")


def _sanitize_for_tts(text: str) -> str:
    """Remove exotic chars and markup; collapse whitespace."""
    if not text:
        return ""
    # strip unsupported characters
    text = RE_ALLOWED.sub("", text)
    # remove angle-bracketed content (basic SSML/HTML safety)
    text = re.sub(r"<[^>]+>", "", text)
    # normalize whitespace
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _normalize_to_str(value: Any) -> str:
    """
    Convert various possible types to a single string.
    - str -> returned as-is
    - list/tuple -> join elements recursively with newline
    - dict -> try common keys then fallback to str(dict)
    - None -> ""
    - other -> str(value)
    """
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        parts = []
        for v in value:
            s = _normalize_to_str(v)
            if s:
                parts.append(s)
        return "\n".join(parts)
    if isinstance(value, dict):
        for k in ("content", "text", "reply"):
            if k in value:
                return _normalize_to_str(value[k])
        # fallback to joining values if they're simple
        vals = []
        for k, v in value.items():
            s = _normalize_to_str(v)
            if s:
                vals.append(f"{k}: {s}")
        if vals:
            return "\n".join(vals)
        return str(value)
    return str(value)


def _chat_ctx_to_latest_user(ctx: ChatContext) -> str:
    """
    Extract the most recent user-visible text from a ChatContext and always return a string.
    Handles different shapes where msg.content may be str, list, dict, etc.
    """
    try:
        items = getattr(ctx, "items", None) or []
        # prefer the most recent user role
        for msg in reversed(items):
            role = getattr(msg, "role", None)
            content = getattr(msg, "content", None)
            if role and str(role).lower() == "user":
                return _normalize_to_str(content)
        # fallback: join all messages into a conversation string
        parts = []
        for msg in items:
            role = getattr(msg, "role", "unknown")
            content = _normalize_to_str(getattr(msg, "content", ""))
            if content:
                parts.append(f"{role}: {content}")
        return "\n".join(parts)
    except Exception as e:
        logger.exception("Failed to extract user text from ChatContext: %r", e)
        return _normalize_to_str(getattr(ctx, "items", ctx))


class PassthroughLLM(LLM):
    """
    LLM-compatible passthrough that can be passed to AgentSession(llm=...).

    - If base_url is provided, POST {"prompt": "<prompt>"} to base_url.rstrip('/') + "/generate"
      and expects JSON { "text": "<reply>" } or {"reply": "..."} or plain text response.
    - If base_url is None, echoes the latest user message (sanitized for TTS).
    - Handles chunked/listed message content and always returns a safe string.
    """

    def __init__(self, base_url: Optional[str] = None, timeout: float = 15.0):
        super().__init__()
        self.base_url = base_url.rstrip("/") + "/generate" if base_url else None
        self.timeout = float(timeout)

    def chat(
        self,
        *,
        chat_ctx: ChatContext,
        tools=None,
        conn_options=DEFAULT_API_CONNECT_OPTIONS,
        parallel_tool_calls=NOT_GIVEN,
        tool_choice=NOT_GIVEN,
        extra_kwargs=NOT_GIVEN,
    ) -> LLMStream:
        return _PassthroughLLMStream(
            llm=self,
            chat_ctx=chat_ctx,
            tools=tools or [],
            conn_options=conn_options,
            url=self.base_url,
        )


class _PassthroughLLMStream(LLMStream):
    def __init__(
        self,
        *,
        llm: PassthroughLLM,
        chat_ctx: ChatContext,
        tools: list[Any],
        conn_options,
        url: Optional[str],
    ):
        super().__init__(llm, chat_ctx=chat_ctx, tools=tools, conn_options=conn_options)
        self.url = url
        self._llm = llm

    async def _run(self) -> None:
        # Extract the latest user text safely
        user_text = _chat_ctx_to_latest_user(self._chat_ctx)
        if not isinstance(user_text, str):
            user_text = _normalize_to_str(user_text)

        # decide reply
        if not user_text or not user_text.strip():
            reply = "I missed that. Could you repeat please?"
        elif "[inaudible]" in user_text.lower():
            reply = "I missed that. Could you repeat please?"
        else:
            sanitized = _sanitize_for_tts(user_text)
            reply = sanitized

            # if remote generator configured, call it and prefer its reply
            if self.url:
                payload = {"prompt": user_text}
                try:
                    async with httpx.AsyncClient(timeout=self._llm.timeout) as client:
                        r = await client.post(self.url, json=payload)
                        r.raise_for_status()
                        # try JSON then fallback to text
                        try:
                            body = r.json()
                            if isinstance(body, dict):
                                text = body.get("text") or body.get("reply") or ""
                                if text:
                                    reply = _sanitize_for_tts(text)
                                else:
                                    # no text key, use raw text body
                                    reply = _sanitize_for_tts(r.text)
                            else:
                                # non-dict JSON -> treat as text
                                reply = _sanitize_for_tts(r.text)
                        except Exception:
                            # non-json response
                            reply = _sanitize_for_tts(r.text)
                except Exception as e:
                    # on any failure, log and fall back to sanitized echo
                    logger.debug("Remote LLM call failed, using echo. error=%s", e)

        # Emit a single ChatChunk and close the stream
        try:
            chunk = ChatChunk(
                id=str(time.time()),
                delta=ChoiceDelta(content=reply),
                usage=CompletionUsage(
                    prompt_tokens=0,
                    completion_tokens=len(reply),
                    prompt_cached_tokens=0,
                    cache_creation_tokens=0,
                    cache_read_tokens=0,
                    total_tokens=len(reply),
                ),
            )
            self._event_ch.send_nowait(chunk)
        except Exception:
            logger.exception("Failed to emit chat chunk")
        finally:
            try:
                self._event_ch.close()
            except Exception:
                pass
