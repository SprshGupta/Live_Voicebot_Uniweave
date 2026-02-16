### tts.py
import struct
import httpx
from livekit.agents.tts.tts import TTS, TTSCapabilities, ChunkedStream, AudioEmitter
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS, APIConnectOptions

class CustomTTS(TTS):
    def __init__(self, base_url: str):
        super().__init__(
            capabilities=TTSCapabilities(streaming=True),
            sample_rate=24000,
            num_channels=1,
        )
        self.url = base_url.rstrip("/") + "/speak"

    def synthesize(self, text: str, *, conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS) -> ChunkedStream:
        return _CustomTTSStream(tts=self, input_text=text, conn_options=conn_options, url=self.url)

class _CustomTTSStream(ChunkedStream):
    def __init__(self, *, tts: TTS, input_text: str, conn_options: APIConnectOptions, url: str):
        super().__init__(tts=tts, input_text=input_text, conn_options=conn_options)
        self.text = input_text
        self.url = url

    async def _run(self, emitter: AudioEmitter) -> None:
        payload = {"text": self.text, "language": "en", "chunk_size": 20}
        async with httpx.AsyncClient() as client:
            async with client.stream("POST", self.url, json=payload) as response:
                response.raise_for_status()
                emitter.initialize(
                    request_id=response.headers.get("X-Request-Id", ""),
                    sample_rate=self._tts.sample_rate,
                    num_channels=self._tts.num_channels,
                    mime_type="audio/wav",
                    stream=True
                )
                emitter.start_segment(segment_id="")
                emitter.push(_build_wav_header(sample_rate=24000, num_channels=1))
                async for chunk in response.aiter_bytes():
                    emitter.push(chunk)


def _build_wav_header(sample_rate: int, num_channels: int) -> bytes:
    bits_per_sample = 16
    byte_rate = sample_rate * num_channels * bits_per_sample // 8
    block_align = num_channels * bits_per_sample // 8
    data_size = 0xFFFFFFFF
    riff_size = data_size + 36
    return struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b'RIFF', riff_size & 0xFFFFFFFF, b'WAVE', b'fmt ', 16, 1,
        num_channels, sample_rate, byte_rate, block_align,
        bits_per_sample, b'data', data_size & 0xFFFFFFFF
    )