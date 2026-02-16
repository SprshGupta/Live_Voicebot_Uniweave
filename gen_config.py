# #!/usr/bin/env python3
# """
# Connect to Redis, find the config key (match by email substring if provided),
# extract email/systemPrompt/greetingMessage/tools, and generate multi-agent config.
# Supports both mono-prompt (single agent) and multi-stage (handoff) modes.

# Usage: edit HOST/PORT/PASSWORD/EMAIL below and run:
#     python gen_config.py
# """
# import redis
# import json
# from typing import Optional, Dict, Any, Tuple
# import textwrap
# from indigo_bot.logger import get_logger, logging
# from dotenv import load_dotenv
# import os
# load_dotenv()

# tool_base_url = os.getenv("TOOL_BASE_URL", "")

# # === Helpers ===
# def find_matching_key(keys, email_substring: Optional[str]) -> Optional[str]:
#     """
#     If email_substring provided, prefer an exact match, then suffix match, then substring match.
#     Otherwise, prefer any key that contains '@' or return the first key.
#     """
#     if not keys:
#         return None
#     if email_substring:
#         # exact match
#         if email_substring in keys:
#             return email_substring
#         # suffix match (e.g., "config:super_admin@whilter.ai")
#         suffix_matches = [k for k in keys if k.endswith(email_substring)]
#         if suffix_matches:
#             return suffix_matches[0]
#         # substring match
#         substr_matches = [k for k in keys if email_substring in k]
#         if substr_matches:
#             return substr_matches[0]
#         return None

#     # no email provided: prefer any email-like key
#     email_like = [k for k in keys if "@" in k]
#     return email_like[0] if email_like else keys[0]


# def safe_json_load(s: str) -> Optional[Dict[str, Any]]:
#     # small heuristic to auto-balance braces then parse
#     opens, closes = s.count("{"), s.count("}")
#     if opens > closes:
#         s = s + "}" * (opens - closes)
#     try:
#         return json.loads(s)
#     except Exception:
#         return None


# def generate_tool_template(tool_name: str, tool_obj: dict, headers: dict, param_list: list, base_url: str, http_method: str) -> str:
#     """Generate function code for a tool based on its configuration"""
#     fn_params = ", ".join([f"{p}: str" for p in param_list]) if param_list else ""
#     payload_entries = ", ".join([f'"{p}": {p}' for p in param_list]) if param_list else ""
#     url_literal = base_url or ""
#     http_verb = http_method.lower()

#     if payload_entries:
#         payload_block = f"payload = {{\n            {payload_entries}\n        }}"
#     else:
#         payload_block = "payload = {}"

#     if http_verb == "post":
#         fn_code = textwrap.dedent(f'''@function_tool()
# async def {tool_name}(ctx: RunContext{(", " + fn_params) if fn_params else ""}) -> dict:
#     """
#     Auto-generated wrapper for tool '{tool_name}'
#     """
#     url = r"""{url_literal}"""
#     headers = {json.dumps(headers)}
#     {payload_block}
#     async with httpx.AsyncClient() as client:
#         response = await client.post(url, headers=headers, json=payload, timeout=10)
#         try:
#             data = response.json()
#         except Exception:
#             data = {{ "error": "Invalid response", "status_code": getattr(response, "status_code", None) }}
#     return {{ "operation": "{tool_name}", "request": payload, "response": data }}
# ''').strip()

#     elif http_verb == "get":
#         if payload_entries:
#             params_block = f"params = {{\n            {payload_entries}\n        }}"
#         else:
#             params_block = "params = {}"

#         fn_code = textwrap.dedent(f'''@function_tool()
# async def {tool_name}(ctx: RunContext{(", " + fn_params) if fn_params else ""}) -> dict:
#     """
#     Auto-generated wrapper for tool '{tool_name}'
#     """
#     url = r"""{url_literal}"""
#     headers = {json.dumps(headers)}
#     {params_block}
#     async with httpx.AsyncClient() as client:
#         response = await client.get(url, headers=headers, params=params)
#         try:
#             data = response.json()
#         except Exception:
#             data = {{ "error": "Invalid response", "status_code": getattr(response, "status_code", None) }}
#     return {{ "operation": "{tool_name}", "request": params, "response": data }}
# ''').strip()

#     else:
#         raise ValueError(f"Unsupported HTTP method: {http_method}")

#     return fn_code


# def generate_universal_handoff_tool() -> str:
#     """Generate the universal handoff tool that works for all agent stages"""
#     return textwrap.dedent('''@function_tool()
# async def transfer_to_stage(context: RunContext, stage_name: str):
#     """
#     Transfer the conversation to a different agent stage with specialized tools and instructions.
    
#     Args:
#         stage_name: Name of the stage to transfer to (e.g., 'First_stage', 'CHECK PNR STATUS', 'ASK FAQ')
    
#     Returns:
#         Success or error message about the transfer
#     """
#     print(f"\\n{'='*80}")
#     print(f"🔄 HANDOFF TRIGGERED: Transferring to '{stage_name}'")
#     print(f"{'='*80}")
    
#     # Get all agent configurations from session userdata
#     all_configs = context.session.userdata.get("all_configs", {})
    
#     if not all_configs or "agents" not in all_configs:
#         print("❌ ERROR: No agent configurations available")
#         return "Error: No agent configurations available"
    
