### stt.py
import wave
from io import BytesIO
from typing import Optional
from openai import OpenAI
import os
from dotenv import load_dotenv

from livekit import rtc
from livekit.agents.stt.stt import STT, STTCapabilities, SpeechEvent, SpeechEventType, SpeechData

# Load .env
load_dotenv()

class CustomSTTopenAI(STT[SpeechEvent]):
    def __init__(self, api_key: Optional[str] = None):
        super().__init__(
            capabilities=STTCapabilities(
                streaming=False,
                interim_results=False
            )
        )
        # allow passing the key in, or fallback to OPENAI_API_KEY env var
        key = api_key or os.getenv("OPENAI_API_KEY")
        if not key:
            raise RuntimeError(
                "CustomSTT requires an OpenAI API key; "
                "set OPENAI_API_KEY or pass api_key into constructor"
            )
        # initialize client
        self._client = OpenAI(api_key=key)

    async def _recognize_impl(self, buffer: rtc.AudioFrame, **kwargs) -> SpeechEvent:
        # wrap raw PCM into a WAV buffer
        pcm = bytes(buffer.data)
        wav_io = BytesIO()
        with wave.open(wav_io, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)       # 16‑bit
            wf.setframerate(16000)   # 16 kHz
            wf.writeframes(pcm)
        wav_io.seek(0)

        # call Whisper directly
        resp = self._client.audio.transcriptions.create(
            model="whisper-1",
            file=("audio.wav", wav_io, "audio/wav"),
            # language="hi"  # optional
        )

        text = resp.text or ""

        return SpeechEvent(
            type=SpeechEventType.FINAL_TRANSCRIPT,
            alternatives=[SpeechData(language="en", text=text)],
        )
