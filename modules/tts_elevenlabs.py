# import struct
# import httpx
# from livekit.agents.tts.tts import TTS, TTSCapabilities, ChunkedStream, AudioEmitter
# from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS, APIConnectOptions

# class CustomTTS(TTS):
#     def __init__(self, base_url: str):
#         super().__init__(
#             capabilities=TTSCapabilities(streaming=True),
#             sample_rate=24000,
#             num_channels=1,
#         )
#         # point at the new /speak endpoint
#         self.url = base_url.rstrip("/") + "/speak"

#     def synthesize(
#         self,
#         text: str,
#         *,
#         conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS,
#         use_wav: bool = True  # 🔁 Toggle WAV or PCM
#     ) -> ChunkedStream:
#         return _CustomTTSStream(
#             tts=self,
#             input_text=text,
#             conn_options=conn_options,
#             url=self.url,
#             use_wav=use_wav,
#         )

# class _CustomTTSStream(ChunkedStream):
#     def __init__(
#         self,
#         *,
#         tts: TTS,
#         input_text: str,
#         conn_options: APIConnectOptions,
#         url: str,
#         use_wav: bool,
#     ):
#         super().__init__(tts=tts, input_text=input_text, conn_options=conn_options)
#         self.text = input_text
#         self.url = url
#         self.use_wav = use_wav

#     async def _run(self, emitter: AudioEmitter) -> None:
#         # match the server’s TTSRequest model
#         payload = {
#             "text": self.text,
#             "language": "en",      # fixed default; change if you want per-call
#             "chunk_size": 20       # fixed default; change if you want per-call
#         }

#         async with httpx.AsyncClient() as client:
#             async with client.stream("POST", self.url, json=payload) as response:
#                 response.raise_for_status()

#                 # choose MIME and whether to prepend a WAV header
#                 mime_type = "audio/wav" if self.use_wav else "audio/L16"
#                 emitter.initialize(
#                     request_id=response.headers.get("X-Request-Id", ""),
#                     sample_rate=self._tts.sample_rate,
#                     num_channels=self._tts.num_channels,
#                     mime_type=mime_type,
#                     stream=True
#                 )
#                 emitter.start_segment(segment_id="")

#                 if self.use_wav:
#                     emitter.push(
#                         _build_wav_header(
#                             sample_rate=self._tts.sample_rate,
#                             num_channels=self._tts.num_channels
#                         )
#                     )

#                 # stream every chunk through the emitter
#                 async for chunk in response.aiter_bytes():
#                     emitter.push(chunk)


# def _build_wav_header(sample_rate: int, num_channels: int) -> bytes:
#     bits_per_sample = 16
#     byte_rate = sample_rate * num_channels * bits_per_sample // 8
#     block_align = num_channels * bits_per_sample // 8
#     data_size = 0xFFFFFFFF  # unknown length (streaming)
#     riff_size = data_size + 36
#     return struct.pack(
#         "<4sI4s4sIHHIIHH4sI",
#         b'RIFF',
#         riff_size & 0xFFFFFFFF,
#         b'WAVE',
#         b'fmt ',
#         16,      # pcm fmt chunk size
#         1,       # audio format = PCM
#         num_channels,
#         sample_rate,
#         byte_rate,
#         block_align,
#         bits_per_sample,
#         b'data',
#         data_size & 0xFFFFFFFF
#     )



import struct
import os
from elevenlabs import VoiceSettings
from elevenlabs.client import ElevenLabs
from livekit.agents.tts.tts import TTS, TTSCapabilities, ChunkedStream, AudioEmitter
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS, APIConnectOptions
from dotenv import load_dotenv
load_dotenv()

class CustomTTS_elevenlabs(TTS):
    def __init__(
        self,
        api_key: str = None,
        base_url: str = "https://api.in.residency.elevenlabs.io"
    ):
        super().__init__(
            capabilities=TTSCapabilities(streaming=True),
            sample_rate=24000,
            num_channels=1,
        )
        # allow passing the key in, or fallback to ELEVENLABS_API_KEY env var
        key = api_key or os.getenv("ELEVENLABS_API_KEY")
        if not key:
            raise RuntimeError(
                "CustomTTS requires an ElevenLabs API key; "
                "set ELEVENLABS_API_KEY or pass api_key into constructor"
            )

        # instantiate the ElevenLabs client with your key
        self._client = ElevenLabs(api_key=key, base_url=base_url)

    def synthesize(
        self,
        text: str,
        *,
        conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS,
        use_wav: bool = True
    ) -> ChunkedStream:
        return _CustomTTSStream(
            tts=self,
            input_text=text,
            conn_options=conn_options,
            client=self._client,
            use_wav=use_wav,
        )

class _CustomTTSStream(ChunkedStream):
    def __init__(
        self,
        *,
        tts: TTS,
        input_text: str,
        conn_options: APIConnectOptions,
        client: ElevenLabs,
        use_wav: bool,
    ):
        super().__init__(tts=tts, input_text=input_text, conn_options=conn_options)
        self.text = input_text
        self.client = client
        self.use_wav = use_wav

    async def _run(self, emitter: AudioEmitter) -> None:
        # call ElevenLabs streaming API directly
        response = self.client.text_to_speech.stream(
            voice_id="JBFqnCBsd6RMkjVDRZzb",           # your chosen voice
            output_format="pcm_24000",                # raw 24 kHz PCM
            text=self.text,
            model_id="eleven_multilingual_v2",
            voice_settings=VoiceSettings(
                stability=0.0,
                similarity_boost=1.0,
                style=0.0,
                use_speaker_boost=True,
                speed=1.0,
            ),
        )

        # initialize the emitter exactly as before
        mime_type = "audio/wav" if self.use_wav else "audio/L16"
        emitter.initialize(
            request_id="",  # ElevenLabs stream doesn’t set X-Request-Id
            sample_rate=self._tts.sample_rate,
            num_channels=self._tts.num_channels,
            mime_type=mime_type,
            stream=True,
        )
        emitter.start_segment(segment_id="")

        # prepend WAV header if requested
        if self.use_wav:
            emitter.push(
                _build_wav_header(
                    sample_rate=self._tts.sample_rate,
                    num_channels=self._tts.num_channels,
                )
            )

        # push every chunk from ElevenLabs
        for chunk in response:
            if chunk:
                emitter.push(chunk)

def _build_wav_header(sample_rate: int, num_channels: int) -> bytes:
    bits_per_sample = 16
    byte_rate = sample_rate * num_channels * bits_per_sample // 8
    block_align = num_channels * bits_per_sample // 8
    data_size = 0xFFFFFFFF  # unknown length -> streaming
    riff_size = data_size + 36
    return struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        riff_size & 0xFFFFFFFF,
        b"WAVE",
        b"fmt ",
        16,      # PCM fmt chunk size
        1,       # PCM format
        num_channels,
        sample_rate,
        byte_rate,
        block_align,
        bits_per_sample,
        b"data",
        data_size & 0xFFFFFFFF,
    )