#     if stage_name not in all_configs["agents"]:
#         available_stages = ", ".join(all_configs["agents"].keys())
#         print(f"❌ ERROR: Stage '{stage_name}' not found")
#         print(f"   Available stages: {available_stages}")
#         return f"Error: Stage '{stage_name}' not found. Available stages: {available_stages}"
    
#     # Get the target stage configuration
#     target_config = all_configs["agents"][stage_name]
    
#     print(f"✓ Target stage config found")
#     print(f"   Instructions length: {len(target_config.get('instructions', ''))} chars")
#     print(f"   Tools available: {len(target_config.get('tools', {}))} tools")
    
#     # Dynamically build tools for the new stage
#     new_tools = []
#     for tool_name, entry in target_config.get("tools", {}).items():
#         try:
#             code_str = entry["function"]
#             safe_globals = {
#                 "function_tool": function_tool,
#                 "RunContext": RunContext,
#                 "httpx": httpx,
#                 "__builtins__": __builtins__
#             }
#             ns = {}
#             exec(code_str, safe_globals, ns)
#             tool_fn = ns.get(tool_name)
#             if tool_fn:
#                 new_tools.append(tool_fn)
#                 print(f"   ✓ Loaded tool: {tool_name}")
#         except Exception as e:
#             print(f"   ❌ Error loading tool {tool_name}: {e}")
#             continue
    
#     print(f"✓ Built {len(new_tools)} tools for new stage")
    
#     # Get instructions
#     new_instructions = target_config.get("instructions", "")
    
#     # Enhance instructions with user context from userdata
#     agent_name = context.session.userdata.get("agent_name", "")
#     gender = context.session.userdata.get("gender", "")
#     default_lang = context.session.userdata.get("default_lang", "English")
#     room_id = context.session.userdata.get("room_id", "")
#     phone_no = context.session.userdata.get("phone_no", "")
    
#     if agent_name and gender and default_lang:
#         enhanced_instructions = f"""Agent name is {agent_name}. Gender of user is {gender}. Default language is {default_lang}. {new_instructions}. Room ID for this call is {room_id}. Phone number for this call is {phone_no}"""
#     else:
#         enhanced_instructions = f"{new_instructions}\\nRoom ID for this call is {room_id}\\nPhone number for this call is {phone_no}"
    
#     print(f"\\n📝 NEW INSTRUCTIONS (first 300 chars):")
#     print(f"   {enhanced_instructions[:300]}...")
    
#     # Update the agent using the CORRECT API - access _agent directly
#     print(f"\\n🔧 Attempting to update agent...")
#     try:
#         # Access the internal _agent attribute
#         agent = context.session._agent
        
#         # Update instructions
#         await agent.update_instructions(enhanced_instructions)
#         print(f"✅ Instructions updated successfully!")
        
#         # Update tools
#         await agent.update_tools(new_tools)
#         print(f"✅ Tools updated successfully!")
        
#         # Verify the update
#         print(f"\\n📝 VERIFICATION - Instructions after update (first 300 chars):")
#         print(f"   {agent.instructions[:300]}...")
        
#         print(f"\\n🔧 VERIFICATION - Tools after update: {len(agent.tools)} tools")
#         for tool in agent.tools[:5]:  # Show first 5 tools
#             tool_name = getattr(tool, '__name__', str(tool))
#             print(f"   - {tool_name}")
        
#     except Exception as e:
#         print(f"❌ ERROR during agent update: {str(e)}")
#         import traceback
#         traceback.print_exc()
#         return f"Error updating agent: {str(e)}"
    
#     print(f"\\n{'='*80}")
#     print(f"✅ HANDOFF COMPLETE: Now in '{stage_name}' stage")
#     print(f"{'='*80}\\n")
    
#     # Return success message
#     return f"Transferred to {stage_name}. Now assist the user with their request using your available tools."
# ''').strip()


# def generate_handoff_instructions(current_stage: str, all_stages: list) -> str:
#     """
#     Generate simple, generic instructions for when to use transfer_to_stage tool
    
#     Args:
#         current_stage: Name of the current stage
#         all_stages: List of all available stage names
    
#     Returns:
#         Formatted handoff instructions
#     """
#     # Remove current stage from available transfers
#     other_stages = [s for s in all_stages if s != current_stage]
    
#     if not other_stages:
#         return ""
    
#     stages_list = ", ".join([f"'{s}'" for s in other_stages])
    
#     instructions = f"""
# ***** STAGE HANDOFF *****

# Current Stage: {current_stage}
# Available Stages: {stages_list}

# **CRITICAL HANDOFF RULES:**
# 1. If the user asks for a task or capability that you don't have tools for, IMMEDIATELY call transfer_to_stage(stage_name="STAGE_NAME") with the most relevant stage.

# 2. **DO NOT announce the transfer** - Do NOT say things like "let me transfer you", "I'll connect you to", "switching you to", etc. The transfer happens silently and seamlessly.

# 3. After calling transfer_to_stage, **DO NOT respond further** - The new stage will take over immediately and handle the user's request.

# 4. Match stage names semantically: If user asks about booking → look for a stage that indicates booking capability, if user asks about policies/FAQs → look for a stage that indicates faq ability, etc.

