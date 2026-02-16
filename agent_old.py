# from sys import settrace
# import traceback
# from datetime import datetime
# from indigo_bot.logger import get_logger
# from indigo_bot.session_manager import prewarm, create_session_and_components, register_event_handlers
# from indigo_bot.metrics_tracker import TurnTracker
# from indigo_bot.utils import get_all_counts, get_tool_counts_by_turn, map_speech_to_session, increment_session_turn, dump_logs, format_transcript

# from livekit.agents import JobContext, WorkerOptions, cli, AutoSubscribe
# from livekit.agents.metrics import UsageCollector
# from livekit.agents.voice.room_io import RoomInputOptions
# # from livekit.plugins import noise_cancellation

# from Agent_Working import agent_default
# import os
# import json
# from gen_config import data_gen
# from livekit.agents import Agent, RunContext
# from livekit.agents.llm import function_tool
# import httpx
# ##############
# from livekit.agents.voice.agent_session import AgentSession
# from livekit.agents.voice.background_audio import BackgroundAudioPlayer, AudioConfig
# import asyncio
# import requests

# from typing import Optional, Dict, Any, Tuple, Union
# TODAY_DATE = datetime.now().strftime("%Y-%m-%d")

# logger = get_logger(__name__)


# # class MyAgent(Agent):
# #     def __init__(self, templates: dict, *args, **kwargs):
# #         super().__init__(*args, **kwargs)
# #         new_tools = []

# #         for tool_name, entry in templates.items():
# #             code_str = entry["function"]
# #             safe_globals = {
# #                 "function_tool": function_tool,
# #                 "RunContext": RunContext,
# #                 "httpx": httpx,
# #                 "__builtins__": __builtins__,
# #             }

# #             ns: dict = {}
# #             exec(code_str, safe_globals, ns)
# #             tool_fn = ns.get(tool_name)

# #             if not tool_fn:
# #                 raise RuntimeError(f"Expected function `{tool_name}` not found after exec()")

# #             new_tools.append(tool_fn)

# #         # don't call asyncio here, just store them
# #         self._pending_tools = new_tools


# class MyAgent(Agent):
#     def __init__(self, templates: dict, *args, **kwargs):
#         super().__init__(*args, **kwargs)
#         new_tools = []
#         for tool_name, entry in templates.items():
#             code_str = entry["function"]
#             safe_globals = {
#                 "function_tool": function_tool,
#                 "RunContext": RunContext,
#                 "httpx": httpx,
#                 "Optional": Optional,
#                 "Dict": Dict,
#                 "Union": Union,
#                 "Any": Any,
#                 "Tuple": Tuple,
#                 "Session": AgentSession,
#                 "__builtins__": __builtins__,
#             }
#             ns: dict = {}
#             exec(code_str, safe_globals, ns)
#             tool_fn = ns.get(tool_name)
#             if not tool_fn:
#                 raise RuntimeError(
#                     f"Expected function `{tool_name}` not found after exec()"
#                 )
#             new_tools.append(tool_fn)
#         self._pending_tools = new_tools


# async def entrypoint(ctx: JobContext):
#     HOST = os.getenv("REDIS_HOST", "")
#     PORT = os.getenv("REDIS_PORT", 6379)
#     PASSWORD = os.getenv("REDIS_PASSWORD", "")
#     time_entry = datetime.now()

#     try:
#         meta = {}
#         raw_meta = ctx.job.metadata

#         if raw_meta == "":
#             meta = {}
#         else:
#             meta = json.loads(raw_meta)


#     # raw_meta = ctx.job.metadata or "{}"
#     # meta = json.loads(raw_meta)


#         # email = meta.get("email", "Agam.Arora@aionos.ai")
#         email = meta.get("email", "agam.arora@aionos.ai")
#         # email = meta.get("email", "devanshu.malhotra@aionos.ai")
#         # email = meta.get("email", "d3@gmail.com")
#         # Manish.pathak@whilter.ai
#         #d3@gmail.com
#         # agam.arora@aionos.ai
        
#         phone_no = meta.get("mobile_number", "+16282147905")

#         agent_name = ""
#         gender = ""
#         default_lang = "English"
#         model_voice = ""
#         orgID = ""
#         stt_end = ""
#         llm_end = ""
#         tts_end = ""
#         all_configs = {}

