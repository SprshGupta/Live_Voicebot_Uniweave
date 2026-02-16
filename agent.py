from sys import settrace
import traceback
from datetime import datetime
from indigo_bot.logger import get_logger
from indigo_bot.session_manager import prewarm, create_session_and_components, register_event_handlers
from indigo_bot.metrics_tracker import TurnTracker
from indigo_bot.utils import get_all_counts, get_tool_counts_by_turn, map_speech_to_session, increment_session_turn, dump_logs, format_transcript

from livekit.agents import JobContext, WorkerOptions, cli, AutoSubscribe
from livekit.agents.metrics import UsageCollector
from livekit.agents.voice.room_io import RoomInputOptions
# from livekit.plugins import noise_cancellation

from Agent_Working import agent_default
import os
import json
from gen_config import data_gen
from livekit.agents import Agent, RunContext
from livekit.agents.llm import function_tool
import httpx
##############
from livekit.protocol.models import DataPacket ####
from livekit.agents.voice.agent_session import AgentSession
from livekit.agents.voice.background_audio import BackgroundAudioPlayer, AudioConfig
import asyncio
import requests

from dotenv import load_dotenv
load_dotenv()

api_key    = os.getenv("LIVEKIT_API_KEY")
api_secret = os.getenv("LIVEKIT_API_SECRET")
url        = os.getenv("LIVEKIT_URL")
webhook_url = os.getenv("WEBHOOK_URL")

from typing import Optional, Dict, Any, Tuple, Union
TODAY_DATE = datetime.now().strftime("%Y-%m-%d")

logger = get_logger(__name__)


class MyAgent(Agent):
    def __init__(self, templates: dict, *args, **kwargs):
        super().__init__(*args, **kwargs)
        new_tools = []
        for tool_name, entry in templates.items():
            code_str = entry["function"]
            safe_globals = {
                "function_tool": function_tool,
                "RunContext": RunContext,
                "httpx": httpx,
                "Optional": Optional,
                "Dict": Dict,
                "Union": Union,
                "Any": Any,
                "Tuple": Tuple,
                "Session": AgentSession,
                "__builtins__": __builtins__,
            }
            ns: dict = {}
            exec(code_str, safe_globals, ns)
            tool_fn = ns.get(tool_name)
            if not tool_fn:
                raise RuntimeError(
                    f"Expected function `{tool_name}` not found after exec()"
                )
            new_tools.append(tool_fn)
        self._pending_tools = new_tools