# Example:
# - User: "Can you book a hotel?"
# - You: Call transfer_to_stage(stage_name="hotel_booking") or transfer_to_stage(stage_name="book_hotel") or whatever has booking of hotel and STOP - do not say anything else
# """
    
#     return instructions.strip()


# def expand_callstages_to_agents(base_config: Dict[str, Any]) -> Dict[str, Any]:
#     """
#     Expand callStages from Redis config into multi-agent structure
    
#     Args:
#         base_config: Complete configuration from Redis with callStages and tools
    
#     Returns:
#         Multi-agent configuration structure
#     """
#     call_stages = base_config.get("callStages", {})
#     all_tools = base_config.get("tools", {})
#     config_obj = base_config.get("config", {})
    
#     if not call_stages:
#         return None
    
#     # *** NEW: Extract global system prompt once ***
#     global_system_prompt = config_obj.get("systemPrompt", "")
#     global_guardrails = config_obj.get("guardrailsPrompt","")
    
#     agents_config = {}
#     greeting_stage = config_obj.get("greetingStage", "")
#     initial_stage_name = None
    
#     # Build list of all stage names for handoff instructions
#     stage_names = list(call_stages.keys())
    
#     for idx, (stage_name, stage_data) in enumerate(call_stages.items()):
#         # Extract stage-specific prompt
#         stage_prompt = stage_data.get("systemPrompt", "")
#         stage_greeting = config_obj.get("greetingMessage", "")
        
#         # Get tools for this stage
#         selected_tools = stage_data.get("selectedTools", {})
        
#         # Generate tool functions
#         stage_tools = {}
#         for tool_name, tool_config in selected_tools.items():
#             # Extract base URL and method
#             # base_url = tool_config.get("http", {}).get("baseUrlPattern", "")
#             base_url = tool_base_url
#             print(f"Tool: {tool_name}, Base URL: {base_url}")
#             http_method = tool_config.get("http", {}).get("httpMethod", "POST")
            
#             # Build headers
#             headers = {}
#             api_headers = tool_config.get("api", {}).get("headers")
#             if isinstance(api_headers, dict):
#                 headers.update(api_headers)
#             headers.setdefault("Content-Type", "application/json")
            
#             # Extract parameters
#             param_list = []
#             raw_params = tool_config.get("parameters", [])
#             if isinstance(raw_params, list):
#                 for p in raw_params:
#                     if isinstance(p, dict) and p.get("name"):
#                         param_list.append(p.get("name"))
            
#             # Generate tool code
#             fn_code = generate_tool_template(tool_name, tool_config, headers, param_list, base_url, http_method)
#             stage_tools[tool_name] = {"function": fn_code}
        
#         # Add handoff tool to every stage
#         stage_tools["transfer_to_stage"] = {"function": generate_universal_handoff_tool()}
        
#         # Generate handoff instructions for this stage
#         handoff_instructions = generate_handoff_instructions(stage_name, stage_names)
        
#         # *** NEW: Combine global system prompt + stage-specific prompt ***
#         if global_system_prompt and stage_prompt:
#             # Both global and stage-specific prompts exist
#             combined_instructions = f"{global_system_prompt}\n\n **STAGE SPECEFIC INSTRUCTIONS** \n\n{stage_prompt}"
#         elif global_system_prompt:
#             # Only global prompt
#             combined_instructions = global_system_prompt
#         else:
#             # Only stage-specific prompt
#             combined_instructions = stage_prompt
        
#         # Append handoff instructions
#         enhanced_instructions = f"{combined_instructions}\n\n{handoff_instructions}\n\n ***GLOBAL GUARDRAILS*** \n\n{global_guardrails}"
        
#         # Build agent config for this stage
#         agents_config[stage_name] = {
#             "instructions": enhanced_instructions,
#             "greeting": stage_greeting,
#             "tools": stage_tools
#         }
        
#         # Set first stage as initial or use greetingStage
#         if idx == 0:
#             initial_stage_name = stage_name
        
#         if greeting_stage and stage_name == greeting_stage:
#             initial_stage_name = stage_name
    
#     if not agents_config:
#         return None
    
#     # If no greeting stage specified, use the first one
#     if not initial_stage_name:
#         initial_stage_name = list(agents_config.keys())[0]
    
#     return {
#         "agents": agents_config,
#         "initial_agent": initial_stage_name
#     }

# def data_gen(HOST, PORT, PASSWORD, EMAIL_KEY):
#     """
#     Main function to extract configuration from Redis and prepare agent configuration.
#     Supports both mono-prompt (single agent) and multi-stage (handoff) modes.
    
#     Returns:
#         Tuple containing all necessary configuration data including multi-agent setup
#     """
#     r = redis.Redis(host=HOST, port=PORT, password=PASSWORD, decode_responses=True)
#     try:
#         r.ping()
#         print("Connected to Redis!")
#     except Exception as exc:
#         print("Failed to connect to Redis:", exc)
#         return

#     keys = r.keys("*")
#     keys = [k for k in keys]

#     chosen_key = find_matching_key(keys, EMAIL_KEY)
#     if not chosen_key:
#         print(f"Provided email/key '{EMAIL_KEY}' not found in Redis keys.")
#         print("Available keys (first 50):")
#         for k in keys[:50]:
#             print("  ", k)
#         return

