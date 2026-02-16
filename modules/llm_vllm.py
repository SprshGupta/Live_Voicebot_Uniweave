# ### llm.py
# from typing import Any
# import time
# import httpx
# from livekit.agents.llm import LLM, LLMStream, ChatContext, ChatChunk, ChoiceDelta, CompletionUsage
# from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS, NOT_GIVEN

# class Custom_vLLM(LLM):
#     def __init__(self, base_url: str):
#         super().__init__()
#         self.url = base_url.rstrip("/") + "/v1/completions"

#     def chat(self, *, chat_ctx: ChatContext, tools=None, conn_options=DEFAULT_API_CONNECT_OPTIONS, parallel_tool_calls=NOT_GIVEN, tool_choice=NOT_GIVEN, extra_kwargs=NOT_GIVEN) -> LLMStream:
#         return _CustomLLMStream(
#             llm=self,
#             chat_ctx=chat_ctx,
#             tools=tools or [],
#             conn_options=conn_options,
#             url=self.url,
#         )

# class _CustomLLMStream(LLMStream):
#     def __init__(
#         self,
#         *,
#         llm: Custom_vLLM,
#         chat_ctx: ChatContext,
#         tools: list[Any],
#         conn_options,
#         url: str,
#     ):
#         super().__init__(llm, chat_ctx=chat_ctx, tools=tools, conn_options=conn_options)
#         self.url = url

#     async def _run(self) -> None:
#         prompt = _chat_ctx_to_prompt(self._chat_ctx)
#         payload = {"prompt": prompt,
#                   "max_tokens": 70}
#         async with httpx.AsyncClient() as client:
#             r = await client.post(self.url, json=payload, timeout=60)
#             r.raise_for_status()
#             data = r.json()

#         # Extract the generated text
#         text = data["choices"][0]["text"].strip()

#         # Extract usage metrics (falling back to zero if missing)
#         usage_info      = data.get("usage", {})
#         prompt_tokens   = usage_info.get("prompt_tokens", 0)
#         completion_tokens = usage_info.get("completion_tokens", 0)
#         total_tokens    = usage_info.get("total_tokens", prompt_tokens + completion_tokens)

#         chunk = ChatChunk(
#             id=str(time.time()),
#             delta=ChoiceDelta(content=text),
#             usage=CompletionUsage(
#                 prompt_tokens=prompt_tokens,
#                 completion_tokens=completion_tokens,
#                 prompt_cached_tokens=0,
#                 cache_creation_tokens=0,
#                 cache_read_tokens=0,
#                 total_tokens=total_tokens,
#             ),
#         )
#         self._event_ch.send_nowait(chunk)
#         self._event_ch.close()

# def _chat_ctx_to_prompt(ctx: ChatContext) -> str:
#     parts = [f"{msg.role}: {msg.content}" for msg in ctx.items]
#     return "\n".join(parts) + "\nassistant:"



# llm.py (patch)
from typing import Any, List, Dict
import time
import json
import httpx
from livekit.agents.llm import LLM, LLMStream, ChatContext, ChatChunk, ChoiceDelta, CompletionUsage
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS, NOT_GIVEN

class Custom_vLLM(LLM):
    def __init__(self, base_url: str):
        super().__init__()
        self.url = base_url.rstrip("/") + "/v1/chat/completions"

    def chat(self, *, chat_ctx: ChatContext, tools=None, conn_options=DEFAULT_API_CONNECT_OPTIONS, parallel_tool_calls=NOT_GIVEN, tool_choice=NOT_GIVEN, extra_kwargs=NOT_GIVEN) -> LLMStream:
        return _CustomLLMStream(
            llm=self,
            chat_ctx=chat_ctx,
            tools=tools or [],
            conn_options=conn_options,
            url=self.url,
        )