async def entrypoint(ctx: JobContext):
    HOST = os.getenv("REDIS_HOST", "")
    PORT = os.getenv("REDIS_PORT", 6379)
    PASSWORD = os.getenv("REDIS_PASSWORD", "")
    time_entry = datetime.now()

    try:
        import redis
        import re
        
        print(f"🔍 Room name: {ctx.room.name}")

        raw_meta = ctx.job.metadata or "{}"
        meta = json.loads(raw_meta)

        # ================ STEP 1: CONNECT & GET TWILIO NUMBER FROM SIP ATTRIBUTES ================
        # Connect first to read participant SIP attributes (same as original code order)
        await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)
        participant = await ctx.wait_for_participant()

        attrs = participant.attributes or {}
        print(f"🔍 SIP participant attributes: {attrs}")

        # YOUR Twilio number (the number that received or made the call)
        twilio_number = attrs.get("sip.trunkPhoneNumber")
        # The caller's / callee's phone number  
        caller_number = attrs.get("sip.phoneNumber")

        print(f"📞 Twilio number (sip.trunkPhoneNumber): {twilio_number}")
        print(f"📞 Caller number (sip.phoneNumber): {caller_number}")

        # phone_no = caller's number (used for logging, instructions, webhook)

        phone_no = caller_number or meta.get("mobile_number", "+16282147905")
        # phone_no = caller_number or meta.get("mobile_number", " +12792773575")

        # ================ STEP 2: LOOKUP TWILIO NUMBER → EMAIL IN REDIS ================
        email = None
        try:
            r = redis.Redis(
                host=HOST,
                port=PORT,
                password=PASSWORD,
                decode_responses=True
            )

            if twilio_number:
                clean_twilio = ''.join(c for c in twilio_number if c.isdigit())
                print(f"🔍 Looking up Twilio number in Redis: twilio:{clean_twilio}")

                email = r.get(f"twilio:{clean_twilio}") or r.get(clean_twilio)

                if email:
                    print(f"✅ Found Twilio→Email mapping: twilio:{clean_twilio} → {email}")
                else:
                    print(f"❌ No Redis mapping for Twilio number: {clean_twilio}")
            else:
                print("⚠️  No Twilio number in SIP attributes")

        except Exception as e:
            print(f"⚠️  Redis error: {e}")

        # ================ STEP 3: FALLBACKS ================
        if not email:
            email = meta.get("email")
            if email:
                print(f"📧 Fallback email from metadata: {email}")

        if not email:
            # email = "agam.arora@aionos.ai" 
            email = "d3@gmail.com"
            # email = "sparsh@uniweave.com"
            # email = "agam12@gmail.com"
            # email = "upsource.sa@aionos.ai"
            # email = "accor@aionos.a"
            # email = "manoj@gmail.com"
            print(f"⚠️  Using default email: {email}")

        print(f"🎯 Final: TwilioNumber={twilio_number}, CallerPhone={phone_no}, Email={email}")
        # ================ END OF MAPPING ================

        agent_name = ""
        gender = ""
        default_lang = "English"
        model_voice = ""
        orgID = ""
        stt_end = ""
        llm_end = ""
        tts_end = ""
        all_configs = {}
        
        if email != "":
            chosen_key, extracted_email, systemPrompt, greetingMessage, templates, user_name, agent_name, gender, default_lang, orgID, model_config, all_configs, model_voice = data_gen(HOST, PORT, PASSWORD, EMAIL_KEY=email)
            stt_end = model_config.get("stt", "")
            llm_end = model_config.get("llm", "")
            tts_end = model_config.get("tts", "")

            if "{{Today's Date}}" in systemPrompt:
                systemPrompt = systemPrompt.replace("{{Today's Date}}", TODAY_DATE)

            if templates != "":
                agent_final = MyAgent(templates=templates, instructions=systemPrompt)

                if getattr(agent_final, "_pending_tools", None):
                    try:
                        await agent_final.update_tools(agent_final.tools + agent_final._pending_tools)
                        delattr(agent_final, "_pending_tools")
                    except Exception as exc:
                        print("Failed to update tools:", exc)
                        raise
            else:
                agent_final = Agent(instructions=systemPrompt)
        else:
            agent_final = agent_default
            greetingMessage = "Welcome to Indigo, how can I assist you today? For your security this call is being recorded"

        # NOTE: ctx.connect() and wait_for_participant() already done in STEP 1 above
        # DO NOT call them again

        # 3. Agent Configuration - Webhook
        rn = ctx.room.name
        payload_list = {"roomName": rn, "phoneNo": phone_no}
        try:
            response = requests.post(webhook_url, json=payload_list)
            print("Status:", response.status_code)
            print("Response:", response.json())
        except Exception as e:
            print("Error:", e)

        # Build session components
        session, stt, tts, llm, turn_tracker, averages_collector, ctx, two_tier, stt_end, v2v = await create_session_and_components(ctx, stt_end, llm_end, tts_end, model_voice)

        @ctx.room.on("data_received")
        def on_data_received(data_packet: DataPacket):
            try:
                message_content = data_packet.data.decode("utf-8")
                topic = data_packet.topic or "no-topic"
                participant = data_packet.participant
                try:
                    payload = json.loads(data_packet.data.decode("utf-8"))
                except json.JSONDecodeError:
                    payload = {}
                    pass
 
                if topic == "lk.conversation":
                    logger.info(
                        "💬 CONVERSATION DATA RECEIVED",
                        extra={
                            "room": ctx.room.name,
                            "topic": topic,
                            "conversation_data": message_content,
                        },
                    )
                    
                    async def process_text_message():
                        try:
                            await session.generate_reply(user_input=message_content)
                        except Exception as e:
                            logger.exception(f"Error processing text message: {e}")
                    
                    asyncio.create_task(process_text_message())
                    
            except Exception as e:
                logger.exception(f"Error handling data packet: {e}")


        @session.on("user_started_speaking")
        def on_user_started_speaking():
            logger.info("🎤 User started speaking")

        @session.on("user_stopped_speaking")
        def on_user_stopped_speaking():
            logger.info("🎤 User stopped speaking")

        @session.on("agent_started_speaking")
        def on_agent_started_speaking():
            logger.info("🔊 Agent started speaking")

        @session.on("agent_stopped_speaking")
        def on_agent_stopped_speaking():
            logger.info("🔊 Agent stopped speaking")

        session.userdata = {
            "all_configs": all_configs,
            "phone_no": phone_no,
            "room_id": ctx.room.name,
            "agent_name": agent_name,
            "gender": gender,
            "default_lang": default_lang,
            "orgID": orgID
        }
        agent = agent_final
        room_id = ctx.room.name
        current_instructions = agent.instructions

        print("Agent name is", agent_name)
        print("Gender is", gender)
        print("Voice name is", model_voice)
        print("Default Language is", default_lang)
        print("Organisation-id is", orgID)
        print("stt is", stt_end)
        print("llm is", llm_end)
        print("tts is", tts_end)
        print("Mobile number is", phone_no)

        if agent_name and gender and default_lang:
            new_instructions = f"""You are a {gender} Voice assistant, your name is {agent_name}. Talk to the user in {default_lang}. {current_instructions}. Room ID for this call is {room_id}. Phone number for this call is {phone_no}."""
        else:
            new_instructions = f"\n{current_instructions}\nRoom ID for this call is {room_id}\nPhone number for this call is {phone_no}"

        await agent.update_instructions(new_instructions)

        usage_collector = UsageCollector()
        register_event_handlers(session, ctx, turn_tracker, averages_collector, usage_collector)

        did_dump = False
        async def dump_transcript_and_usage():
            nonlocal did_dump
            if did_dump:
                return
            did_dump = True

            session_id = ctx.room.name
            completed_turns = turn_tracker.get_completed_turns()
            for turn in completed_turns:
                tc = getattr(turn, "tool_calls", []) or []
                logger.info("Turn %s (speech_id: %s): %d tool calls", getattr(turn, "turn_number", None), getattr(turn, "speech_id", None), len(tc))
            
            try:
                all_counts = await get_all_counts()
            except Exception as e:
                logger.exception("Failed to get_all_counts: %s", e)
                all_counts = {}

            try:
                counts_by_turn = await get_tool_counts_by_turn(session_id)
            except Exception as e:
                logger.exception("Failed to get_tool_counts_by_turn: %s", e)
                counts_by_turn = {}

            turns_list = []
            for t in completed_turns:
                turns_list.append({
                    "turn_number": getattr(t, "turn_number", None),
                    "speech_id": getattr(t, "speech_id", None),
                    "stt": {
                        "duration": getattr(t, "stt_duration", 0.0),
                        "audio_duration": getattr(t, "stt_audio_duration", 0.0),
                        "transcription": getattr(t, "stt_transcription", "") if hasattr(t, "stt_transcription") else ""
                    },
                    "llm": {
                        "ttft": getattr(t, "llm_ttft", 0.0),
                        "duration": getattr(t, "llm_duration", 0.0),
                        "prompt_tokens": getattr(t, "llm_prompt_tokens", 0),
                        "completion_tokens": getattr(t, "llm_completion_tokens", 0),
                        "prompt_cached_tokens": getattr(t, "llm_prompt_cached_tokens", 0) if hasattr(t, "llm_prompt_cached_tokens") else 0,
                        "total_tokens": getattr(t, "llm_total_tokens", (getattr(t, "llm_prompt_tokens", 0) or 0) + (getattr(t, "llm_completion_tokens", 0) or 0)),
                        "tokens_per_second": getattr(t, "llm_tokens_per_second", 0.0),
                    },
                    "tts": {
                        "ttfb": getattr(t, "tts_ttfb", 0.0),
                        "duration": getattr(t, "tts_duration", 0.0),
                        "audio_duration": getattr(t, "tts_audio_duration", 0.0) if hasattr(t, "tts_audio_duration") else 0.0,
                        "characters_count": getattr(t, "tts_characters_count", 0) if hasattr(t, "tts_characters_count") else 0,
                    },
                    "total_latency": getattr(t, "total_latency", 0.0),
                    "tool_calls": getattr(t, "tool_calls", []) or [],
                })

            turn_metrics = {"total_turns": len(turns_list), "turns": turns_list}

            simple_transcript = []
            try:
                hist_obj = getattr(session, "history", None)
                if hist_obj is not None:
                    hist_dict = hist_obj.to_dict() if hasattr(hist_obj, "to_dict") else (hist_obj if isinstance(hist_obj, dict) else {})
                    simple_transcript = format_transcript(hist_dict)
                    logger.debug("Extracted simple transcript from session.history: %d pairs", len(simple_transcript))
            except Exception:
                logger.exception("Failed to read/format session.history; falling back to completed_turns for transcript")
                simple_transcript = []

            if not simple_transcript:
                for t in turns_list:
                    user_txt = t.get("user_input", {}).get("text") if isinstance(t.get("user_input"), dict) else None
                    if not user_txt:
                        user_txt = t.get("stt", {}).get("transcription") or ""
                    assistant_txt = t.get("llm", {}).get("response") if isinstance(t.get("llm"), dict) else ""
                    simple_transcript.append({"user": user_txt or "", "assistant": assistant_txt or "", "timestamp": t.get("timestamp", None)})

            ts_str = datetime.now().strftime("%Y%m%d_%H%M%S")
            log_payload = {
                "metaMap": {
                    "room_name": session_id,
                    "timestamp": ts_str,
                    "pid": "",
                    "job_id": "",
                    "mobile_number": phone_no or "",
                    "start_time": time_entry.strftime("%Y-%m-%d %H:%M:%S"),
                    "end_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                },
                "model_metrics": {
                    "usage_summary": {},
                    "averages_summary": {}
                },
                "turn_metrics": turn_metrics,
                "transcript": simple_transcript,
                "room_name": session_id,
                "timestamp": ts_str,
                "start_time": time_entry.strftime("%Y-%m-%d %H:%M:%S"),
                "end_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "all_counts": all_counts,
                "counts_by_turn": counts_by_turn
            }

            try:
                usage = usage_collector.get_summary()
                avg = averages_collector.get_summary()
                log_payload["model_metrics"]["usage_summary"] = usage
                log_payload["model_metrics"]["averages_summary"] = avg
                log_payload["orgId"] = orgID
            except Exception:
                logger.exception("Failed to read usage/averages summary; leaving empty")

            try:
                result = dump_logs(log_payload)
                logger.info("dump_logs result: %s", result)
            except Exception:
                logger.exception("dump_logs failed")

        ctx.add_shutdown_callback(dump_transcript_and_usage)
        if "{{name}}" in greetingMessage:
            greetingMessage = greetingMessage.replace("{{name}}", user_name)

        await session.start(room=ctx.room, agent=agent)
        if(v2v=="yes"):
            gmsg = f""" Greet the user with this exact message '{greetingMessage}' """
            await session.generate_reply(instructions=gmsg)
        else:
            await session.say(text=greetingMessage, add_to_chat_ctx=True)

    except Exception as e:
        logger.exception("entrypoint error: %s", e)
        traceback.print_exc()

if __name__ == "__main__":
    cli.run_app(
        WorkerOptions(
            entrypoint_fnc=entrypoint,
            prewarm_fnc=prewarm,
            agent_name="indigo-voice-bot"
        )
    )