#     print(f"Chosen key: {chosen_key}")

#     raw = r.get(chosen_key)
#     if raw is None:
#         print(f"No value for key {chosen_key}")
#         return

#     # parse JSON
#     s = raw if isinstance(raw, str) else raw.decode("utf-8", errors="ignore")
#     data = safe_json_load(s)
    
#     if data is None:
#         print(f"Failed to parse JSON stored at key {chosen_key} (raw length {len(s)})")
#         return

#     # Extract base fields from nested config structure
#     config_obj = data.get("config", {})
    
#     extracted_email = config_obj.get("agent", {}).get("user", {}).get("email")
#     orgID = config_obj.get("agent", {}).get("user", {}).get("organization")
#     user_name = config_obj.get("agent", {}).get("name")
#     systemPrompt = config_obj.get("systemPrompt")
#     greetingMessage = config_obj.get("greetingMessage")
#     agent_name = config_obj.get("variables", {}).get("AGENT_NAME")
#     gender = config_obj.get("variables", {}).get("GENDER")
#     default_lang = config_obj.get("variables", {}).get("DEFAULT_LANGUAGE")
#     model_config = data.get("model_config", {})
#     model_voice = config_obj.get("voice","")
    
#     # *** CRITICAL: Check isMonoPrompt flag ***
#     is_mono_prompt = config_obj.get("isMonoPrompt", True)
#     print(f"\n🔍 isMonoPrompt flag: {is_mono_prompt}")
    
#     templates = {}
#     all_configs = {}
    
#     if is_mono_prompt:
#         # === MONO-PROMPT MODE (Original single-agent behavior) ===
#         print("📝 Using MONO-PROMPT mode (single agent)")
        
#         tools = data.get("tools", {})
        
#         if isinstance(tools, dict) and tools:
#             for tool_name, tool_obj in tools.items():
#                 # Extract base url
#                 base_url = None
#                 if isinstance(tool_obj, dict):
#                     # base_url = tool_obj.get("http", {}).get("baseUrlPattern") \
#                     #            or tool_obj.get("api", {}).get("baseUrlPattern") \
#                     #            or (tool_obj.get("api", {}).get("baseUrl") and tool_obj.get("api", {}).get("endpoint") and tool_obj.get("api", {}).get("baseUrl").rstrip("/") + "/" + tool_obj.get("api", {}).get("endpoint").lstrip("/")) \
#                     #            or tool_obj.get("api", {}).get("baseUrl") \
#                     #            or tool_obj.get("baseUrl") \
#                     #            or tool_obj.get("url")

#                     base_url = tool_base_url
#                     print(f"Tool: {tool_name}, Base URL: {base_url}")

#                     http_method = tool_obj.get("api", {}).get("method") or tool_obj.get("http", {}).get("httpMethod") or "POST"

#                 # infer headers
#                 headers = {}
#                 api_headers = tool_obj.get("api", {}).get("headers") if isinstance(tool_obj, dict) else None
#                 if isinstance(api_headers, dict):
#                     headers.update(api_headers)
#                 auth_token = tool_obj.get("authTokens", {}).get("toolsServiceApiKey") if isinstance(tool_obj, dict) else None
#                 if auth_token:
#                     headers.setdefault("x-api-key", auth_token)
#                 headers.setdefault("Content-Type", "application/json")

#                 # collect parameter names
#                 param_list = []
#                 raw_params = tool_obj.get("parameters") or tool_obj.get("dynamicParameters") or []
#                 if isinstance(raw_params, list):
#                     for p in raw_params:
#                         if isinstance(p, dict) and p.get("name"):
#                             param_list.append(p.get("name"))

#                 # Generate tool code
#                 fn_code = generate_tool_template(tool_name, tool_obj, headers, param_list, base_url, http_method)
#                 templates[tool_name] = {"function": fn_code}
        
#         # Create default all_configs for mono-prompt mode
#         all_configs = {
#             "agents": {
#                 "default": {
#                     "instructions": systemPrompt,
#                     "greeting": greetingMessage,
#                     "tools": templates
#                 }
#             },
#             "initial_agent": "default"
#         }
        
#         print(f"✓ Generated {len(templates)} tool(s) for single agent")
    
#     else:
#         # === MULTI-STAGE MODE (Agent handoffs) ===
#         print("🔄 Using MULTI-STAGE mode (agent handoffs)")
        
#         # Expand callStages into multi-agent configuration
#         all_configs = expand_callstages_to_agents(data)
        
#         if not all_configs:
#             print("⚠ Failed to expand stages, falling back to mono-prompt mode")
#             # Fallback to mono-prompt
#             templates = {}
#             all_configs = {
#                 "agents": {
#                     "default": {
#                         "instructions": systemPrompt,
#                         "greeting": greetingMessage,
#                         "tools": {}
#                     }
#                 },
#                 "initial_agent": "default"
#             }
#         else:
#             # Get initial agent configuration
#             initial_agent_id = all_configs.get("initial_agent", "default")
#             initial_config = all_configs["agents"][initial_agent_id]
            
#             systemPrompt = initial_config.get("instructions", systemPrompt)
#             greetingMessage = initial_config.get("greeting", greetingMessage)
#             templates = initial_config.get("tools", {})
            