#         if email != "":
#             chosen_key, extracted_email, systemPrompt, greetingMessage, templates, user_name, agent_name, gender, default_lang, orgID, model_config, all_configs, model_voice = data_gen(HOST, PORT, PASSWORD, EMAIL_KEY=email)
#             stt_end = model_config.get("stt", "")
#             llm_end = model_config.get("llm", "")
#             tts_end = model_config.get("tts", "")

#             if "{{Today's Date}}" in systemPrompt:
#                 systemPrompt = systemPrompt.replace("{{Today's Date}}", TODAY_DATE)

#             if templates != "":
#                 agent_final = MyAgent(templates=templates, instructions=systemPrompt)

#                 # register templates (await inside running loop)
#                 if getattr(agent_final, "_pending_tools", None):
#                     try:
#                         await agent_final.update_tools(agent_final.tools + agent_final._pending_tools)
#                         # remove pending once applied
#                         delattr(agent_final, "_pending_tools")
#                     except Exception as exc:
#                         # handle errors gracefully
#                         print("Failed to update tools:", exc)
#                         raise
#             else:
#                 agent_final = Agent(instructions=systemPrompt)
#         else:
#             agent_final = agent_default
#             greetingMessage = "Welcome to Indigo, how can I assist you today? For your security this call is being recorded"

#         # Connect & wait for participant
#         await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)
#         await ctx.wait_for_participant()

#         # Build session components
#         session, stt, tts, llm, turn_tracker, averages_collector, ctx, two_tier, stt_end, v2v = await create_session_and_components(ctx, stt_end, llm_end, tts_end, model_voice)
#         session.userdata = {
#             "all_configs": all_configs,
#             "phone_no": phone_no,
#             "room_id": ctx.room.name,
#             "agent_name": agent_name,
#             "gender": gender,
#             "default_lang": default_lang,
#             "orgID": orgID
#         }
#         agent = agent_final
#         room_id = ctx.room.name
#         current_instructions = agent.instructions

#         print("Agent name is", agent_name)
#         print("Gender is", gender)
#         print("Default Language is", default_lang)
#         print("Organisation-id is", orgID)
#         print("stt is", stt_end)
#         print("llm is", llm_end)
#         print("tts is", tts_end)
#         print("Mobile number is", phone_no)

#         if agent_name and gender and default_lang:
#             new_instructions = f"""You are a {gender} Voice assistant, your name is {agent_name}. Talk to the user in {default_lang}. {current_instructions}. Room ID for this call is {room_id}. Phone number for this call is {phone_no}."""
#         else:
#             new_instructions = f"\n{current_instructions}\nRoom ID for this call is {room_id}\nPhone number for this call is {phone_no}"

#         await agent.update_instructions(new_instructions)

#         usage_collector = UsageCollector()
#         register_event_handlers(session, ctx, turn_tracker, averages_collector, usage_collector)

#         did_dump = False
#         async def dump_transcript_and_usage():
#             nonlocal did_dump
#             if did_dump:
#                 return
#             did_dump = True

#             session_id = ctx.room.name
#             # logger.info("=== TURN DEBUG BEFORE DUMP ===")
#             completed_turns = turn_tracker.get_completed_turns()
#             for turn in completed_turns:
#                 tc = getattr(turn, "tool_calls", []) or []
#                 logger.info("Turn %s (speech_id: %s): %d tool calls", getattr(turn, "turn_number", None), getattr(turn, "speech_id", None), len(tc))
#             # logger.info("=== END TURN DEBUG ===")
            
#             try:
#                 all_counts = await get_all_counts()
#             except Exception as e:
#                 logger.exception("Failed to get_all_counts: %s", e)
#                 all_counts = {}

#             try:
#                 counts_by_turn = await get_tool_counts_by_turn(session_id)
#             except Exception as e:
#                 logger.exception("Failed to get_tool_counts_by_turn: %s", e)
#                 counts_by_turn = {}

