# Live Voicebot (LiveKit Realtime)

A config-driven, real-time **phone voice agent** built on LiveKit Agents. It answers SIP/Twilio calls, loads each tenant's prompt, voice and tools from Redis, and talks through speech-to-speech models (Ultravox or Azure OpenAI Realtime).

![Python](https://img.shields.io/badge/python-3.11-3776AB?logo=python&logoColor=white) ![LiveKit Agents](https://img.shields.io/badge/LiveKit%20Agents-1.3-1f1f1f) ![Redis](https://img.shields.io/badge/Redis-config%20store-DC382D?logo=redis&logoColor=white) ![Docker](https://img.shields.io/badge/Docker-ready-2496ED?logo=docker&logoColor=white)

---

## Table of Contents

- [Overview](#overview)
- [Key Features](#key-features)
- [Tech Stack](#tech-stack)
- [Architecture](#architecture)
- [Directory Structure](#directory-structure)
- [File Reference](#file-reference)
- [Getting Started](#getting-started)
- [How to Run](#how-to-run)
- [Usage](#usage)
- [Configuration](#configuration)
- [Deployment](#deployment)
- [Troubleshooting / Notes](#troubleshooting--notes)
- [Credits](#credits)

---

## Overview

This is a **multi-tenant voice-bot worker**. One deployment serves many voice agents, and each is configured from a dashboard and stored in Redis. When a phone call reaches a LiveKit room over SIP, the worker does the following:

1. Reads the **called number** (`sip.trunkPhoneNumber`) and looks up which tenant owns it in Redis.
2. Loads that tenant's **system prompt, greeting, agent name, gender, language, voice, model choice and HTTP tools**.
3. Builds the tools **dynamically** from their JSON definitions, compiling them into LiveKit `function_tool`s at runtime.
4. Starts a **speech-to-speech session** (Ultravox Realtime or Azure OpenAI Realtime) and greets the caller.
5. On hang-up, sends **per-turn latency and token metrics plus the transcript** to a logging endpoint.

It suits use cases such as customer-support hotlines, where non-developers configure the agents.

## Key Features

- **Speech-to-speech (V2V) realtime models**, chosen per tenant:
  - `Ultravox-Realtime` (`fixie-ai/ultravox`, the default)
  - `Azure-Realtime` (`gpt-realtime`)
  - `Azure-Realtime-mini` (`gpt-realtime-mini`)
- **Per-tenant configuration from Redis.** This covers the prompt, greeting (with a `{{name}}` placeholder), `{{Today's Date}}` injection, agent persona (name, gender, language) and voice.
- **Dynamic tool generation** (`tool_helper.py`, `gen_config.py`). Each JSON tool definition (HTTP method, base URL, headers, parameters) is turned into Python source code and registered as a LiveKit function tool.
- **Multi-stage call flows.** The "callstages" mode expands into several agents with a generic `transfer_to_stage` hand-off tool. Mono-prompt mode is also supported.
- **SIP / Twilio aware.** It reads the caller and trunk numbers from the SIP participant attributes.
- **Text input inside a call.** Data packets on the `lk.conversation` topic are injected as user turns.
- **Observability.** For each turn it records STT, LLM and TTS timings, TTFT/TTFB, token counts and tool calls. On shutdown it posts a JSON log (metrics + transcript) to `LOGGER_URL`.
- **Call-start webhook.** When a call starts, it POSTs the room name and phone number to `WEBHOOK_URL`.
- **Voice preview generator** (`realtime_voice.py`). It creates sample WAVs for each Azure Realtime voice.
- **Pluggable custom components** in `modules/`: custom STT, LLM and TTS adapters (vLLM, OpenAI-compatible, ElevenLabs PCM, pass-through LLM) for cascaded pipelines.

## Tech Stack

| Layer | Technology |
|---|---|
| Agent framework | LiveKit Agents 1.3 (`livekit-agents`, `livekit-api`) |
| Realtime models | Ultravox (`livekit-plugins-ultravox`), Azure OpenAI Realtime (`livekit-plugins-openai`) |
| VAD / turn-taking | Silero VAD (`livekit-plugins-silero`), server VAD |
| Telephony | LiveKit SIP (Twilio trunk) |
| Config store | Redis |
| Tool calls | `httpx` (generated async HTTP tools) |
| Audio | numpy, soundfile, resampy, audiolab |
| Telemetry | LiveKit `UsageCollector`, custom metrics averager, OpenTelemetry (via LiveKit) |
| Runtime | Python 3.11, Docker |

## Architecture

```mermaid
flowchart LR
    Caller(("📞 Caller")) -->|PSTN| Twilio[Twilio SIP trunk]
    Twilio --> LK[LiveKit Cloud / Server<br/>SIP → room]
    LK -->|job dispatch| W["agent.py worker<br/>agent_name=indigo-voice-bot"]

    W -->|"twilio:&lt;number&gt; → email"| R[(Redis)]
    W -->|"data_gen(email)"| GC[gen_config.py<br/>prompt · greeting · voice · tools]
    GC --> R
    GC --> TH[tool_helper.py<br/>JSON → function_tool code]

    W --> SM[indigo_bot/session_manager.py]
    SM -->|Ultravox-Realtime| UV[Ultravox API]
    SM -->|Azure-Realtime / mini| AZ[Azure OpenAI Realtime]

    TH -->|HTTP tool calls| API[Tenant APIs<br/>TOOL_BASE_URL]
    W -->|call start| WH[WEBHOOK_URL]
    W -->|on shutdown: metrics + transcript| LOG[LOGGER_URL]
```

**Call lifecycle (`entrypoint` in `agent.py`)**

1. The worker connects to the room (audio only) and waits for the SIP participant.
2. It maps the trunk number to an email key in Redis. If there is no match, it uses the job metadata `email`, then a hard-coded default.
3. `data_gen()` loads the tenant JSON, builds the instructions and compiles the tools. `MyAgent` `exec`s the generated tool code.
4. The worker POSTs `{roomName, phoneNo}` to `WEBHOOK_URL`.
5. `create_session_and_components()` builds the `AgentSession` for the chosen realtime model.
6. It appends the persona, room ID and phone number to the instructions, starts the session and plays the greeting.
7. A shutdown callback collects the turn metrics, usage summary and transcript, then calls `dump_logs()` to send them to `LOGGER_URL`.

## Directory Structure

```text
.
├── agent.py                  # ▶ Main LiveKit worker: SIP lookup, Redis config, session start, metrics dump
├── Agent_Working.py          # Default fallback Agent (`agent_default`) + its instructions; imported by agent.py
├── agent_old.py              # Legacy version of the worker (not used; kept for reference)
├── gen_config.py             # Loads tenant config from Redis; builds prompts, stages and tool code (`data_gen`)
├── tool_helper.py            # Turns JSON tool definitions into async `function_tool` source (GET/POST/…)
├── realtime_voice.py         # ▶ Utility: generates preview WAVs for Azure Realtime voices → voice_samples_mini/
├── indigo_bot/               # Runtime helpers used by agent.py
│   ├── session_manager.py    #   prewarm (Silero VAD) + AgentSession factory per realtime model + event handlers
│   ├── metrics_tracker.py    #   TurnTracker: per-turn STT/LLM/TTS latency and token metrics
│   ├── utils.py              #   Tool-call counters, transcript formatting, dump_logs → LOGGER_URL
│   ├── logger.py             #   Shared logger
│   └── __init__.py
├── modules/                  # Custom LiveKit components for cascaded (STT → LLM → TTS) pipelines
│   ├── stt.py / stt_openai.py            # Custom STT adapters (self-hosted / OpenAI)
│   ├── llm.py / llm_openai.py / llm_vllm.py / openai_vllm.py / llm_pass.py   # Custom LLM adapters
│   ├── tts.py / tts_elevenlabs.py / elabs_pcm_gen.py                         # Custom TTS adapters
│   ├── metrics_class.py      #   MetricsAverager (averages of collected metrics)
│   ├── conv_turn.py          #   ConversationTurn data class
│   └── uv_custom.py          #   JSON / schema helpers for Ultravox tool schemas
├── voice_samples/            # Preview WAV per voice (alloy, ash, ballad, coral, echo, sage, shimmer, verse)
├── voice_samples_mini/       # Same voices generated with the mini realtime model
├── livekit-agents/           # Vendored copy of the LiveKit Agents source (reference; runtime uses the pip package)
├── livekit-plugins/          # Vendored copies of 38 LiveKit plugins (reference; runtime uses pip packages)
├── requirements.txt          # Pinned dependencies (livekit-agents 1.3.12, plugins, redis, torch, …)
├── env.example               # Environment variable template
├── Dockerfile                # python:3.11-slim image; downloads model files then runs `agent.py dev`
├── VERSIONUNIWEAVE           # Deployment version tag (0.0.5)
└── version.txt               # Version tag (0.0.12)
```

## File Reference

| File | Purpose | How / when to run |
|---|---|---|
| ▶ `agent.py` | The LiveKit worker; the entry point for every call | `python agent.py download-files` (once), then `python agent.py dev` (dev) or `python agent.py start` (prod) |
| ▶ `realtime_voice.py` | Generates a sample WAV per Azure Realtime voice | `python realtime_voice.py` (needs the Azure env vars) |
| `Agent_Working.py` | Fallback agent used when no tenant config is found | Imported by `agent.py` |
| `gen_config.py` | `data_gen()`: Redis → prompt, greeting, persona, voice, model config, tools | Imported |
| `tool_helper.py` | Code generator for HTTP tools | Imported by `gen_config.py` |
| `indigo_bot/session_manager.py` | `prewarm()` loads Silero VAD; `create_session_and_components()` selects the realtime model | Imported |
| `indigo_bot/utils.py` | `dump_logs()` and the metric helpers that POST to `LOGGER_URL` | Imported |
| `modules/*` | Custom STT/LLM/TTS classes for cascaded mode | Imported when needed |
| `agent_old.py` | Previous worker implementation | Not used |
| `Dockerfile` | Container build | `docker build -t live-voicebot .` |

## Getting Started

### Prerequisites

- **Python 3.11**
- A **LiveKit** server or LiveKit Cloud project, with a **SIP trunk** (e.g. Twilio) and a dispatch rule pointing to the agent `indigo-voice-bot`
- A **Redis** instance holding the tenant configs
- An API key for at least one realtime model: **Ultravox** (default) or **Azure OpenAI Realtime**

### Install

```bash
git clone https://github.com/SprshGupta/Live_Voicebot_Uniweave.git
cd Live_Voicebot_Uniweave

python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### Environment variables

```bash
cp env.example .env
```

These are the variables the code actually reads:

| Variable | Required | Description |
|---|---|---|
| `LIVEKIT_URL` | ✅ | LiveKit server WebSocket URL |
| `LIVEKIT_API_KEY` / `LIVEKIT_API_SECRET` | ✅ | LiveKit credentials |
| `REDIS_HOST` / `REDIS_PORT` / `REDIS_PASSWORD` | ✅ | Redis holding the tenant configs and the `twilio:<number>` → email mappings |
| `ULTRAVOX_API_KEY` | for Ultravox | Ultravox realtime API key (default model) |
| `AZURE_OPENAI_ENDPOINT` / `AZURE_OPENAI_API_KEY` | for Azure | Azure OpenAI resource |
| `AZURE_OPENAI_DEPLOYMENT` / `AZURE_OPENAI_DEPLOYMENT_MINI` | for Azure | Realtime deployment names (defaults: `gpt-realtime`, `gpt-realtime-mini`) |
| `AZURE_OPENAI_API_VERSION` | optional | Defaults to `2024-10-01-preview` |
| `TOOL_BASE_URL` | for tools | Base URL used by the generated HTTP tools |
| `WEBHOOK_URL` | optional | Receives `{roomName, phoneNo}` when a call starts |
| `LOGGER_URL` | optional | Receives the metrics + transcript JSON at the end of each call |
| `OPENAI_API_KEY`, `ELEVENLABS_API_KEY`, `CUSTOM_OPENAI_ENDPOINT` | optional | Used by the custom adapters in `modules/` |

> `env.example` also lists keys for Groq, Sarvam, Smallest-AI and other providers that the current code does not read.

## How to Run

### Local (development)

```bash
# 1. Download model files used by plugins (Silero VAD, turn detector)
python agent.py download-files

# 2. Start the worker in dev mode (auto-reload, connects to LIVEKIT_URL)
python agent.py dev
```

**Other LiveKit CLI modes:**

| Command | What it does |
|---|---|
| `python agent.py start` | Production mode |
| `python agent.py console` | Talks to the agent from your terminal |
| `python agent.py connect --room <name>` | Joins a specific room |

### Docker

```bash
docker build -t live-voicebot .
docker run --env-file .env live-voicebot
# CMD: python agent.py download-files && python agent.py dev
```

### Generate voice previews

```bash
python realtime_voice.py      # writes voice_samples_mini/<voice>_<gender>.wav
```

## Usage

### Tenant config in Redis

**Phone number mapping** (string key):

```text
twilio:<digits of the Twilio number>  →  <tenant email>
```

**Tenant config** (a JSON string under a key containing the email). The fields read by `data_gen()` are:

```jsonc
{
  "config": {
    "systemPrompt": "… {{Today's Date}} …",
    "greetingMessage": "Hi {{name}}, how can I help?",
    "voice": "coral",
    "variables": { "AGENT_NAME": "Asha", "GENDER": "female", "DEFAULT_LANGUAGE": "English" },
    "agent": { "name": "…", "user": { "email": "…", "organization": "<orgId>" } }
    // + tool definitions and optional call stages (isMonoPrompt / callstages)
  },
  "model_config": { "stt": "Ultravox-Realtime | Azure-Realtime | Azure-Realtime-mini", "llm": "…", "tts": "…" }
}
```

### Text messages during a call

Publish a data packet on topic **`lk.conversation`** with the text as payload. The agent treats it as user input and replies.

### End-of-call log payload (POST to `LOGGER_URL`)

```jsonc
{
  "metaMap": { "room_name": "…", "mobile_number": "…", "start_time": "…", "end_time": "…" },
  "model_metrics": { "usage_summary": {…}, "averages_summary": {…} },
  "turn_metrics": { "total_turns": 5, "turns": [ { "stt": {…}, "llm": {…}, "tts": {…}, "total_latency": 0.9, "tool_calls": [] } ] },
  "transcript": [ { "user": "…", "assistant": "…" } ],
  "all_counts": {…}, "counts_by_turn": {…}, "orgId": "…"
}
```

## Configuration

| Where | What |
|---|---|
| `.env` | Credentials and endpoints (see above) |
| Redis tenant JSON | Prompt, greeting, persona, voice, tools, call stages, `model_config.stt` (which realtime model) |
| `indigo_bot/session_manager.py` | Realtime model parameters: Ultravox sample rates and default voice; Azure server-VAD threshold `0.9`, prefix `300 ms`, silence `500 ms` |
| `agent.py` → `WorkerOptions(agent_name=...)` | Dispatch name `indigo-voice-bot` (must match your LiveKit dispatch rule) |

## Deployment

- `Dockerfile` builds a single image from `python:3.11-slim` with the audio system libraries. It installs the LiveKit packages and runs `download-files` followed by `dev`.
- For production, change the CMD to `python agent.py start`.
- `VERSIONUNIWEAVE` and `version.txt` are version tags kept by hand.

## Troubleshooting / Notes

- **No tenant found.** If neither Redis nor the job metadata provides an email, `agent.py` uses a hard-coded default email. `data_gen()` then tries `./saudia_default.json`, which is **not in the repo**, so add it or make sure the Redis mapping exists.
- **Only realtime models are wired up.** `create_session_and_components()` forces any unknown `stt` value to `Ultravox-Realtime`. The cascaded adapters in `modules/` aren't used by the current session factory.
- **`exec` of tool code.** Tool definitions from Redis are compiled and executed in-process, so treat Redis as trusted input only.
- **Vendored LiveKit sources.** `livekit-agents/` and `livekit-plugins/` are reference copies. Imports resolve to the pip packages pinned in `requirements.txt`.
- **Legacy files.** `agent_old.py` is unused. `Agent_Working.py` is still imported for the fallback agent.
- **Hard-coded fallbacks.** A default phone number and Azure endpoint are hard-coded in `agent.py` and `session_manager.py`. Always set the environment variables explicitly.

## Credits

- [LiveKit Agents](https://github.com/livekit/agents) (Apache-2.0). The vendored copies in `livekit-agents/` and `livekit-plugins/` come from this project.
- [Ultravox](https://www.ultravox.ai/) and [Azure OpenAI Realtime](https://learn.microsoft.com/azure/ai-services/openai/realtime-audio-quickstart) speech-to-speech models.
