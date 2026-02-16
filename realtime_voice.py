import os
import asyncio
import json
import base64
import websockets
from dotenv import load_dotenv
from pathlib import Path

load_dotenv()

# Azure OpenAI credentials from .env
# AZURE_OPENAI_ENDPOINT=https://your-resource.openai.azure.com
# AZURE_OPENAI_API_KEY=your-api-key
# AZURE_OPENAI_DEPLOYMENT=gpt-4o-realtime-preview

ENDPOINT = os.getenv("AZURE_OPENAI_ENDPOINT")
API_KEY = os.getenv("AZURE_OPENAI_API_KEY")
DEPLOYMENT = os.getenv("AZURE_OPENAI_DEPLOYMENT_MINI", "gpt-realtime-mini")
API_VERSION = "2024-10-01-preview"

VOICES = {
    "alloy": "female",
    "ash": "male",
    "ballad": "female",
    "coral": "female",
    "echo": "male",
    "sage": "female",
    "shimmer": "female",
    "verse": "male",
}

SAMPLE_TEXT = "Hello! I am a voice sample for Azure OpenAI Realtime. This is how I sound when I speak naturally in a conversation."

OUTPUT_DIR = "voice_samples_mini"


async def generate_voice_sample(voice: str, gender: str):
    """Generate a voice sample using Azure OpenAI Realtime API via WebSocket."""

    # Build WebSocket URL
    host = ENDPOINT.replace("https://", "").replace("http://", "").rstrip("/")
    ws_url = (
        f"wss://{host}/openai/realtime"
        f"?api-version={API_VERSION}"
        f"&deployment={DEPLOYMENT}"
    )

    headers = {
        "api-key": API_KEY,
    }

    print(f"Generating sample for: {voice} ({gender})...")

    try:
        async with websockets.connect(ws_url, additional_headers=headers) as ws:
            # Configure session with the voice
            session_config = {
                "type": "session.update",
                "session": {
                    "modalities": ["text", "audio"],
                    "voice": voice,
                    "input_audio_format": "pcm16",
                    "output_audio_format": "pcm16",
                    "turn_detection": None,
                },
            }
            await ws.send(json.dumps(session_config))

            # Wait for session.updated confirmation
            while True:
                msg = json.loads(await ws.recv())
                if msg["type"] == "session.updated":
                    break

            # Send a conversation item with text input
            conversation_item = {
                "type": "conversation.item.create",
                "item": {
                    "type": "message",
                    "role": "user",
                    "content": [
                        {
                            "type": "input_text",
                            "text": f"Please say the following exactly: '{SAMPLE_TEXT}'",
                        }
                    ],
                },
            }
            await ws.send(json.dumps(conversation_item))

            # Request a response
            response_create = {
                "type": "response.create",
                "response": {
                    "modalities": ["text", "audio"],
                },
            }
            await ws.send(json.dumps(response_create))

            # Collect audio chunks
            audio_chunks = []
            while True:
                msg = json.loads(await ws.recv())

                if msg["type"] == "response.audio.delta":
                    audio_data = base64.b64decode(msg["delta"])
                    audio_chunks.append(audio_data)

                elif msg["type"] == "response.done":
                    break

                elif msg["type"] == "error":
                    print(f"  Error for {voice}: {msg.get('error', {}).get('message', 'Unknown error')}")
                    return

            if audio_chunks:
                raw_audio = b"".join(audio_chunks)
                filename = f"{voice}_{gender}.wav"
                filepath = os.path.join(OUTPUT_DIR, filename)
                save_as_wav(raw_audio, filepath)
                print(f"  Saved: {filepath}")
            else:
                print(f"  No audio received for {voice}")

    except Exception as e:
        print(f"  Failed for {voice}: {e}")


def save_as_wav(pcm_data: bytes, filepath: str, sample_rate=24000, channels=1, bits_per_sample=16):
    """Save raw PCM16 audio data as a WAV file."""
    import struct

    data_size = len(pcm_data)
    byte_rate = sample_rate * channels * bits_per_sample // 8
    block_align = channels * bits_per_sample // 8

    with open(filepath, "wb") as f:
        # WAV header
        f.write(b"RIFF")
        f.write(struct.pack("<I", 36 + data_size))
        f.write(b"WAVE")
        # fmt chunk
        f.write(b"fmt ")
        f.write(struct.pack("<I", 16))              # chunk size
        f.write(struct.pack("<H", 1))                # PCM format
        f.write(struct.pack("<H", channels))
        f.write(struct.pack("<I", sample_rate))
        f.write(struct.pack("<I", byte_rate))
        f.write(struct.pack("<H", block_align))
        f.write(struct.pack("<H", bits_per_sample))
        # data chunk
        f.write(b"data")
        f.write(struct.pack("<I", data_size))
        f.write(pcm_data)


async def main():
    # Create output directory
    Path(OUTPUT_DIR).mkdir(parents=True, exist_ok=True)

    # Validate env vars
    if not ENDPOINT or not API_KEY:
        print("Error: Please set AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_API_KEY in your .env file")
        print("\nExample .env:")
        print("  AZURE_OPENAI_ENDPOINT=https://your-resource.openai.azure.com")
        print("  AZURE_OPENAI_API_KEY=your-api-key")
        print("  AZURE_OPENAI_DEPLOYMENT=gpt-4o-realtime-preview")
        return

    print(f"Output directory: {OUTPUT_DIR}/")
    print(f"Endpoint: {ENDPOINT}")
    print(f"Deployment: {DEPLOYMENT}")
    print(f"API Version: {API_VERSION}")
    print(f"Voices to generate: {len(VOICES)}")
    print("-" * 50)

    # Generate samples sequentially to avoid rate limits
    for voice, gender in VOICES.items():
        await generate_voice_sample(voice, gender)

    print("-" * 50)
    print("Done! Check the voice_samples_mini/ directory.")


if __name__ == "__main__":
    asyncio.run(main())