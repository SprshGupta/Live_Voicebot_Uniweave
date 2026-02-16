from .logger import get_logger
from .metrics_tracker import TurnTracker, MetricsAverager
from .utils import map_speech_to_session, increment_session_turn, get_all_counts, get_tool_counts_by_turn
from livekit.agents import AgentSession
import os
import uuid

import numpy as np
import livekit.plugins.openai as openai_plugin
from datetime import datetime

TODAY_DATE = datetime.now().strftime("%Y-%m-%d")
logger = get_logger(__name__)

from livekit import agents
import json
import asyncio
import random
from livekit.agents import Agent
from livekit.plugins.ultravox.realtime import RealtimeModel
from openai.types.beta.realtime.session import TurnDetection
from livekit.plugins import openai
from livekit.plugins import azure
import torch
# from livekit.plugins.silero.vad import VAD
from livekit.plugins.silero import VAD as silero
VAD = silero.load(
    min_speech_duration=0.1,
    min_silence_duration=1.2,
    activation_threshold=0.5,
    sample_rate=16000,
    force_cpu=True,
)
def prewarm(proc):
    proc.userdata["vad"] = VAD

async def create_session_and_components(ctx, stt_end, llm_end, tts_end, model_voice="coral"):
    """
    Create STT, TTS, LLM and AgentSession objects.
    Returns: (session, stt, tts, llm, turn_tracker, averages_collector, ctx, two_tier, stt_end, v2v)
    """
    # local imports used for parsing/logging in exception block
    import json
    import traceback
    try:
        # parse metadata (keep same behavior)
        meta = {}
        raw_meta = ctx.job.metadata
        if raw_meta == "":
            meta = {}
        else:
            meta = json.loads(raw_meta)

        if not stt_end:
            stt_end = "Ultravox-Realtime"
        if llm_end == "":
            llm_end = "Self-Hosted"
        if tts_end == "":
            tts_end = "Self-Hosted"

        # ----- Initialize all variables up-front to avoid UnboundLocalError -----
        session = None
        stt = None
        llm = None
        tts = None
        my_agent = Agent(instructions="", tools=[])
        turn_tracker = TurnTracker()
        averages_collector = MetricsAverager()
        two_tier = ""
        v2v = ""

        if stt_end not in ["Ultravox-Realtime", "Azure-Realtime", "Azure-Realtime-mini"]:
            stt_end = "Ultravox-Realtime"

        if stt_end == "Ultravox-Realtime":
            stt = "Utravox-Realtime"
            tts = "dummy"
            session = AgentSession(
                allow_interruptions=True,
                vad=ctx.proc.userdata["vad"],
                llm=RealtimeModel(
                    model="fixie-ai/ultravox",
                    voice= model_voice or "Riya-Hindi-Urdu",
                    api_key=os.getenv("ULTRAVOX_API_KEY", ""),
                    base_url="https://api.ultravox.ai/api",
                    input_sample_rate=16000,
                    output_sample_rate=24000,
                    http_session=None,
                ),
                tts=tts
            )
            v2v = "yes"

        elif stt_end == "Azure-Realtime":
            stt = "Azure-Realtime"
            tts = "dummy"
            session = AgentSession(
                llm=openai.realtime.RealtimeModel.with_azure(
                    turn_detection=TurnDetection(
                        type="server_vad",
                        threshold=0.9,
                        prefix_padding_ms=300,
                        silence_duration_ms=500,
                        create_response=True,
                        interrupt_response=True,
                    ),
                    azure_deployment=os.getenv("AZURE_OPENAI_DEPLOYMENT", "gpt-realtime"),
                    azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT", "https://realtime-ai-sweden-resource.cognitiveservices.azure.com"),
                    api_key=os.getenv("AZURE_OPENAI_API_KEY", ""),
                    api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-01-preview"),
                    voice=model_voice,
                    # voice="ash",
                    # voice="coral",
                )
            )
            v2v = "yes"

        elif stt_end == "Azure-Realtime-mini":
            stt = "Azure-Realtime-mini"
            tts = "dummy"
            session = AgentSession(
                llm=openai.realtime.RealtimeModel.with_azure(
                    turn_detection=TurnDetection(
                        type="server_vad",
                        threshold=0.9,
                        prefix_padding_ms=300,
                        silence_duration_ms=500,
                        create_response=True,
                        interrupt_response=True,
                    ),
                    azure_deployment=os.getenv("AZURE_OPENAI_DEPLOYMENT_MINI", "gpt-realtime-mini"),
                    azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT", "https://realtime-ai-sweden-resource.cognitiveservices.azure.com"),
                    api_key=os.getenv("AZURE_OPENAI_API_KEY", ""),
                    api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-01-preview"),
                    voice=model_voice,
                )
            )
            v2v = "yes"

        else:
            raise ValueError(f"Unsupported STT endpoint: {stt_end}")
            
    except Exception as e:
        logger.exception("entrypoint error: %s", e)
        traceback.print_exc()
        raise

    return session, stt, tts, llm, turn_tracker, averages_collector, ctx, two_tier, stt_end, v2v
    
