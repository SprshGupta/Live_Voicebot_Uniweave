import os
import time
import asyncio
import openai
from dotenv import load_dotenv
from typing import Any

from livekit.agents.llm import (
    LLM,
    LLMStream,
    ChatContext,
    ChatChunk,
    ChoiceDelta,
    CompletionUsage,
)
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS, NOT_GIVEN

load_dotenv()
openai.api_key = os.getenv("OPENAI_API_KEY")
# print(os.getenv("OPENAI_API_KEY"))


class CustomOpenAILLM(LLM):
    def __init__(self, model: str = "gpt-4o-mini", api_key: str | None = None):
        super().__init__()
        openai.api_key = api_key or openai.api_key
        self._model_name = model # self.model = model

    def chat(
        self,
        *,
        chat_ctx: ChatContext,
        tools: list[Any] = None,
        conn_options = DEFAULT_API_CONNECT_OPTIONS,
        parallel_tool_calls = NOT_GIVEN,
        tool_choice = NOT_GIVEN,
        extra_kwargs = NOT_GIVEN
    ) -> LLMStream:
        return _CustomOpenAIStream(
            llm=self,
            chat_ctx=chat_ctx,
            tools=tools or [],
            conn_options=conn_options,
            model=self._model_name # model=self.model,
        )


class _CustomOpenAIStream(LLMStream):
    def __init__(
        self,
        *,
        llm: CustomOpenAILLM,
        chat_ctx: ChatContext,
        tools: list[Any],
        conn_options,
        model: str
    ):
        super().__init__(llm, chat_ctx=chat_ctx, tools=tools, conn_options=conn_options)
        self._model_name = model # self.model = model

    async def _run(self) -> None:
        # Build list of messages for OpenAI
        messages = []
        for msg in self._chat_ctx.items:
            # ensure content is a str
            content = (
                "".join(msg.content)
                if isinstance(msg.content, (list, tuple))
                else str(msg.content)
            )
            messages.append({"role": msg.role, "content": content})

        # Run the blocking call in a threadpool
        loop = asyncio.get_event_loop()
        sync_resp = await loop.run_in_executor(
            None,
            lambda: openai.chat.completions.create(
                model=self._model_name, # model=self.model,
                messages=messages,
                temperature=0.7,
            )
        )

        # Extract the full reply
        text = sync_resp.choices[0].message.content

        # Send a single ChatChunk back to LiveKit
        chunk = ChatChunk(
            id=str(time.time()),
            delta=ChoiceDelta(content=text),
            usage=CompletionUsage(
                prompt_tokens=0,
                completion_tokens=len(text),
                prompt_cached_tokens=0,
                cache_creation_tokens=0,
                cache_read_tokens=0,
                total_tokens=len(text),
            ),
        )
        self._event_ch.send_nowait(chunk)
        self._event_ch.close()