#             # Build the turn_metrics structure (same as before)
#             turns_list = []
#             for t in completed_turns:
#                 turns_list.append({
#                     "turn_number": getattr(t, "turn_number", None),
#                     "speech_id": getattr(t, "speech_id", None),
#                     "stt": {
#                         "duration": getattr(t, "stt_duration", 0.0),
#                         "audio_duration": getattr(t, "stt_audio_duration", 0.0),
#                         "transcription": getattr(t, "stt_transcription", "") if hasattr(t, "stt_transcription") else ""
#                     },
#                     "llm": {
#                         "ttft": getattr(t, "llm_ttft", 0.0),
#                         "duration": getattr(t, "llm_duration", 0.0),
#                         "prompt_tokens": getattr(t, "llm_prompt_tokens", 0),
#                         "completion_tokens": getattr(t, "llm_completion_tokens", 0),
#                         "prompt_cached_tokens": getattr(t, "llm_prompt_cached_tokens", 0) if hasattr(t, "llm_prompt_cached_tokens") else 0,
#                         "total_tokens": getattr(t, "llm_total_tokens", (getattr(t, "llm_prompt_tokens", 0) or 0) + (getattr(t, "llm_completion_tokens", 0) or 0)),
#                         "tokens_per_second": getattr(t, "llm_tokens_per_second", 0.0),
#                     },
#                     "tts": {
#                         "ttfb": getattr(t, "tts_ttfb", 0.0),
#                         "duration": getattr(t, "tts_duration", 0.0),
#                         "audio_duration": getattr(t, "tts_audio_duration", 0.0) if hasattr(t, "tts_audio_duration") else 0.0,
#                         "characters_count": getattr(t, "tts_characters_count", 0) if hasattr(t, "tts_characters_count") else 0,
#                     },
#                     "total_latency": getattr(t, "total_latency", 0.0),
#                     "tool_calls": getattr(t, "tool_calls", []) or [],
#                 })

#             turn_metrics = {"total_turns": len(turns_list), "turns": turns_list}

#             # Use session.history to capture ALL user/assistant exchanges (including ones that didn't call tools)
#             simple_transcript = []
#             try:
#                 # session.history may be an object — try to convert to dict, then format_transcript
#                 hist_obj = getattr(session, "history", None)
#                 if hist_obj is not None:
#                     # history might implement to_dict(); otherwise assume dict-like
#                     hist_dict = hist_obj.to_dict() if hasattr(hist_obj, "to_dict") else (hist_obj if isinstance(hist_obj, dict) else {})
#                     simple_transcript = format_transcript(hist_dict)
#                     logger.debug("Extracted simple transcript from session.history: %d pairs", len(simple_transcript))
#             except Exception:
#                 logger.exception("Failed to read/format session.history; falling back to completed_turns for transcript")
#                 simple_transcript = []

#             # If session.history produced no transcript pairs, create a fallback simple transcript from completed turns:
#             if not simple_transcript:
#                 for t in turns_list:
#                     # build conservative user/assistant pair from available fields
#                     user_txt = t.get("user_input", {}).get("text") if isinstance(t.get("user_input"), dict) else None
#                     if not user_txt:
#                         # try to get a reasonable user text from turn tool/llm fields (best-effort)
#                         user_txt = t.get("stt", {}).get("transcription") or ""
#                     assistant_txt = t.get("llm", {}).get("response") if isinstance(t.get("llm"), dict) else ""
#                     simple_transcript.append({"user": user_txt or "", "assistant": assistant_txt or "", "timestamp": t.get("timestamp", None)})

#             # Build the top-level payload expected by dump_logs:
#             ts_str = datetime.now().strftime("%Y%m%d_%H%M%S")
#             log_payload = {
#                 # include both shapes so dump_logs handles everything robustly
#                 "metaMap": {
#                     "room_name": session_id,
#                     "timestamp": ts_str,
#                     "pid": "",
#                     "job_id": "",
#                     "mobile_number": phone_no or "",
#                     "start_time": time_entry.strftime("%Y-%m-%d %H:%M:%S"),
#                     "end_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
#                 },
#                 # keep usage_summary/averages_summary structure (dump_logs will convert)
#                 "model_metrics": {
#                     "usage_summary": {},
#                     "averages_summary": {}
#                 },
#                 "turn_metrics": turn_metrics,
#                 # pass simple transcript so convert_simple_transcript_to_detailed can map metrics onto every user/assistant pair
#                 "transcript": simple_transcript,
#                 # keep compatibility keys
#                 "room_name": session_id,
#                 "timestamp": ts_str,
#                 "start_time": time_entry.strftime("%Y-%m-%d %H:%M:%S"),
#                 "end_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
#                 "all_counts": all_counts,
#                 "counts_by_turn": counts_by_turn
#             }