#             print(f"✓ Expanded {len(all_configs['agents'])} stage(s) with handoff instructions")
#             print(f"✓ Initial stage: {initial_agent_id}")
#             print(f"✓ Initial stage has {len(templates)} tool(s)")
    
#     return (
#         chosen_key,
#         extracted_email,
#         systemPrompt,
#         greetingMessage,
#         templates,
#         user_name,
#         agent_name,
#         gender,
#         default_lang,
#         orgID,
#         model_config,
#         all_configs,  # Multi-agent configuration
#         model_voice
#     )


# if __name__ == "__main__":
#     email = "manish@whilter.ai"
#     HOST = "154.201.126.202"
#     PORT = 6380
#     PASSWORD = "root"
    
#     result = data_gen(HOST, PORT, PASSWORD, EMAIL_KEY=email)
    
#     if result:
#         print("\n" + "="*80)
#         print("=== Configuration Summary ===")
#         print("="*80)
#         print(f"Email: {result[1]}")
#         print(f"Agent Name: {result[6]}")
#         print(f"Organization ID: {result[9]}")
#         print(f"Number of tools in initial stage: {len(result[4])}")
#         print(f"\nMulti-agent config preview:")
#         print(f"  Agents: {list(result[11].get('agents', {}).keys())}")
#         print(f"  Initial agent: {result[11].get('initial_agent', 'N/A')}")
#         print("="*80)




########


#!/usr/bin/env python3
"""
Connect to Redis, find the config key (match by email substring if provided),
extract email/systemPrompt/greetingMessage/tools, and generate multi-agent config.
Supports both mono-prompt (single agent) and multi-stage (handoff) modes.

ENHANCED: Full type validation and handling for all parameter types
"""
import redis
import json
from typing import Optional, Dict, Any, Tuple, List, Union
import textwrap
import re
# from src.logger import get_logger, logging
from indigo_bot.logger import get_logger, logging
from tool_helper import find_matching_key, safe_json_load, sanitize_tool_name, extract_parameters, extract_headers, extract_base_url, extract_http_method, extract_description, generate_tool_template
from dotenv import load_dotenv
import os
load_dotenv()

tool_base_url = os.getenv("TOOL_BASE_URL", "")
# This file specifically contains the data_gen function that connects to Redis, and multistage config generation

def create_tool_function(tool_name: str, tool_config: dict) -> Tuple[str, dict]:
    """
    Create a complete tool function from config with type validation (REUSABLE).

    Args:
        tool_name: Name of the tool (will be sanitized)
        tool_config: Tool configuration dictionary

    Returns:
        Tuple of (sanitized_name, function_dict):
        - sanitized_name: The actual Python function name (use this as dict key!)
        - function_dict: Dict with "function" key containing generated code
    """
    # Sanitize tool name to be a valid Python function name
    sanitized_name = sanitize_tool_name(tool_name)

    # Extract all components using modular functions
    description = extract_description(tool_config)
    base_url = extract_base_url(tool_base_url, tool_config)
    http_method = extract_http_method(tool_config)
    headers = extract_headers(tool_config)
    param_details, param_description_str = extract_parameters(tool_config)

    # Generate tool code with type validation using sanitized name
    fn_code = generate_tool_template(
        sanitized_name, 
        tool_config, 
        headers, 
        param_details, 
        base_url, 
        http_method, 
        description, 
        param_description_str
    )

    # Return BOTH sanitized name and function dict
    return sanitized_name, {"function": fn_code}


# =====================================================================
# HANDOFF TOOL GENERATION
# =====================================================================