def register_event_handlers(session, ctx, turn_tracker, averages_collector, usage_collector):
    """
    Registers handlers for metrics_collected and function_tools_executed and returns nothing.
    `usage_collector` is expected to be a metrics.UsageCollector instance from livekit.agents.metrics.
    """
    from livekit.agents.metrics import STTMetrics, LLMMetrics, TTSMetrics, EOUMetrics
    from livekit.agents import FunctionToolsExecutedEvent

    @session.on("metrics_collected")
    def _on_metrics_collected(mtrcs):
        usage_collector.collect(mtrcs.metrics)
        averages_collector.collect(mtrcs.metrics)

        if isinstance(mtrcs.metrics, STTMetrics):
            session_id = ctx.room.name
            speech_id = getattr(mtrcs.metrics, 'speech_id', str(uuid.uuid4()))
            map_speech_to_session(speech_id, session_id)
            increment_session_turn(session_id)
            transcription = ""
            if hasattr(session, 'history') and session.history:
                try:
                    items = session.history.to_dict().get('items', [])
                    for item in reversed(items):
                        if item.get('type') == 'message' and item.get('role') == 'user':
                            transcription = " ".join(item.get('content', []))
                            break
                except Exception:
                    pass
            turn_tracker.record_stt(speech_id, mtrcs.metrics, transcription)

        elif isinstance(mtrcs.metrics, LLMMetrics):
            session_id = ctx.room.name
            speech_id = getattr(mtrcs.metrics, 'speech_id', None)
            if speech_id:
                map_speech_to_session(speech_id, session_id)
            response = ""
            if hasattr(session, 'history') and session.history:
                try:
                    items = session.history.to_dict().get('items', [])
                    for item in reversed(items):
                        if item.get('type') == 'message' and item.get('role') == 'assistant':
                            content = " ".join(item.get('content', []))
                            if content and content.strip():
                                response = content
                                break
                except Exception:
                    pass
            if not response and hasattr(mtrcs, 'response'):
                response = mtrcs.response
            if not response and hasattr(mtrcs, 'data') and mtrcs.data:
                try:
                    if isinstance(mtrcs.data, dict):
                        response = mtrcs.data.get('response', '')
                    elif isinstance(mtrcs.data, str):
                        response = mtrcs.data
                except:
                    pass
            speech_id = getattr(mtrcs.metrics, 'speech_id', str(uuid.uuid4()))
            turn_tracker.record_llm(speech_id, mtrcs.metrics, response)

        elif isinstance(mtrcs.metrics, TTSMetrics):
            synthesized_text = ""
            if hasattr(session, 'history') and session.history:
                try:
                    items = session.history.to_dict().get('items', [])
                    for item in reversed(items):
                        if item.get('type') == 'message' and item.get('role') == 'assistant':
                            content = " ".join(item.get('content', []))
                            if content and content.strip():
                                synthesized_text = content
                                break
                except:
                    pass
            if not synthesized_text and hasattr(mtrcs, 'synthesized_text'):
                synthesized_text = mtrcs.synthesized_text
            if not synthesized_text and hasattr(mtrcs, 'data') and mtrcs.data:
                try:
                    if isinstance(mtrcs.data, dict):
                        synthesized_text = mtrcs.data.get('synthesized_text', '') or mtrcs.data.get('text', '')
                    elif isinstance(mtrcs.data, str):
                        synthesized_text = mtrcs.data
                except:
                    pass
            speech_id = getattr(mtrcs.metrics, 'speech_id', str(uuid.uuid4()))
            turn_tracker.record_tts(speech_id, mtrcs.metrics, synthesized_text)

        elif isinstance(mtrcs.metrics, EOUMetrics):
            speech_id = getattr(mtrcs.metrics, 'speech_id', str(uuid.uuid4()))
            turn_tracker.record_eou(speech_id, mtrcs.metrics)

    @session.on("function_tools_executed")
    def on_function_tools_executed(event):
        # logger.info("=== TOOL EXECUTION EVENT ===")
        # logger.info("Tools executed: %d", len(event.function_calls))
        for i, (call, output) in enumerate(event.zipped()):
            logger.info("Tool %d: %s with args: %s", i+1, call.name, call.arguments)
        turn_tracker.record_tool_calls(event.function_calls, event.function_call_outputs)
        # logger.info("=== END TOOL EXECUTION EVENT ===")