class _CustomLLMStream(LLMStream):
    def __init__(
        self,
        *,
        llm: Custom_vLLM,
        chat_ctx: ChatContext,
        tools: list[Any],
        conn_options,
        url: str,
    ):
        super().__init__(llm, chat_ctx=chat_ctx, tools=tools, conn_options=conn_options)
        self.url = url

    async def _run(self) -> None:
        # Build sanitized messages list
        messages = _chat_ctx_to_messages(self._chat_ctx)

        payload = {
            "messages": messages,
            # "max_tokens": 70,
            "stream": False,
        }

        # Debug: log payload (you can remove or reduce verbosity later)
        try:
            payload_debug = json.dumps(payload, ensure_ascii=False)
        except Exception:
            payload_debug = str(payload)

        async with httpx.AsyncClient() as client:
            r = await client.post(self.url, json=payload, timeout=60)
            # If status is not 2xx, log response body to help debugging
            if r.status_code >= 400:
                body_text = r.text
                # Helpful debug output - either log or raise with the body
                raise RuntimeError(f"LLM endpoint returned {r.status_code} for {self.url}\nPayload: {payload_debug}\nResponse body: {body_text}")

            # parse json defensively
            try:
                data = r.json()
            except Exception as e:
                raise RuntimeError(f"Failed to parse JSON from LLM response: {e}\nResponse text: {r.text}")

        # Robust extraction of generated content
        text = ""
        try:
            choices = data.get("choices", []) if isinstance(data, dict) else []
            if choices:
                first = choices[0]
                # chat completion shape: choices[0].message.content (message may be dict or nested)
                msg = first.get("message") if isinstance(first, dict) else None
                if isinstance(msg, dict) and "content" in msg:
                    text = msg["content"]
                elif "text" in first:
                    text = first["text"]
                elif isinstance(first.get("delta"), dict) and "content" in first["delta"]:
                    text = first["delta"]["content"]
                # also accept choices[0].message as a list-of-parts style
                elif isinstance(msg, list):
                    # join parts if provided as [{'type':'text','text':'...'}, ...]
                    parts = []
                    for p in msg:
                        if isinstance(p, dict) and "content" in p:
                            parts.append(p["content"])
                    text = " ".join(parts)
            text = (text or "").strip()
        except Exception:
            text = ""

        # Extract usage metrics safely
        usage_info = (data.get("usage") or {}) if isinstance(data, dict) else {}
        try:
            prompt_tokens = int(usage_info.get("prompt_tokens", 0))
            completion_tokens = int(usage_info.get("completion_tokens", 0))
            total_tokens = int(usage_info.get("total_tokens", prompt_tokens + completion_tokens))
        except Exception:
            prompt_tokens = completion_tokens = total_tokens = 0

        chunk = ChatChunk(
            id=str(time.time()),
            delta=ChoiceDelta(content=text),
            usage=CompletionUsage(
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                prompt_cached_tokens=0,
                cache_creation_tokens=0,
                cache_read_tokens=0,
                total_tokens=total_tokens,
            ),
        )

        self._event_ch.send_nowait(chunk)
        self._event_ch.close()

def _chat_ctx_to_messages(ctx: ChatContext) -> List[Dict[str, str]]:
    """
    Convert ChatContext into a sanitized messages list:
    [{"role":"user"|"assistant"|"system","content":"..."}]
    Ensures both role & content are plain strings.
    """
    msgs: List[Dict[str, str]] = []
    for msg in ctx.items:
        # get role & content safely and coerce to str
        role = getattr(msg, "role", "user")
        content = getattr(msg, "content", "")
        # If role is a custom enum/object, map to simple names:
        # common possible values: "user", "assistant", "system"
        try:
            role_str = str(role).lower()
        except Exception:
            role_str = "user"
        # normalize role names to expected tokens
        if "system" in role_str:
            role_final = "system"
        elif "assistant" in role_str:
            role_final = "assistant"
        else:
            role_final = "user"

        # ensure content is a string
        content_str = "" if content is None else str(content)

        # skip empty content messages
        if content_str.strip() == "":
            continue

        msgs.append({"role": role_final, "content": content_str})
    return msgs