def generate_universal_handoff_tool() -> str:
    """Generate the universal handoff tool that works for all agent stages"""
    return textwrap.dedent('''
@function_tool()
async def transfer_to_stage(context: RunContext, stage_name: str):
    """
    Transfer the conversation to a different agent stage with specialized tools and instructions.
    
    Args:
        context: The RunContext containing session information
        stage_name: Name of the stage to transfer to
        
    Returns:
        Success or error message about the transfer
    """
    print(f"\\\\n{'='*80}")
    print(f"🔄 HANDOFF TRIGGERED: Transferring to '{stage_name}'")
    print(f"{'='*80}")

    # Get session from context
    session = context.session
    agent = session._agent  # Access the agent directly

    await session.generate_reply(
        instructions=f"Transferring the conversation to {stage_name}"
    )
    
    # Get all agent configurations
    all_configs = context.session.userdata.get("all_configs", {})
    
    if not all_configs or "agents" not in all_configs:
        return "Error: No agent configurations available"
        
    if stage_name not in all_configs["agents"]:
        return f"Error: Stage '{stage_name}' not found."

    # Get target stage configuration
    target_config = all_configs["agents"][stage_name]
    
    # --- 1. PRESERVE STATIC TOOLS LOGIC ---
    preserved_tools = []
    for tool in agent.tools:
        tool_name = getattr(tool, '__name__', str(tool))
        # Add 'human_call_transfer' or any other static tool you want to keep
        if tool_name == "human_call_transfer":
            preserved_tools.append(tool)
            print(f" ✓ Preserving static tool: {tool_name}")

    # --- 2. BUILD NEW STAGE TOOLS ---
    new_stage_tools = []
    for tool_name, entry in target_config.get("tools", {}).items():
        try:
            code_str = entry["function"]
            safe_globals = {
                "function_tool": function_tool,
                "RunContext": RunContext,
                "httpx": httpx,
                "Optional": Optional,
                "__builtins__": __builtins__
            }
            ns = {}
            exec(code_str, safe_globals, ns)
            tool_fn = ns.get(tool_name)
            if tool_fn:
                new_stage_tools.append(tool_fn)
                print(f" ✓ Loaded stage tool: {tool_name}")
        except Exception as e:
            print(f" ❌ Error loading tool {tool_name}: {e}")
            continue

    final_tool_list = new_stage_tools + preserved_tools
    
    # --- 3. RECONSTRUCT INSTRUCTIONS WITH ALL DETAILS ---
    
    # Retrieve all dynamic variables from session.userdata
    userdata = context.session.userdata
    agent_name = userdata.get("agent_name", "")
    gender = userdata.get("gender", "")
    default_lang = userdata.get("default_lang", "English")
    room_id = userdata.get("room_id", "")
    phone_no = userdata.get("phone_no", "")
    genesys_cnv = userdata.get("genesys_cnv", "")
    participant_identity = userdata.get("participant_identity", "")
    alfursan_id = userdata.get("alfursan_id", "")

    # Build the "Base Message" (Dynamic Context)
    parts = []
    if gender:
        parts.append(f"You are a {gender} Voice assistant")
    if agent_name:
        parts.append(f"Your name is {agent_name}")
    if default_lang:
        parts.append(f"Talk to the user in {default_lang}")
    if genesys_cnv:
        parts.append(f"the genesys conversation id for this call is {genesys_cnv}")
    if participant_identity:
        parts.append(f"the participant identity for this call is {participant_identity}")
    if alfursan_id:
        parts.append(f"The alfursan id for this call is {alfursan_id}")
    if room_id:
        parts.append(f"Room ID for this call is {room_id}")
    if phone_no:
        parts.append(f"Phone number for this call is {phone_no}")

    base_context_str = ". ".join(parts)
    if base_context_str:
        base_context_str += "."

    # Get Global and Stage Instructions
    global_system_prompt = all_configs.get("global_system_prompt", "")
    new_instructions = target_config.get("instructions", "")
    
    # Note: 'new_instructions' already contains the combined prompts from expand_callstages...
    # so we just prepend our dynamic base context.
    
    final_instructions = f"{base_context_str}\\n\\n{new_instructions}"

    # --- 4. UPDATE AGENT ---
    try:
        await agent.update_instructions(final_instructions)
        await agent.update_tools(final_tool_list)
        print(f"✅ Agent updated successfully with {len(agent.tools)} tools")
    except Exception as e:
        print(f"❌ ERROR during agent update: {str(e)}")
        return f"Error updating agent: {str(e)}"

    # Update current stage in userdata
    userdata["current_stage"] = stage_name

    print(f"\\\\n{'='*80}")
    print(f"✅ HANDOFF COMPLETE: Now in '{stage_name}' stage")
    print(f"{'='*80}\\\\n")

    return f"Transferred to {stage_name}. Now assist the user with their request."
    ''').strip()




def generate_handoff_instructions(current_stage: str, all_stages: list) -> str:
    """
    Generate simple, generic instructions for when to use transfer_to_stage tool

    Args:
        current_stage: Name of the current stage
        all_stages: List of all available stage names

    Returns:
        Formatted handoff instructions
    """
    # Remove current stage from available transfers
    other_stages = [s for s in all_stages if s != current_stage]

    if not other_stages:
        return ""

    stages_list = ", ".join([f"'{s}'" for s in other_stages])

    instructions = f"""
***** STAGE HANDOFF *****

Current Stage: {current_stage}
Available Stages: {stages_list}

**CRITICAL HANDOFF RULES:**
1. If the user asks for a task or capability that you don't have tools for, IMMEDIATELY call transfer_to_stage(stage_name="STAGE_NAME") with the most relevant stage.

2. **DO NOT announce the transfer** - Do NOT say things like "let me transfer you", "I'll connect you to", "switching you to", etc. The transfer happens silently and seamlessly.

3. After calling transfer_to_stage, **DO NOT respond further** - The new stage will take over immediately and handle the user's request.

4. Match stage names semantically: If user asks about booking → look for a stage that indicates booking capability, if user asks about policies/FAQs → look for a stage that indicates faq ability, etc.

Example:
- User: "Can you book a hotel?"
- You: Call transfer_to_stage(stage_name="hotel_booking") or transfer_to_stage(stage_name="book_hotel") or whatever has booking of hotel and STOP - do not say anything else
"""

    return instructions.strip()


# =====================================================================
# MULTI-STAGE CONFIGURATION BUILDER
# =====================================================================