#             try:
#                 usage = usage_collector.get_summary()
#                 avg = averages_collector.get_summary()
#                 log_payload["model_metrics"]["usage_summary"] = usage
#                 log_payload["model_metrics"]["averages_summary"] = avg
#                 log_payload["orgId"] = orgID
#             except Exception:
#                 logger.exception("Failed to read usage/averages summary; leaving empty")

#             try:
#                 result = dump_logs(log_payload)
#                 logger.info("dump_logs result: %s", result)
#                 # print(json.dumps(log_payload, default=str, indent=2))
#             except Exception:
#                 logger.exception("dump_logs failed")

#         ctx.add_shutdown_callback(dump_transcript_and_usage)
#         if "{{name}}" in greetingMessage:
#             greetingMessage = greetingMessage.replace("{{name}}", user_name)

#         await session.start(room=ctx.room, agent=agent)
#         if(v2v=="yes"):
#             gmsg = f""" Greet the user with this exact message '{greetingMessage}' """
#             await session.generate_reply(instructions=gmsg)
#         else:
#             await session.say(text=greetingMessage, add_to_chat_ctx=True)

#     except Exception as e:
#         logger.exception("entrypoint error: %s", e)
#         traceback.print_exc()

# if __name__ == "__main__":
#     cli.run_app(
#         WorkerOptions(
#             entrypoint_fnc=entrypoint,
#             prewarm_fnc=prewarm,
#             agent_name="indigo-voice-bot"
#         )
#     )




############## Redis Number mapping changes ###############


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


# class MyAgent(Agent):
#     def __init__(self, templates: dict, *args, **kwargs):
#         super().__init__(*args, **kwargs)
#         new_tools = []

#         for tool_name, entry in templates.items():
#             code_str = entry["function"]
#             safe_globals = {
#                 "function_tool": function_tool,
#                 "RunContext": RunContext,
#                 "httpx": httpx,
#                 "__builtins__": __builtins__,
#             }

#             ns: dict = {}
#             exec(code_str, safe_globals, ns)
#             tool_fn = ns.get(tool_name)

#             if not tool_fn:
#                 raise RuntimeError(f"Expected function `{tool_name}` not found after exec()")

#             new_tools.append(tool_fn)

#         # don't call asyncio here, just store them
#         self._pending_tools = new_tools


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

###########################################

# async def entrypoint(ctx: JobContext):
#     HOST = os.getenv("REDIS_HOST", "")
#     PORT = os.getenv("REDIS_PORT", 6379)
#     PASSWORD = os.getenv("REDIS_PASSWORD", "")
#     time_entry = datetime.now()

#     try:
#         meta = {}
#         raw_meta = ctx.job.metadata

#         if raw_meta == "":
#             meta = {}
#         else:
#             meta = json.loads(raw_meta)


#     # raw_meta = ctx.job.metadata or "{}"
#     # meta = json.loads(raw_meta)


#         # email = meta.get("email", "Agam.Arora@aionos.ai")
#         email = meta.get("email", "agam.arora@aionos.ai")
#         # email = meta.get("email", "devanshu.malhotra@aionos.ai")
#         # email = meta.get("email", "d3@gmail.com")
#         # Manish.pathak@whilter.ai
#         #d3@gmail.com
#         # agam.arora@aionos.ai
        
#         phone_no = meta.get("mobile_number", "+16282147905")

####################################

