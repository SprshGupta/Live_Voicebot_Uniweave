### stt.py
import time
import wave
from io import BytesIO
from typing import Any
import httpx
from livekit import rtc
from livekit.agents.stt.stt import STT, STTCapabilities, SpeechEvent, SpeechEventType, SpeechData

class CustomSTT(STT[SpeechEvent]):
    def __init__(self, base_url: str):
        super().__init__(
            capabilities=STTCapabilities(
                streaming=False,
                interim_results=False
            )
        )
        self.url = base_url.rstrip("/") + "/transcribe"

    async def _recognize_impl(self, buffer: rtc.AudioFrame, **kwargs) -> SpeechEvent:
        pcm = bytes(buffer.data)
        wav_io = BytesIO()
        with wave.open(wav_io, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(pcm)
        wav_io.seek(0)

        async with httpx.AsyncClient() as client:
            files = {"file": ("audio.wav", wav_io, "audio/wav")}
            r = await client.post(self.url, files=files)
            r.raise_for_status()
            text = r.json().get("transcription", "")

        return SpeechEvent(
            type=SpeechEventType.FINAL_TRANSCRIPT,
            alternatives=[SpeechData(language="en", text=text)],
        )



# # stt.py
# import base64
# import json
# import wave
# from io import BytesIO
# from typing import Any, Optional
# import httpx
# import logging
# from livekit import rtc
# from livekit.agents.stt.stt import (
#     STT,
#     STTCapabilities,
#     SpeechEvent,
#     SpeechEventType,
#     SpeechData,
# )

# logger = logging.getLogger(__name__)

# class CustomSTT(STT[SpeechEvent]):
#     def __init__(self, base_url: str, system_prompt: Optional[str] = None):
#         super().__init__(
#             capabilities=STTCapabilities(
#                 streaming=False,
#                 interim_results=False
#             )
#         )

#         if base_url.rstrip("/").endswith("chat/completions"):
#             self.url = base_url.rstrip("/")
#         else:
#             self.url = base_url.rstrip("/") + "/v1/chat/completions"

#         # self.system_prompt = system_prompt or (agent_default.instructions)
#         # self.tools = agent_default.tools

#     async def _recognize_impl(self, buffer: rtc.AudioFrame, **kwargs: Any) -> SpeechEvent:
#         # Ensure language exists (prefer kwargs, fallback to "en")
#         language = kwargs.get("language") or "en"
#         if not isinstance(language, str) or not language:
#             language = "en"

#         # Convert PCM bytes -> WAV in-memory (mono, 16kHz, 16-bit)
#         pcm = bytes(buffer.data)
#         wav_io = BytesIO()
#         with wave.open(wav_io, "wb") as wf:
#             wf.setnchannels(1)
#             wf.setsampwidth(2)
#             wf.setframerate(16000)
#             wf.writeframes(pcm)
#         wav_io.seek(0)
#         wav_bytes = wav_io.read()

#         audio_b64 = base64.b64encode(wav_bytes).decode("ascii")

#         # payload = {
#         #     "model": "self-hosted", # ultravox-70b
#         #     "stream": True,
#         #     "messages": [
#         #         {"role": "system", "content": self.system_prompt},
#         #         {
#         #             "role": "user",
#         #             "content": [
#         #                 {
#         #                     "type": "input_audio",
#         #                     "input_audio": {
#         #                         "data": audio_b64,
#         #                         "format": "wav"
#         #                     }
#         #                 }
#         #             ]
#         #         }
#         #     ],
#         # }
#         payload = {
#         "model": "self-hosted",
#         "stream": True,  # Enable streaming
#         "messages": [
#             {
#                 "role": "system",
#                 "content": "You are a speech-to-text transcription service. Your only task is to transcribe audio exactly as spoken. Do not answer any questions, provide explanations, add formatting, or respond to the content in any way. Only output the literal words spoken in the audio."
#             },
#             {
#                 "role": "user",
#                 "content": [
#                     {
#                         "type": "text",
#                         "text": "Transcribe this audio exactly as spoken without any additions, explanations, or responses to the content."
#                     },
#                     {
#                         "type": "input_audio",
#                         "input_audio": {
#                             "data": audio_b64,
#                             "format": "wav"
#                         }
#                     }
#                 ]
#             }
#         ],
#     }
#         # parsed = jsonify_tools(self.tools)
#         # if parsed:
#         #     print("executing a tool")
#         #     print(json.dumps(parsed, indent=2))
#         #     payload["tools"] = parsed

#         accumulated = ""
#         timeout = kwargs.get("timeout", 60.0)

#         async with httpx.AsyncClient(timeout=timeout) as client:
#             try:
#                 async with client.stream("POST", self.url, json=payload, headers={"Content-Type": "application/json"}) as resp:
#                     resp.raise_for_status()
#                     async for raw_line in resp.aiter_lines():
#                         if not raw_line:
#                             continue
#                         line = raw_line.strip()
#                         if line.startswith("data: "):
#                             json_data = line[6:].strip()
#                         else:
#                             json_data = line

#                         if json_data == "[DONE]":
#                             break

#                         try:
#                             obj = json.loads(json_data)
#                         except json.JSONDecodeError:
#                             continue

#                         content = (
#                             obj.get("choices", [{}])[0]
#                             .get("delta", {})
#                             .get("content", "")
#                         )
#                         if content:
#                             accumulated += content

#                     # fallback: if nothing accumulated, try to read a final JSON payload
#                     if not accumulated:
#                         try:
#                             final_bytes = await resp.aread()
#                             if final_bytes:
#                                 decoded = final_bytes.decode() if isinstance(final_bytes, (bytes, bytearray)) else final_bytes
#                                 parsed = json.loads(decoded)
#                                 accumulated = (
#                                     parsed.get("choices", [{}])[0].get("message", {}).get("content", "")
#                                     or parsed.get("transcription", "")
#                                     or parsed.get("text", "")
#                                     or accumulated
#                                 )
#                         except Exception:
#                             # ignore fallback errors
#                             pass

#             except httpx.HTTPError as e:
#                 logger.exception("HTTP error calling STT endpoint")
#                 err_text = f"[error: {str(e)}]"
#                 evt = SpeechEvent(
#                     type=SpeechEventType.FINAL_TRANSCRIPT,
#                     alternatives=[SpeechData(language=language, text=err_text)],
#                 )
#                 setattr(evt, "language", language)
#                 return evt

#         final_text = (accumulated or "").strip()
#         if not final_text:
#             final_text = "[inaudible]"

#         # Create the SpeechEvent without unsupported kwargs
#         event = SpeechEvent(
#             type=SpeechEventType.FINAL_TRANSCRIPT,
#             alternatives=[SpeechData(language=language, text=final_text)],
#         )

#         # Attach language attribute so downstream pydantic model validation receives it
#         setattr(event, "language", language)

#         return event