def expand_callstages_to_agents(base_config: Dict[str, Any]) -> Dict[str, Any]:
    """
    Expand callStages from Redis config into multi-agent structure
    
    Args:
        base_config: Complete configuration from Redis with callStages and tools
        
    Returns:
        Multi-agent configuration structure
    """
    call_stages = base_config.get("callStages", {})
    config_obj = base_config.get("config", {})
    
    if not call_stages:
        return None

    # Extract global prompts
    global_system_prompt = config_obj.get("systemPrompt", "")
    global_guardrails = config_obj.get("guardrailsPrompt", "")
    
    agents_config = {}
    greeting_stage = config_obj.get("greetingStage", "")
    initial_stage_name = None
    
    # Build list of all stage names for handoff instructions
    stage_names = list(call_stages.keys())

    for idx, (stage_name, stage_data) in enumerate(call_stages.items()):
        # Extract stage-specific prompt
        stage_prompt = stage_data.get("systemPrompt", "")
        stage_greeting = config_obj.get("greetingMessage", "")
        
        # Get tools for this stage
        selected_tools = stage_data.get("selectedTools", {})
        
        # Generate tool functions
        stage_tools = {}
        for tool_name, tool_config in selected_tools.items():
            sanitized_name, tool_func = create_tool_function(tool_name, tool_config)
            stage_tools[sanitized_name] = tool_func
            
        # Add handoff tool to every stage
        stage_tools["transfer_to_stage"] = {"function": generate_universal_handoff_tool()}
        
        # Generate handoff instructions for this stage
        handoff_instructions = generate_handoff_instructions(stage_name, stage_names)
        
        # Combine global system prompt + stage-specific prompt
        if global_system_prompt and stage_prompt:
             combined_instructions = f"{global_system_prompt}\n\n **STAGE SPECIFIC INSTRUCTIONS** \n\n{stage_prompt}"
        elif global_system_prompt:
             combined_instructions = global_system_prompt
        else:
             combined_instructions = stage_prompt
             
        # Append handoff instructions
        enhanced_instructions = f"{combined_instructions}\n\n{handoff_instructions}\n\n ***GLOBAL GUARDRAILS*** \n\n{global_guardrails}"
        
        # Build agent config for this stage
        agents_config[stage_name] = {
            "instructions": enhanced_instructions,
            "greeting": stage_greeting,
            "tools": stage_tools,
            "raw_stage_prompt": stage_prompt  # Store raw prompt for cleaner reconstruction if needed
        }
        
        # Set first stage as initial or use greetingStage
        if idx == 0:
            initial_stage_name = stage_name
        if greeting_stage and stage_name == greeting_stage:
            initial_stage_name = stage_name

    if not agents_config:
        return None
        
    # If no greeting stage specified, use the first one
    if not initial_stage_name:
        initial_stage_name = list(agents_config.keys())[0]

    return {
        "agents": agents_config,
        "initial_agent": initial_stage_name,
        "global_system_prompt": global_system_prompt  # <--- CRITICAL: Saved for prompt reconstruction
    }



# =====================================================================
# MAIN DATA GENERATION FUNCTION
# =====================================================================

def data_gen(HOST, PORT, PASSWORD, EMAIL_KEY):
    """
    Main function to extract configuration from Redis and prepare agent configuration.
    Supports both mono-prompt (single agent) and multi-stage (handoff) modes.

    Returns:
        Tuple containing all necessary configuration data including multi-agent setup
    """
    r = redis.Redis(host=HOST, port=PORT, password=PASSWORD, decode_responses=True)
    try:
        r.ping()
        print("Connected to Redis!")
    except Exception as exc:
        print("Failed to connect to Redis:", exc)
        return

    keys = r.keys("*")
    keys = [k for k in keys]

    chosen_key = find_matching_key(keys, EMAIL_KEY)
    if not chosen_key:
        print(f"Provided email/key '{EMAIL_KEY}' not found in Redis keys.")
        # print("Available keys (first 50):")
        # for k in keys[:50]:
        #     print("  ", k)
        # return
        pass

    raw = None
    data = None

    if chosen_key:
        print(f"Chosen key: {chosen_key}")

        raw = r.get(chosen_key)
        if raw is None:
            print(f"No value for key {chosen_key}")
            return

        # parse JSON

        s = raw if isinstance(raw, str) else raw.decode("utf-8", errors="ignore")
        data = safe_json_load(s)
    
    if data is None:
        print("Falling back to local default config file ./saudia_default.json")
        with open("./saudia_default.json", "r") as f:
            data = json.load(f)
        # print(data)
        # print(f"Data: {data}")
        # print(f"Failed to parse JSON stored at key {chosen_key} (raw length {len(s)})")
        # return
            data = data["data"]

    

    config_obj = data.get("config", {})

    extracted_email = config_obj.get("agent", {}).get("user", {}).get("email")
    orgID = config_obj.get("agent", {}).get("user", {}).get("organization")
    user_name = config_obj.get("agent", {}).get("name")
    systemPrompt = config_obj.get("systemPrompt")
    greetingMessage = config_obj.get("greetingMessage")
    agent_name = config_obj.get("variables", {}).get("AGENT_NAME")
    gender = config_obj.get("variables", {}).get("GENDER")
    default_lang = config_obj.get("variables", {}).get("DEFAULT_LANGUAGE")
    model_config = data.get("model_config", {})
    model_voice = config_obj.get("voice","")
    # base_url = tool_config.get("http", {}).get("baseUrlPattern", "")
    base_url = tool_base_url
    print(f"Base URL: {base_url}")

    # Check isMonoPrompt flag
    is_mono_prompt = config_obj.get("isMonoPrompt", True)
    print(f"\n🔍 isMonoPrompt flag: {is_mono_prompt}")

    templates = {}
    all_configs = {}

    if is_mono_prompt:
        # === MONO-PROMPT MODE (Original single-agent behavior) ===
        print("📝 Using MONO-PROMPT mode (single agent)")

        tools = data.get("tools", {})

        if isinstance(tools, dict) and tools:
            for tool_name, tool_config in tools.items():
                # ✅ FIX: Use sanitized name as key!
                sanitized_name, tool_func = create_tool_function(tool_name, tool_config)
                templates[sanitized_name] = tool_func

        # Create default all_configs for mono-prompt mode
        all_configs = {
            "agents": {
                "default": {
                    "instructions": systemPrompt,
                    "greeting": greetingMessage,
                    "tools": templates
                }
            },
            "initial_agent": "default"
        }

        print(f"✓ Generated {len(templates)} tool(s) for single agent")

    else:
        # === MULTI-STAGE MODE (Agent handoffs) ===
        print("🔄 Using MULTI-STAGE mode (agent handoffs)")

        # Expand callStages into multi-agent configuration
        all_configs = expand_callstages_to_agents(data)

        if not all_configs:
            print("⚠ Failed to expand stages, falling back to mono-prompt mode")
            # Fallback to mono-prompt
            templates = {}
            all_configs = {
                "agents": {
                    "default": {
                        "instructions": systemPrompt,
                        "greeting": greetingMessage,
                        "tools": {}
                    }
                },
                "initial_agent": "default"
            }
        else:
            # Get initial agent configuration
            initial_agent_id = all_configs.get("initial_agent", "default")
            initial_config = all_configs["agents"][initial_agent_id]

            systemPrompt = initial_config.get("instructions", systemPrompt)
            greetingMessage = initial_config.get("greeting", greetingMessage)
            templates = initial_config.get("tools", {})

            print(f"✓ Expanded {len(all_configs['agents'])} stage(s) with handoff instructions")
            print(f"✓ Initial stage: {initial_agent_id}")
            print(f"✓ Initial stage has {len(templates)} tool(s)")
    
    return (
        chosen_key,
        extracted_email,
        systemPrompt,
        greetingMessage,
        templates,
        user_name,
        agent_name,
        gender,
        default_lang,
        orgID,
        model_config,
        all_configs,  # Multi-agent configuration
        model_voice
    )