async def entrypoint(ctx: JobContext):
    HOST = os.getenv("REDIS_HOST", "")
    PORT = os.getenv("REDIS_PORT", 6379)
    PASSWORD = os.getenv("REDIS_PASSWORD", "")
    time_entry = datetime.now()

    try:
        import redis
        import re
        
        # ================ STEP 1: EXTRACT CALLED TWILIO NUMBER ================
        print(f"🔍 Room name: {ctx.room.name}")
        
        # Pattern examples:
        # Inbound: sip-_+917983136982_WUumm9Q6TiNU (user calling Twilio)
        # Outbound: sip-+16282147905_+917983136982_abc123 (Twilio calling user)
        
        twilio_number = None
        
        # Try to extract from room name patterns
        patterns = [
            # For outbound calls: sip-+16282147905_+917983136982_abc123
            r'^sip-(\+\d{10,})_\+\d{10,}_',
            # For inbound calls: sip-_+917983136982_WUumm9Q6TiNU
            r'^sip-_\+\d{10,}_',
        ]
        
        # If it's an outbound call, the Twilio number is the first number after sip-
        outbound_match = re.match(r'^sip-(\+\d{10,})_\+\d{10,}_', ctx.room.name)
        if outbound_match:
            twilio_number = outbound_match.group(1)
            print(f"📞 Outbound call detected. Twilio number: {twilio_number}")
        else:
            # For inbound calls, we need to determine which Twilio number was called
            # This might require checking the room metadata or using SIP headers
            
            # Try to get from metadata first
            try:
                meta = json.loads(ctx.job.metadata or "{}")
                twilio_number = meta.get("twilio_number")
                if twilio_number:
                    print(f"📞 Twilio number from metadata: {twilio_number}")
            except:
                pass
            
            # If not in metadata, you might need to parse SIP headers or use a different approach
            if not twilio_number:
                # Fallback: Try to extract any US/CA number pattern (assuming Twilio numbers are US/CA)
                us_ca_pattern = r'\+1\d{10}'  # +1 followed by 10 digits
                matches = re.findall(us_ca_pattern, ctx.room.name)
                if matches:
                    # If multiple numbers found, the first US/CA number is likely the Twilio number
                    twilio_number = matches[0]
                    print(f"📞 Extracted Twilio number (heuristic): {twilio_number}")
        
        # Final fallback if we still don't have a Twilio number
        if not twilio_number:
            # You might want to configure a default Twilio number
            twilio_number = os.getenv("DEFAULT_TWILIO_NUMBER", "+16282147905")
            print(f"⚠️  Using default Twilio number: {twilio_number}")
        
        # ================ STEP 2: LOOKUP EMAIL BASED ON TWILIO NUMBER ================
        email = None
        
        try:
            r = redis.Redis(
                host=HOST,
                port=PORT,
                password=PASSWORD,
                decode_responses=True
            )
            
            # Clean the Twilio number (just digits with +)
            clean_twilio = ''.join(c for c in twilio_number if c.isdigit() or c == '+')
            
            # Lookup in Redis
            email = r.get(clean_twilio)
            
            if email:
                print(f"✅ Found Twilio number mapping: {clean_twilio} → {email}")
            else:
                print(f"❌ No mapping found for Twilio number: {clean_twilio}")
                
                # Fallback: Try without + sign
                clean_twilio_no_plus = clean_twilio.strip('+')
                email = r.get(clean_twilio_no_plus)
                if email:
                    print(f"✅ Found mapping without +: {clean_twilio_no_plus} → {email}")
                    
        except Exception as e:
            print(f"⚠️  Redis error: {e}")
        
        # ================ STEP 3: FALLBACK TO METADATA EMAIL ================
        if not email:
            try:
                meta = json.loads(ctx.job.metadata or "{}")
                email = meta.get("email")
                if email:
                    print(f"📧 Using email from metadata: {email}")
            except:
                pass
        
        # ================ STEP 4: FINAL FALLBACK ================
        if not email:
            # Create a default email based on Twilio number
            email = f"agent_{twilio_number.replace('+', '')}@default.com"
            print(f"⚠️  Using generated email: {email}")
        
        print(f"🎯 Final mapping: Twilio={twilio_number} → Email={email}")



        # ================ END OF NEW CODE ================
        
