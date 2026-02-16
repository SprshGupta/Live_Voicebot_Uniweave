import os
import struct
from dotenv import load_dotenv
from elevenlabs import VoiceSettings
from elevenlabs.client import ElevenLabs
from livekit.agents.tts.tts import (
    TTS,
    TTSCapabilities,
    ChunkedStream,
    AudioEmitter,
)
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS, APIConnectOptions

load_dotenv()


class CustomTTS_elevenlabs(TTS):
    def __init__(
        self,
        api_key: str = None,
        base_url: str = "https://api.elevenlabs.io",
        # voice_id: str = "JBFqnCBsd6RMkjVDRZzb",
        # model_id: str = "eleven_multilingual_v2",
        voice_id: str = "6JsmTroalVewG1gA6Jmw",
        model_id: str = "eleven_flash_v2_5",
    ):
        super().__init__(
            capabilities=TTSCapabilities(streaming=True),
            sample_rate=24000,
            num_channels=1,
        )

        key = api_key or os.getenv("ELEVENLABS_API_KEY")
        if not key:
            raise RuntimeError(
                "CustomTTS_elevenlabs requires an ElevenLabs API key; "
                "set ELEVENLABS_API_KEY or pass api_key into constructor"
            )

        self._client = ElevenLabs(api_key=key, base_url=base_url)
        self.voice_id = voice_id
        self.model_id = model_id

    def synthesize(
        self,
        text: str,
        *,
        conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS,
        use_wav: bool = True,
    ) -> ChunkedStream:
        return _CustomTTSStream(
            tts=self,
            input_text=text,
            conn_options=conn_options,
            client=self._client,
            voice_id=self.voice_id,
            model_id=self.model_id,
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
        voice_id: str,
        model_id: str,
        use_wav: bool,
    ):
        super().__init__(tts=tts, input_text=input_text, conn_options=conn_options)
        self.text = input_text
        self.client = client
        self.voice_id = voice_id
        self.model_id = model_id
        self.use_wav = use_wav

    async def _run(self, emitter: AudioEmitter) -> None:
        # call ElevenLabs streaming API
        response = self.client.text_to_speech.stream(
            voice_id=self.voice_id,
            output_format="pcm_24000",
            text=self.text,
            model_id=self.model_id,
            voice_settings=VoiceSettings(
                stability=0.0,
                similarity_boost=1.0,
                style=0.0,
                use_speaker_boost=True,
                speed=1.0,
            ),
        )

        mime_type = "audio/wav" if self.use_wav else "audio/L16"
        emitter.initialize(
            request_id="",  # ElevenLabs stream doesn’t expose request_id
            sample_rate=self._tts.sample_rate,
            num_channels=self._tts.num_channels,
            mime_type=mime_type,
            stream=True,
        )
        emitter.start_segment(segment_id="")

        # optional wav header
        if self.use_wav:
            emitter.push(
                _build_wav_header(
                    sample_rate=self._tts.sample_rate,
                    num_channels=self._tts.num_channels,
                )
            )

        # push each PCM chunk from ElevenLabs
        for chunk in response:
            if chunk:
                emitter.push(chunk)


def _build_wav_header(sample_rate: int, num_channels: int) -> bytes:
    bits_per_sample = 16
    byte_rate = sample_rate * num_channels * bits_per_sample // 8
    block_align = num_channels * bits_per_sample // 8
    data_size = 0xFFFFFFFF  # unknown -> streaming
    riff_size = data_size + 36
    return struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        riff_size & 0xFFFFFFFF,
        b"WAVE",
        b"fmt ",
        16,  # PCM fmt chunk size
        1,   # PCM format
        num_channels,
        sample_rate,
        byte_rate,
        block_align,
        bits_per_sample,
        b"data",
        data_size & 0xFFFFFFFF,
    )