# =====================================================================
# MAIN EXECUTION
# =====================================================================

if __name__ == "__main__":
    email = "Manish.pathak@whilter.ai"
    HOST = os.getenv("REDIS_HOST")
    PORT = 6380
    PASSWORD = os.getenv("REDIS_PASSWORD")

    result = data_gen(HOST, PORT, PASSWORD, EMAIL_KEY=email)

    if result:
        (
            chosen_key,
            extracted_email,
            systemPrompt,
            greetingMessage,
            templates,
            user_name,
            agent_name,
            gender,
            default_lang,
            orgID,
            model_config,
            all_configs,
            model_voice
        ) = result

        print("This is result:", len(result), type(result))

        # output_path = "agent_full_config_dump.txt"

        # with open(output_path, "w", encoding="utf-8") as f:
        #     f.write("=========== FULL AGENT CONFIGURATION DUMP ===========\n")
        #     f.write(f"Chosen Redis Key: {chosen_key}\n")
        #     f.write(f"Email: {extracted_email}\n")
        #     f.write(f"Agent Name: {agent_name}\n")
        #     f.write(f"Organization ID: {orgID}\n")
        #     f.write("\n=====================================================\n\n")

        #     agents = all_configs.get("agents", {})
        #     initial_agent = all_configs.get("initial_agent", "default")

        #     for agent_name_key, agent_data in agents.items():
        #         f.write(f"\n\n################# AGENT: {agent_name_key} #################\n")
        #         f.write(f"Is Initial Agent: {agent_name_key == initial_agent}\n\n")

        #         # === Instructions ===
        #         f.write("----- INSTRUCTIONS -----\n")
        #         f.write(agent_data.get("instructions", "") + "\n\n")

        #         # === Greeting ===
        #         f.write("----- GREETING -----\n")
        #         f.write(agent_data.get("greeting", "") + "\n\n")

        #         # === Tools ===
        #         f.write("----- TOOLS -----\n")
        #         tools = agent_data.get("tools", {})
        #         if not tools:
        #             f.write("(No tools defined)\n\n")
        #         else:
        #             for tool_name, tool_data in tools.items():
        #                 f.write(f"\n--- Tool: {tool_name} ---\n")
        #                 f.write(tool_data.get("function", "NO FUNCTION CODE") + "\n")

        #     f.write("\n================= END OF CONFIG DUMP =================\n")

        # print(f"\n📁 Saved ALL agent prompts + tools to: {output_path}\n")

        # print("\n" + "="*80)
        # print("=== Configuration Summary ===")
        # print("="*80)
        # print(f"Email: {result[1]}")
        # print(f"Agent Name: {result[6]}")
        # print(f"Organization ID: {result[9]}")
        # print(f"Number of tools in initial stage: {len(result[4])}")
        # print(f"\nMulti-agent config preview:")
        # print(f"  Agents: {list(result[11].get('agents', {}).keys())}")
        # print(f"  Initial agent: {result[11].get('initial_agent', 'N/A')}")
        # print("="*80)