############################################################ 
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

                # register templates (await inside running loop)
                if getattr(agent_final, "_pending_tools", None):
                    try:
                        await agent_final.update_tools(agent_final.tools + agent_final._pending_tools)
                        # remove pending once applied
                        delattr(agent_final, "_pending_tools")
                    except Exception as exc:
                        # handle errors gracefully
                        print("Failed to update tools:", exc)
                        raise
            else:
                agent_final = Agent(instructions=systemPrompt)
        else:
            agent_final = agent_default
            greetingMessage = "Welcome to Indigo, how can I assist you today? For your security this call is being recorded"

        # Connect & wait for participant
        await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)
        await ctx.wait_for_participant()

##########
                # 3. Agent Configuration
        rn = ctx.room.name
        payload_list = {"roomName": rn, "phoneNo": phone_no}
        try:
            response = requests.post(webhook_url, json=payload_list)
            print("Status:", response.status_code)
            print("Response:", response.json())
        except Exception as e:
            print("Error:", e)
###########

        # Build session components
        session, stt, tts, llm, turn_tracker, averages_collector, ctx, two_tier, stt_end, v2v = await create_session_and_components(ctx, stt_end, llm_end, tts_end, model_voice)
###########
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
                    
                    # Handle conversation data as needed
                    # For example, log it or update session state
 
                      # Inject text as user input and generate response
                    async def process_text_message():
                        try:
                            # user_input automatically adds to chat history
                            await session.generate_reply(user_input=message_content)
                        except Exception as e:
                            logger.exception(f"Error processing text message: {e}")
                    
                    # Schedule the async task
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
################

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
            # logger.info("=== TURN DEBUG BEFORE DUMP ===")
            completed_turns = turn_tracker.get_completed_turns()
            for turn in completed_turns:
                tc = getattr(turn, "tool_calls", []) or []
                logger.info("Turn %s (speech_id: %s): %d tool calls", getattr(turn, "turn_number", None), getattr(turn, "speech_id", None), len(tc))
            # logger.info("=== END TURN DEBUG ===")
            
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

            # Build the turn_metrics structure (same as before)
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

            # Use session.history to capture ALL user/assistant exchanges (including ones that didn't call tools)
            simple_transcript = []
            try:
                # session.history may be an object — try to convert to dict, then format_transcript
                hist_obj = getattr(session, "history", None)
                if hist_obj is not None:
                    # history might implement to_dict(); otherwise assume dict-like
                    hist_dict = hist_obj.to_dict() if hasattr(hist_obj, "to_dict") else (hist_obj if isinstance(hist_obj, dict) else {})
                    simple_transcript = format_transcript(hist_dict)
                    logger.debug("Extracted simple transcript from session.history: %d pairs", len(simple_transcript))
            except Exception:
                logger.exception("Failed to read/format session.history; falling back to completed_turns for transcript")
                simple_transcript = []

            # If session.history produced no transcript pairs, create a fallback simple transcript from completed turns:
            if not simple_transcript:
                for t in turns_list:
                    # build conservative user/assistant pair from available fields
                    user_txt = t.get("user_input", {}).get("text") if isinstance(t.get("user_input"), dict) else None
                    if not user_txt:
                        # try to get a reasonable user text from turn tool/llm fields (best-effort)
                        user_txt = t.get("stt", {}).get("transcription") or ""
                    assistant_txt = t.get("llm", {}).get("response") if isinstance(t.get("llm"), dict) else ""
                    simple_transcript.append({"user": user_txt or "", "assistant": assistant_txt or "", "timestamp": t.get("timestamp", None)})

            # Build the top-level payload expected by dump_logs:
            ts_str = datetime.now().strftime("%Y%m%d_%H%M%S")
            log_payload = {
                # include both shapes so dump_logs handles everything robustly
                "metaMap": {
                    "room_name": session_id,
                    "timestamp": ts_str,
                    "pid": "",
                    "job_id": "",
                    "mobile_number": phone_no or "",
                    "start_time": time_entry.strftime("%Y-%m-%d %H:%M:%S"),
                    "end_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                },
                # keep usage_summary/averages_summary structure (dump_logs will convert)
                "model_metrics": {
                    "usage_summary": {},
                    "averages_summary": {}
                },
                "turn_metrics": turn_metrics,
                # pass simple transcript so convert_simple_transcript_to_detailed can map metrics onto every user/assistant pair
                "transcript": simple_transcript,
                # keep compatibility keys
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
                # print(json.dumps(log_payload, default=str, indent=2))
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
