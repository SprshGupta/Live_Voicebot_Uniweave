### llm.py
from typing import Any
import time
import httpx
from livekit.agents.llm import LLM, LLMStream, ChatContext, ChatChunk, ChoiceDelta, CompletionUsage
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS, NOT_GIVEN

class CustomLLM(LLM):
    def __init__(self, base_url: str):
        super().__init__()
        self.url = base_url.rstrip("/") + "/generate"

    def chat(self, *, chat_ctx: ChatContext, tools=None, conn_options=DEFAULT_API_CONNECT_OPTIONS, parallel_tool_calls=NOT_GIVEN, tool_choice=NOT_GIVEN, extra_kwargs=NOT_GIVEN) -> LLMStream:
        return _CustomLLMStream(
            llm=self,
            chat_ctx=chat_ctx,
            tools=tools or [],
            conn_options=conn_options,
            url=self.url,
        )

class _CustomLLMStream(LLMStream):
    def __init__(self, *, llm: CustomLLM, chat_ctx: ChatContext, tools: list[Any], conn_options, url: str):
        super().__init__(llm, chat_ctx=chat_ctx, tools=tools, conn_options=conn_options)
        self.url = url

    async def _run(self) -> None:
        prompt = _chat_ctx_to_prompt(self._chat_ctx)
        payload = {"prompt": prompt}
        async with httpx.AsyncClient() as client:
            r = await client.post(self.url, json=payload, timeout=60)
            r.raise_for_status()
            body = r.json()

        chunk = ChatChunk(
            id=str(time.time()),
            delta=ChoiceDelta(content=body.get("text", "").strip()),
            usage=CompletionUsage(
                prompt_tokens=0,
                completion_tokens=len(body.get("text", "")),
                prompt_cached_tokens=0,
                cache_creation_tokens=0,
                cache_read_tokens=0,
                total_tokens=len(body.get("text", "")),
            ),
        )
        self._event_ch.send_nowait(chunk)
        self._event_ch.close()


def _chat_ctx_to_prompt(ctx: ChatContext) -> str:
    parts = [f"{msg.role}: {msg.content}" for msg in ctx.items]
    return "\n".join(parts) + "\nassistant:"