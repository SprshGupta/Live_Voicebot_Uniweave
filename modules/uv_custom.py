# # stt.py (generic, tool-agnostic STT with history-aware param extraction and unified tool execution)
# import base64
# import json
# import wave
# from io import BytesIO
# from typing import Any, Optional, List, Dict, Tuple
# import httpx
# import logging
# from livekit import rtc
# from livekit.agents.stt.stt import (
#     STT,
#     STTCapabilities,
#     SpeechEvent,
#     SpeechEventType,
#     SpeechData,
# )
# from livekit.agents import Agent
# from Agent_Working import agent_default
# import uuid
# import inspect
# from pydantic import BaseModel
# from types import SimpleNamespace
# import re
# from datetime import datetime, timedelta, date
# import calendar


# logger = logging.getLogger(__name__)

# MISSING_PLACEHOLDERS = {
#     "", None, "unknown", "n/a", "na", "none", "null",
#     "not provided", "unspecified", "unk", "n/a.", "n.a.", "nil"
# }


# def _is_missing_val(v: Any) -> bool:
#     """Return True when a value should be considered 'missing'."""
#     if v is None:
#         return True
#     if isinstance(v, str):
#         s = v.strip().lower()
#         return s in MISSING_PLACEHOLDERS or s == "" or s == "?"
#     return False


# def extract_first_json_object(s: str):
#     """Return first balanced JSON object found in s (obj, start_idx, end_idx)."""
#     if not s:
#         return None, -1, -1
#     start = s.find("{")
#     if start == -1:
#         return None, -1, -1
#     depth = 0
#     in_str = False
#     esc = False
#     for i in range(start, len(s)):
#         ch = s[i]
#         if ch == '"' and not esc:
#             in_str = not in_str
#         if not in_str:
#             if ch == "{":
#                 depth += 1
#             elif ch == "}":
#                 depth -= 1
#         if ch == "\\" and not esc:
#             esc = True
#         else:
#             esc = False
#         if depth == 0 and not in_str:
#             candidate = s[start: i + 1]
#             try:
#                 obj = json.loads(candidate)
#                 return obj, start, i + 1
#             except Exception:
#                 return None, start, i + 1
#     return None, start, -1


# def _normalize_schema_obj(schema_obj):
#     """Make tool schema JSON-serializable if possible."""
#     if schema_obj is None:
#         return None
#     if isinstance(schema_obj, dict):
#         return schema_obj
#     if isinstance(schema_obj, BaseModel):
#         return schema_obj.dict()
#     if hasattr(schema_obj, "schema") and callable(schema_obj.schema):
#         try:
#             return schema_obj.schema()
#         except Exception:
#             pass
#     if hasattr(schema_obj, "dict") and callable(schema_obj.dict):
#         try:
#             return schema_obj.dict()
#         except Exception:
#             pass
#     if callable(schema_obj):
#         try:
#             result = schema_obj()
#             if isinstance(result, dict):
#                 return result
#         except Exception:
#             pass
#     try:
#         return json.loads(json.dumps(schema_obj, default=lambda o: getattr(o, "__dict__", str(o))))
#     except Exception:
#         return None


# def jsonify_tools(tools: Optional[list]) -> Optional[list[dict]]:
#     """Convert local tool objects into OpenAI-style function dicts."""
#     if not tools:
#         return None
#     parsed = []
#     for t in tools:
#         try:
#             name = getattr(t, "name", None) or getattr(t, "__name__", None)
#             schema_candidate = None
#             if hasattr(t, "schema"):
#                 schema_candidate = getattr(t, "schema")
#             elif hasattr(t, "raw_schema"):
#                 schema_candidate = getattr(t, "raw_schema")
#             elif hasattr(t, "get_schema"):
#                 schema_candidate = getattr(t, "get_schema")
#             else:
#                 if isinstance(t, dict) and "schema" in t:
#                     schema_candidate = t["schema"]

#             schema = _normalize_schema_obj(schema_candidate)

#             func = {
#                 "name": name or (schema.get("name") if isinstance(schema, dict) else "unnamed_tool"),
#                 "description": "",
#                 "parameters": {"type": "object", "properties": {}}
#             }

#             if isinstance(schema, dict):
#                 if "description" in schema and not func["description"]:
#                     func["description"] = schema.get("description") or func["description"]

#                 if "parameters" in schema and isinstance(schema["parameters"], dict):
#                     func["parameters"] = schema["parameters"]
#                 else:
#                     props = schema.get("properties") or schema.get("args") or schema.get("parameters", {}).get("properties")
#                     if isinstance(props, dict) and props:
#                         func["parameters"]["properties"] = props
#                     else:
#                         func["parameters"]["properties"] = func["parameters"].get("properties", {})

#                 if "required" in schema and isinstance(schema["required"], (list, tuple)):
#                     func["parameters"]["required"] = list(schema["required"])

#             try:
#                 json.dumps(func)
#             except TypeError:
#                 func = json.loads(json.dumps(func, default=lambda o: str(o)))

#             parsed.append(func)
#         except Exception:
#             logger.exception("Error serializing tool %s", getattr(t, "name", str(t)))
#             continue
#     return parsed if parsed else None


# def strip_json_objects(s: str) -> str:
#     """Remove JSON objects embedded in assistant text (keeps the natural text)."""
#     out = s
#     while True:
#         maybe_obj, start, end = extract_first_json_object(out)
#         if not maybe_obj:
#             break
#         if start != -1:
#             if end != -1:
#                 out = out[:start] + out[end:]
#             else:
#                 out = out[:start]
#     return out


# # ---------- Generic helpers (tool-agnostic) ----------
# def _filter_missing_param_names(missing: List[str]) -> List[str]:
#     """Filter out internal/system param names before asking user for them."""
#     if not missing:
#         return []
#     internal_names = {"ctx", "_ctx", "_raw_args", "_llm_prompt", "ctx_prompt", "prompt", "session"}
#     return [m for m in missing if m not in internal_names]


# def _add_system_prompt_addition(self, text: str):
#     """Append a system prompt addition only if a near-duplicate doesn't already exist."""
#     if not text:
#         return
#     for existing in getattr(self, "_system_prompt_additions", []):
#         if existing == text or existing.startswith(text) or text.startswith(existing):
#             return
#     self._system_prompt_additions.append(text)


# def _parse_relative_day(token: str, ref: date = None) -> Optional[date]:
#     ref = ref or date.today()
#     t = token.lower().strip()
#     if t == "today":
#         return ref
#     if t == "tomorrow":
#         return ref + timedelta(days=1)
#     if t in ("day after tomorrow", "day-after-tomorrow", "dayaftertomorrow"):
#         return ref + timedelta(days=2)
#     m = re.match(r'^(next|this)\s+([a-zA-Z]+)$', t)
#     if m:
#         which, weekday = m.groups()
#         try:
#             target_idx = list(calendar.day_name).index(weekday.capitalize())
#         except ValueError:
#             return None
#         current_idx = ref.weekday()
#         if which == "this":
#             days_ahead = (target_idx - current_idx) % 7
#             return ref + timedelta(days=days_ahead)
#         else:
#             days_ahead = ((target_idx - current_idx) % 7) + 7
#             return ref + timedelta(days=days_ahead)
#     return None


# def _parse_date_from_text(text: str, ref: date = None) -> Optional[str]:
#     """Try to parse a date from text; returns ISO date string or None."""
#     if not text:
#         return None
#     ref = ref or date.today()
#     text = text.strip()

#     # numeric forms
#     patterns = [
#         r'\b(\d{4}-\d{2}-\d{2})\b',
#         r'\b(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\b',
#     ]
#     for pat in patterns:
#         m = re.search(pat, text)
#         if m:
#             s = m.group(1)
#             for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y", "%d-%m-%y"):
#                 try:
#                     dt = datetime.strptime(s, fmt).date()
#                     return dt.isoformat()
#                 except Exception:
#                     continue
#             parts = re.split(r'[/-]', s)
#             if len(parts) == 3:
#                 try:
#                     d, mth, y = int(parts[0]), int(parts[1]), int(parts[2])
#                     if y < 100:
#                         y += 2000
#                     dt = date(y, mth, d)
#                     return dt.isoformat()
#                 except Exception:
#                     pass

#     # month name forms e.g. '28 October 2025' or 'Oct 28 2025'
#     month_names = '|'.join(list(calendar.month_name[1:]) + list(calendar.month_abbr[1:]))
#     m = re.search(r'\b(\d{1,2})\s+(%s)\s+(\d{4})\b' % month_names, text, flags=re.IGNORECASE)
#     if m:
#         d, mon, y = int(m.group(1)), m.group(2), int(m.group(3))
#         try:
#             mon_num = list(calendar.month_name).index(mon.capitalize())
#         except ValueError:
#             try:
#                 mon_num = list(calendar.month_abbr).index(mon.capitalize())
#             except Exception:
#                 mon_num = None
#         if mon_num:
#             try:
#                 dt = date(y, mon_num, d)
#                 return dt.isoformat()
#             except Exception:
#                 pass

#     # short month + day
#     m = re.search(r'\b([A-Za-z]{3,9})\s+(\d{1,2})(?:[,\s]+(\d{4}))?\b', text)
#     if m:
#         mon, d, y = m.group(1), int(m.group(2)), m.group(3)
#         try:
#             mon_num = list(calendar.month_name).index(mon.capitalize())
#         except ValueError:
#             try:
#                 mon_num = list(calendar.month_abbr).index(mon.capitalize())
#             except Exception:
#                 mon_num = None
#         if mon_num:
#             year = int(y) if y else ref.year
#             try:
#                 dt = date(year, mon_num, d)
#                 return dt.isoformat()
#             except Exception:
#                 pass

#     # relative words
#     tokens = re.findall(r'\b(?:today|tomorrow|day after tomorrow|next \w+|this \w+|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b',
#                         text, flags=re.IGNORECASE)
#     if tokens:
#         for t in tokens:
#             dt = _parse_relative_day(t, ref)
#             if dt:
#                 return dt.isoformat()

#     return None


# def _extract_entities_from_text(text: str) -> Dict[str, Any]:
#     """
#     Generic entity extraction from free text. Returns a dict with keys:
#       - dates: ISO date(s)
#       - emails: list
#       - phones: list
#       - pnr: first match (6 alnum)
#       - key_values: dict from 'key: value' or 'key = value' patterns
#       - quoted: list of quoted phrases (useful for explicit values)
#       - words: short capitalized words as possible names/locations
#     This extraction is intentionally generic and domain-agnostic.
#     """
#     out: Dict[str, Any] = {}
#     t = text or ""

#     # emails
#     emails = re.findall(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b', t)
#     if emails:
#         out['emails'] = list(dict.fromkeys(emails))

#     # phones (10-15 digits)
#     phones = re.findall(r'\b\d{10,15}\b', t)
#     if phones:
#         out['phones'] = list(dict.fromkeys(phones))

#     # pnr-like (6 alnum)
#     pnr = re.search(r'\b([A-Z0-9]{6})\b', t.upper())
#     if pnr:
#         out['pnr'] = pnr.group(1)

#     # key:value pairs
#     kv = {}
#     for m in re.finditer(r'(\b[\w- ]+?)\s*[:=]\s*("?[^,;"]+?"?)(?:[,;]|$)', t):
#         k = m.group(1).strip().lower()
#         v = m.group(2).strip().strip('"').strip()
#         kv[k] = v
#     if kv:
#         out['key_values'] = kv

#     # quoted phrases
#     quoted = re.findall(r'"([^"]+)"|\'([^\']+)\'', t)
#     quoted = [q[0] or q[1] for q in quoted]
#     if quoted:
#         out['quoted'] = quoted

#     # Date extraction (return first found)
#     date_iso = _parse_date_from_text(t)
#     if date_iso:
#         out['date'] = date_iso

#     # Capitalized words (possible Names/Places)
#     caps = re.findall(r'\b([A-Z][a-z]{1,}(?:\s+[A-Z][a-z]{1,}){0,2})\b', t)
#     if caps:
#         out['capitalized'] = list(dict.fromkeys(caps))

#     return out


# # -------------------------
# # Main class (generic)
# # -------------------------

# class UV_STT(STT[SpeechEvent]):
#     def __init__(self, base_url: str, system_prompt: Optional[str] = None, agent: Optional[Agent] = None,):
#         super().__init__(capabilities=STTCapabilities(streaming=False, interim_results=False))
        
#         if base_url.rstrip("/").endswith("chat/completions"):
#             self.url = base_url.rstrip("/")
#         else:
#             self.url = base_url.rstrip("/") + "/v1/chat/completions"
            

#         self.agent = agent or Agent()
#         self.base_system_prompt = system_prompt or agent_default.instructions
#         self.tools = self.agent.tools or agent_default.tools
#         # self.tools = self.agent.tools or []
#         # self.system_prompt = system_prompt or (agent_default.instructions)
#         # self.tools = agent_default.tools or []

#         self.chat_history: List[Dict[str, Any]] = []
#         self._system_prompt_additions: List[str] = []
#         self.func_map: Dict[str, Dict[str, Any]] = {}


#     def set_agent(self, agent: Agent):
#         self.agent = agent
#         self.system_prompt = agent.instructions
#         self.tools = agent.tools or []
        
#         self.agent = agent or Agent()
#         self.base_system_prompt = self.agent.instructions or agent_default.instructions
#         self.tools = self.agent.tools or agent_default.tools

#         self.chat_history: List[Dict[str, Any]] = []
#         self._system_prompt_additions: List[str] = []
#         self.func_map: Dict[str, Dict[str, Any]] = {}

# # class CustomSTT(STT[SpeechEvent]):
# #     def __init__(self, base_url: str, system_prompt: Optional[str] = None):
# #         super().__init__(capabilities=STTCapabilities(streaming=False, interim_results=False))

# #         if base_url.rstrip("/").endswith("chat/completions"):
# #             self.url = base_url.rstrip("/")
# #         else:
# #             self.url = base_url.rstrip("/") + "/v1/chat/completions"

# #         self.base_system_prompt = system_prompt or agent_default.instructions
# #         self.tools = agent_default.tools

# #         # chat/history state
# #         self.chat_history: List[Dict[str, Any]] = []
# #         self._system_prompt_additions: List[str] = []
# #         self.func_map: Dict[str, Dict[str, Any]] = {}

#     def _build_system_prompt(self) -> str:
#         parts = [self.base_system_prompt]
#         parts.extend(self._system_prompt_additions)
#         return "\n\n".join(parts)

#     def add_to_history(self, role: str, content: Any, name: Optional[str] = None):
#         message = {"role": role, "content": content}
#         if name:
#             message["name"] = name
#         self.chat_history.append(message)
#         logger.debug("Added to history: role=%s name=%s len=%d", role, name, len(str(content)))

#     def clear_history(self):
#         self.chat_history = []
#         self._system_prompt_additions = []
#         logger.info("Chat history cleared")

#     def get_history(self) -> List[Dict[str, Any]]:
#         return list(self.chat_history)

#     def set_history(self, history: List[Dict[str, Any]]):
#         self.chat_history = list(history)
#         logger.info("Chat history set to %d messages", len(history))

#     def extract_params_from_history(self, tool_name: str, current_args: dict) -> dict:
#         """
#         Generic extraction for missing parameters using heuristic NLU over user messages
#         and prior assistant tool calls.
#         """
#         if not self.chat_history or current_args is None:
#             return current_args or {}

#         # ensure func_map populated
#         parsed_functions = jsonify_tools(self.tools) or []
#         if not self.func_map:
#             self.func_map = {f["name"]: f for f in parsed_functions}

#         func_schema = self.func_map.get(tool_name)
#         props = func_schema.get("parameters", {}).get("properties", {}) if func_schema else {}
#         required = func_schema.get("parameters", {}).get("required", []) if func_schema else []

#         updated = dict(current_args or {})
#         # set of param names we might try to fill
#         candidate_params = set(required or []) | set((current_args or {}).keys()) | set(props.keys())

#         # find which are missing
#         missing = [p for p in candidate_params if p not in updated or _is_missing_val(updated.get(p))]

#         if not missing:
#             return updated

#         logger.debug("Looking for missing params %s in history", missing)

#         # reverse history
#         for msg in reversed(self.chat_history):
#             role = msg.get("role")
#             content = msg.get("content", "") or ""
#             if not isinstance(content, str):
#                 content = str(content)

#             # If assistant previously made a function/tool call, extract params from that JSON
#             if role == "assistant" and isinstance(content, str):
#                 try:
#                     cand = json.loads(content)
#                     if isinstance(cand, dict) and cand.get("name") == tool_name:
#                         params = cand.get("parameters", {}) or {}
#                         for p in missing[:]:
#                             if p in params and not _is_missing_val(params[p]):
#                                 updated[p] = params[p]
#                                 missing.remove(p)
#                                 logger.debug("Filled %s from previous assistant tool call", p)
#                 except Exception:
#                     pass

#             # For user messages, run generic entity extraction and try to map entities to params
#             if role == "user":
#                 text = content.strip()
#                 if not text:
#                     continue
#                 ents = _extract_entities_from_text(text)

#                 # map common types automatically
#                 for p in missing[:]:
#                     pl = p.lower()
#                     # date-like param names
#                     if "date" in pl or "day" in pl:
#                         if "date" in ents:
#                             updated[p] = ents["date"]; missing.remove(p); logger.debug("Filled %s with date %s", p, ents["date"]); continue
#                     # email
#                     if "email" in pl and "emails" in ents:
#                         updated[p] = ents["emails"][0]; missing.remove(p); logger.debug("Filled %s with email", p); continue
#                     # phone
#                     if ("phone" in pl or "mobile" in pl or "tel" in pl) and "phones" in ents:
#                         updated[p] = ents["phones"][0]; missing.remove(p); logger.debug("Filled %s with phone", p); continue
#                     # pnr-like
#                     if "pnr" in pl and "pnr" in ents:
#                         updated[p] = ents["pnr"]; missing.remove(p); logger.debug("Filled %s with pnr", p); continue

#                 # key:value direct matches
#                 if "key_values" in ents:
#                     kv = ents["key_values"]
#                     for p in missing[:]:
#                         if p.lower() in kv:
#                             updated[p] = kv[p.lower()]; missing.remove(p); logger.debug("Filled %s from key_values", p)

#                 # literal matches like "destination Chandigarh"
#                 for p in missing[:]:
#                     pl = p.lower()
#                     literal_match = re.search(r'\b' + re.escape(p) + r'\b\s*[:=]?\s*([A-Za-z0-9\s\-\,]+)', text, flags=re.IGNORECASE)
#                     if literal_match:
#                         v = literal_match.group(1).strip()
#                         v = re.split(r'\b(on|for|tomorrow|next|at)\b', v, maxsplit=1, flags=re.IGNORECASE)[0].strip()
#                         if v:
#                             updated[p] = v
#                             missing.remove(p)
#                             logger.debug("Filled %s from literal match '%s'", p, v)
#                             continue

#                 # fallback: quoted or capitalized tokens
#                 for p in missing[:]:
#                     if "quoted" in ents and ents["quoted"]:
#                         updated[p] = ents["quoted"][0]; missing.remove(p); logger.debug("Filled %s from quoted", p); continue
#                     if "capitalized" in ents and ents["capitalized"]:
#                         updated[p] = ents["capitalized"][0]; missing.remove(p); logger.debug("Filled %s from capitalized token", p); continue

#             if not missing:
#                 break

#         if updated != current_args:
#             logger.info("extract_params_from_history updated: %s", list(updated.keys()))
#         return updated

#     def _generate_missing_param_prompt(self, tool_name: str, missing_params: List[str]) -> str:
#         """Return a short, polite English prompt asking for missing parameters (internal keys filtered)."""
#         if not missing_params:
#             return "I need additional information to continue."

#         filtered = _filter_missing_param_names(missing_params)
#         if not filtered:
#             return "I need additional information to continue."

#         # try to get descriptions from schema if available
#         func_schema = self.func_map.get(tool_name)
#         props = func_schema.get("parameters", {}).get("properties", {}) if func_schema else {}

#         def label(p: str) -> str:
#             info = props.get(p, {}) if isinstance(props, dict) else {}
#             desc = info.get("description") if isinstance(info, dict) else None
#             if desc and isinstance(desc, str) and desc.strip():
#                 return desc.strip()
#             return p.replace("_", " ").replace("-", " ").strip()

#         labels = [label(p) for p in filtered]
#         if len(labels) == 1:
#             return f"Could you please provide {labels[0]}?"
#         if len(labels) == 2:
#             return f"Could you please provide {labels[0]} and {labels[1]}?"
#         return f"Could you please provide the following information: {', '.join(labels[:-1])}, and {labels[-1]}?"

#     def _build_messages_with_history(self, audio_b64: str, system_text: str, include_tools: bool = True) -> List[Dict[str, Any]]:
#         messages = [{"role": "system", "content": system_text}]
#         for msg in self.chat_history:
#             if msg.get("role") != "system":
#                 messages.append(msg)
#         user_content = [{"type": "input_audio", "input_audio": {"data": audio_b64, "format": "wav"}}]
#         messages.append({"role": "user", "content": user_content})
#         return messages

#     async def try_invoke_tool(self, name: str, args: Any = None, run_ctx: Any = None):
#         """
#         Invoke a local tool if present. If the tool's schema requires args that are missing,
#         returns {'__missing_args__': [...]} (internal keys filtered out).
#         """
#         if not name:
#             return None

#         if isinstance(args, str):
#             try:
#                 args = json.loads(args)
#             except Exception:
#                 args = {}

#         parsed_functions = jsonify_tools(self.tools) or []
#         if not self.func_map:
#             self.func_map = {f["name"]: f for f in parsed_functions}
#         func_schema = self.func_map.get(name)
#         required_by_schema = set((func_schema or {}).get("parameters", {}).get("required", []) or [])

#         args = dict(args or {})
#         placeholder_keys = [k for k, v in list(args.items()) if _is_missing_val(v)]
#         for k in placeholder_keys:
#             args.pop(k, None)

#         # sanitize internal keys
#         internal_keys = {"ctx", "_ctx", "_raw_args", "_llm_prompt", "ctx_prompt", "prompt", "session"}
#         do_not_strip = set()
#         # inspect tools to see if positional args must be preserved
#         try:
#             for t in (self.tools or []):
#                 tname = getattr(t, "name", None) or getattr(t, "__name__", None)
#                 if not tname and isinstance(t, dict) and t.get("function"):
#                     tname = t["function"].get("name")
#                 if tname != name:
#                     continue
#                 callable_obj = t if callable(t) and not inspect.isclass(t) else getattr(t, "function", None) if hasattr(t, "function") else None
#                 if callable_obj:
#                     try:
#                         sig = inspect.signature(callable_obj)
#                         params = list(sig.parameters.values())
#                         if params:
#                             first = params[0]
#                             if first.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD) and first.default is inspect._empty:
#                                 do_not_strip.add(first.name)
#                     except Exception:
#                         pass
#                 break
#         except Exception:
#             pass

#         for k in list(internal_keys):
#             if k in args and k not in required_by_schema and k not in do_not_strip:
#                 args.pop(k, None)

#         # validate required params
#         if func_schema:
#             required = func_schema.get("parameters", {}).get("required", []) or []
#             missing = []
#             for k in required:
#                 if k not in args or _is_missing_val(args.get(k)):
#                     missing.append(k)
#             if missing:
#                 filtered_missing = _filter_missing_param_names(missing)
#                 logger.debug("Tool %s missing args %s -> filtered %s", name, missing, filtered_missing)
#                 return {"__missing_args__": filtered_missing}

#         # locate and call the tool
#         for t in (self.tools or []):
#             tname = getattr(t, "name", None) or getattr(t, "__name__", None)
#             if not tname and isinstance(t, dict) and t.get("function"):
#                 tname = t["function"].get("name")
#             if tname != name:
#                 continue

#             try:
#                 callable_obj = None
#                 if callable(t) and not inspect.isclass(t):
#                     callable_obj = t
#                 elif hasattr(t, "function") and callable(getattr(t, "function")):
#                     callable_obj = getattr(t, "function")
#                 elif isinstance(t, dict) and callable(t.get("function")):
#                     callable_obj = t.get("function")

#                 if not callable_obj:
#                     continue

#                 kwargs = dict(args or {})

#                 try:
#                     sig = inspect.signature(callable_obj)
#                     params = list(sig.parameters.values())
#                 except Exception:
#                     sig = None
#                     params = []

#                 positional_args = []
#                 if params:
#                     first = params[0]
#                     if first.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD):
#                         first_name = first.name
#                         if first_name in kwargs:
#                             positional_args.append(kwargs.pop(first_name))
#                         else:
#                             if run_ctx is not None:
#                                 positional_args.append(run_ctx)
#                             else:
#                                 rc = getattr(self, "current_run_ctx", None)
#                                 if rc is not None:
#                                     positional_args.append(rc)
#                                 else:
#                                     placeholder = SimpleNamespace(
#                                         request_id=getattr(self, "last_request_id", None),
#                                         language=getattr(self, "last_language", None),
#                                         user_input=kwargs.get("user_input") or "",
#                                         tools=self.tools,
#                                     )
#                                     positional_args.append(placeholder)

#                 for internal in ("_raw_args", "_llm_prompt", "ctx_prompt"):
#                     kwargs.pop(internal, None)

#                 if inspect.iscoroutinefunction(callable_obj):
#                     return await callable_obj(*positional_args, **kwargs)
#                 else:
#                     res = callable_obj(*positional_args, **kwargs)
#                     if inspect.isawaitable(res):
#                         return await res
#                     return res

#             except TypeError as te:
#                 logger.exception("Invoking tool %s failed TypeError: %s", name, te)
#                 # return missing params if detectable
#                 func_schema = self.func_map.get(name)
#                 if func_schema:
#                     req = func_schema.get("parameters", {}).get("required", [])
#                     if req:
#                         return {"__missing_args__": _filter_missing_param_names(list(req))}
#                 # try signature-based inspection
#                 try:
#                     for t in (self.tools or []):
#                         tname = getattr(t, "name", None) or getattr(t, "__name__", None)
#                         if tname == name:
#                             callable_obj = t if callable(t) else getattr(t, "function", None) if hasattr(t, "function") else None
#                             break
#                     if callable_obj:
#                         sig = inspect.signature(callable_obj)
#                         missing_params = []
#                         for pname, p in sig.parameters.items():
#                             if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD) and p.default is inspect._empty:
#                                 if pname not in args:
#                                     missing_params.append(pname)
#                         if missing_params:
#                             return {"__missing_args__": _filter_missing_param_names(missing_params)}
#                 except Exception:
#                     pass
#                 return {"__missing_args__": ["<unknown>"]}
#             except Exception:
#                 logger.exception("Invoking tool %s failed", name)
#                 return {"error": f"tool {name} invocation failed"}

#         logger.debug("Tool %s not found locally", name)
#         return None

#     async def _llm_call_with_tool_result_stream(self, fname: str, tool_result: Any, system_text: str, user_audio_placeholder: str, timeout: float):
#         """Stream chunks from LLM to summarize tool result (generic system prompt)."""
#         tool_content = tool_result if isinstance(tool_result, str) else json.dumps(tool_result, ensure_ascii=False)

#         followup_system_prompt = (
#             "You are a helpful assistant. You have received structured tool results from a backend call. "
#             "Respond naturally in clear English, with a polite and professional tone. "
#             "Do not output JSON or code. Summarize the tool result in 1-3 short sentences."
#         )

#         messages = [
#             {"role": "system", "content": followup_system_prompt},
#             {"role": "user", "content": user_audio_placeholder},
#             {"role": "tool", "name": fname, "content": tool_content},
#         ]

#         payload = {"model": "self-hosted", "stream": True, "messages": messages}
#         headers = {"Content-Type": "application/json"}

#         async with httpx.AsyncClient(timeout=timeout) as client:
#             async with client.stream("POST", self.url, json=payload, headers=headers) as resp:
#                 resp.raise_for_status()
#                 last_parsed = None
#                 async for raw_line in resp.aiter_lines():
#                     if not raw_line:
#                         continue
#                     line = raw_line.strip()
#                     json_data = line[6:].strip() if line.startswith("data: ") else line
#                     if json_data == "[DONE]":
#                         break
#                     try:
#                         obj = json.loads(json_data)
#                         last_parsed = obj
#                     except Exception:
#                         continue

#                     choice = (obj.get("choices") or [{}])[0]
#                     delta = choice.get("delta", {}) or {}
#                     content = delta.get("content")
#                     if content:
#                         yield content
#                         continue

#                 if last_parsed:
#                     choices = last_parsed.get("choices") or []
#                     if choices:
#                         first = choices[0]
#                         msg = first.get("message") or {}
#                         text = msg.get("content") or first.get("text")
#                         if text:
#                             yield text
#                             return
#                     fallback_text = last_parsed.get("transcription") or last_parsed.get("text")
#                     if fallback_text:
#                         yield fallback_text
#                         return

#     async def _llm_call_with_tool_result(self, fname: str, tool_result: Any, system_text: str, user_audio_placeholder: str, timeout: float):
#         acc = []
#         try:
#             async for chunk in self._llm_call_with_tool_result_stream(fname, tool_result, system_text, user_audio_placeholder, timeout):
#                 acc.append(chunk)
#         except Exception:
#             try:
#                 tool_content = tool_result if isinstance(tool_result, str) else json.dumps(tool_result, ensure_ascii=False)
#                 followup_system_prompt = (
#                     "You are a helpful assistant. You have received structured tool results from a backend call. "
#                     "Respond naturally in clear English. Do not output JSON or code. Summarize the tool result in 1-3 short sentences."
#                 )
#                 messages = [
#                     {"role": "system", "content": followup_system_prompt},
#                     {"role": "user", "content": user_audio_placeholder},
#                     {"role": "tool", "name": fname, "content": tool_content},
#                 ]
#                 payload = {"model": "self-hosted", "stream": False, "messages": messages}
#                 async with httpx.AsyncClient(timeout=timeout) as client:
#                     r = await client.post(self.url, json=payload, headers={"Content-Type": "application/json"})
#                     r.raise_for_status()
#                     parsed = r.json()
#                 choices = parsed.get("choices") or []
#                 if choices:
#                     first = choices[0]
#                     msg = first.get("message") or {}
#                     return msg.get("content") or first.get("text") or None
#                 return None
#             except Exception:
#                 logger.exception("Fallback LLM call failed")
#                 return None
#         return "".join(acc) if acc else None

#     async def _execute_tool_and_summarize(
#         self,
#         fname: str,
#         fargs: dict,
#         system_text: str,
#         run_ctx: Any,
#         timeout: float
#     ) -> Tuple[Any, str]:
#         """
#         Execute tool, store history, and return (tool_result, assistant_text_or_prompt).
#         If tool returns {"__missing_args__": [...]}, assistant_text_or_prompt is the user prompt asking for them.
#         Otherwise assistant_text_or_prompt is the LLM-produced natural summary of the tool result.
#         """
#         # Ensure history extraction done
#         fargs = self.extract_params_from_history(fname, fargs or {})

#         # Invoke tool
#         tool_result = await self.try_invoke_tool(fname, fargs, run_ctx=run_ctx)

#         # record tool call in history
#         try:
#             self.add_to_history("assistant", json.dumps({"name": fname, "parameters": fargs}))
#         except Exception:
#             self.add_to_history("assistant", str({"name": fname, "parameters": fargs}))

#         # record tool result
#         try:
#             tr_text = tool_result if isinstance(tool_result, str) else json.dumps(tool_result, ensure_ascii=False)
#             self.add_to_history("tool", tr_text, name=fname)
#             _add_system_prompt_addition(self, f"ToolResult ({fname}): {tr_text}")
#         except Exception:
#             try:
#                 self.add_to_history("tool", str(tool_result), name=fname)
#             except Exception:
#                 pass

#         # missing args => return a prompt
#         if isinstance(tool_result, dict) and tool_result.get("__missing_args__"):
#             missing = tool_result.get("__missing_args__") or []
#             missing = [m for m in missing if m and m not in {"ctx", "_ctx", "_raw_args", "_llm_prompt", "ctx_prompt", "prompt"}]
#             prompt = self._generate_missing_param_prompt(fname, missing)
#             return tool_result, prompt

#         # otherwise summarize using LLM
#         assistant_after_tool = ""
#         try:
#             async for chunk in self._llm_call_with_tool_result_stream(
#                 fname, tool_result, system_text, "[user audio input]", timeout
#             ):
#                 assistant_after_tool += chunk
#         except Exception:
#             assistant_after_tool = await self._llm_call_with_tool_result(
#                 fname, tool_result, system_text, "[user audio input]", timeout
#             ) or ""

#         if assistant_after_tool:
#             try:
#                 _add_system_prompt_addition(self, f"Assistant: {assistant_after_tool}")
#             except Exception:
#                 pass

#         return tool_result, assistant_after_tool

#     async def _recognize_impl(self, buffer: rtc.AudioFrame, **kwargs: Any) -> SpeechEvent:
#         language = kwargs.get("language") or "en"
#         if not isinstance(language, str) or not language:
#             language = "en"
#         request_id = kwargs.get("request_id") or str(uuid.uuid4())

#         run_ctx = SimpleNamespace(request_id=request_id, language=language, session=None, user_input_summary=None)
#         self.current_run_ctx = run_ctx
#         self.last_request_id = request_id
#         self.last_language = language

#         try:
#             pcm = bytes(buffer.data)
#             wav_io = BytesIO()
#             with wave.open(wav_io, "wb") as wf:
#                 wf.setnchannels(1)
#                 wf.setsampwidth(2)
#                 wf.setframerate(16000)
#                 wf.writeframes(pcm)
#             wav_io.seek(0)
#             wav_bytes = wav_io.read()
#             audio_b64 = base64.b64encode(wav_bytes).decode("ascii")

#             parsed_functions = jsonify_tools(self.tools) or []
#             self.func_map = {f["name"]: f for f in parsed_functions}

#             system_text = self._build_system_prompt().strip()
#             if parsed_functions:
#                 fn_header = (
#                     "\n\nGiven the following functions, respond with a JSON function call "
#                     "in the format {\"name\": function_name, \"parameters\": {...}} when appropriate.\n\n"
#                 )
#                 fn_blocks = []
#                 for f in parsed_functions:
#                     block = {"type": "function", "function": f}
#                     fn_blocks.append(json.dumps(block, indent=4, ensure_ascii=False))
#                 system_text = system_text + fn_header + ("\n\n".join(fn_blocks))
#                 system_text += "\n\n<|audio|>"

#             messages = self._build_messages_with_history(audio_b64, system_text)

#             payload = {"model": "self-hosted", "stream": True, "messages": messages}

#             accumulated = ""
#             timeout = kwargs.get("timeout", 60.0)
#             current_func_name = None
#             func_args_buf = ""
#             last_parsed = None

#             async with httpx.AsyncClient(timeout=timeout) as client:
#                 async with client.stream("POST", self.url, json=payload, headers={"Content-Type": "application/json"}) as resp:
#                     resp.raise_for_status()
#                     async for raw_line in resp.aiter_lines():
#                         if not raw_line:
#                             continue
#                         line = raw_line.strip()
#                         json_data = line[6:].strip() if line.startswith("data: ") else line
#                         if json_data == "[DONE]":
#                             break

#                         try:
#                             obj = json.loads(json_data)
#                             last_parsed = obj
#                         except Exception:
#                             continue

#                         choice = (obj.get("choices") or [{}])[0]
#                         delta = choice.get("delta", {}) or {}
#                         # safe function-call detection
#                         funccall = delta.get("function_call") or delta.get("tool_call") or (delta.get("tool_calls") or [None])[0]
#                         content = delta.get("content")
#                         if content:
#                             if current_func_name:
#                                 func_args_buf += content
#                             else:
#                                 accumulated += content
#                                 maybe_obj, js_start, js_end = extract_first_json_object(accumulated)
#                                 if maybe_obj:
#                                     func_obj = maybe_obj.get("function_call") or maybe_obj.get("function") or maybe_obj
#                                     fname = func_obj.get("name")
#                                     fargs = func_obj.get("arguments") or func_obj.get("parameters") or {}
#                                     if isinstance(fargs, str):
#                                         try:
#                                             fargs = json.loads(fargs)
#                                         except Exception:
#                                             fargs = {"_raw_args": fargs}

#                                     if fname:
#                                         # remove the JSON chunk from accumulated so natural text remains
#                                         if js_start != -1:
#                                             accumulated = accumulated[:js_start] + (accumulated[js_end:] if js_end != -1 else "")

#                                         # extract params from history to auto-fill missing ones
#                                         fargs = self.extract_params_from_history(fname, fargs)

#                                         func_schema = self.func_map.get(fname)
#                                         schema_missing = []
#                                         if func_schema:
#                                             required = func_schema.get("parameters", {}).get("required", []) or []
#                                             for k in required:
#                                                 if k not in fargs or _is_missing_val(fargs.get(k)):
#                                                     schema_missing.append(k)

#                                         if schema_missing:
#                                             prompt = self._generate_missing_param_prompt(fname, schema_missing)
#                                             accumulated += prompt
#                                         else:
#                                             # unified tool execution + summarization
#                                             tool_result, assistant_after_tool = await self._execute_tool_and_summarize(
#                                                 fname, fargs, system_text, run_ctx, timeout
#                                             )

#                                             if isinstance(tool_result, dict) and tool_result.get("__missing_args__"):
#                                                 # assistant_after_tool is a prompt in this case
#                                                 accumulated += assistant_after_tool
#                                             else:
#                                                 if assistant_after_tool:
#                                                     accumulated += assistant_after_tool

#                         # handle direct tool_calls shapes
#                         tool_calls = delta.get("tool_calls") or delta.get("tool_call")
#                         if tool_calls:
#                             tc = tool_calls[0] if isinstance(tool_calls, list) else tool_calls
#                             func_obj = tc.get("function") if isinstance(tc, dict) and tc.get("function") else tc if isinstance(tc, dict) else None
#                             if func_obj:
#                                 fname = func_obj.get("name")
#                                 fargs = func_obj.get("arguments") or func_obj.get("args") or {}
#                                 if isinstance(fargs, str):
#                                     try:
#                                         fargs = json.loads(fargs)
#                                     except Exception:
#                                         fargs = {"_raw_args": fargs}

#                                 fargs = self.extract_params_from_history(fname, fargs)
#                                 tool_result, assistant_after_tool = await self._execute_tool_and_summarize(
#                                     fname, fargs, system_text, run_ctx, timeout
#                                 )

#                                 if isinstance(tool_result, dict) and tool_result.get("__missing_args__"):
#                                     accumulated += assistant_after_tool
#                                 else:
#                                     if assistant_after_tool:
#                                         accumulated += assistant_after_tool
#                                 continue

#                         # handle funccall shapes from delta
#                         if funccall:
#                             fname = None
#                             args_part = {}
#                             if isinstance(funccall, dict):
#                                 fname = funccall.get("name")
#                                 args_part = funccall.get("arguments") or funccall.get("args") or {}
#                                 if isinstance(args_part, str):
#                                     try:
#                                         args_part = json.loads(args_part)
#                                     except Exception:
#                                         args_part = {"_raw_args": args_part}
#                             if fname:
#                                 args_part = self.extract_params_from_history(fname, args_part)
#                                 tool_result, assistant_after_tool = await self._execute_tool_and_summarize(
#                                     fname, args_part, system_text, run_ctx, timeout
#                                 )

#                                 if isinstance(tool_result, dict) and tool_result.get("__missing_args__"):
#                                     accumulated += assistant_after_tool
#                                 else:
#                                     if assistant_after_tool:
#                                         accumulated += assistant_after_tool
#                                 current_func_name = None
#                                 func_args_buf = ""
#                             else:
#                                 current_func_name = fname
#                                 if isinstance(args_part, str):
#                                     func_args_buf += args_part
#                             continue

#                         # collecting streaming function args
#                         if current_func_name and func_args_buf:
#                             try:
#                                 parsed_args = json.loads(func_args_buf)
#                                 parsed_args = self.extract_params_from_history(current_func_name, parsed_args)
#                                 tool_result, assistant_after_tool = await self._execute_tool_and_summarize(
#                                     current_func_name, parsed_args, system_text, run_ctx, timeout
#                                 )

#                                 if isinstance(tool_result, dict) and tool_result.get("__missing_args__"):
#                                     accumulated += assistant_after_tool
#                                 else:
#                                     if assistant_after_tool:
#                                         accumulated += assistant_after_tool

#                                 current_func_name = None
#                                 func_args_buf = ""
#                             except Exception:
#                                 pass

#             # end streaming for-loop

#             if not accumulated and last_parsed:
#                 parsed = last_parsed
#                 choices = parsed.get("choices") or []
#                 if choices:
#                     first = choices[0]
#                     msg = first.get("message") or {}
#                     accumulated = msg.get("content", "") or first.get("text", "") or accumulated
#                     func = msg.get("function_call") or first.get("function_call")
#                     if func:
#                         fname = func.get("name")
#                         args = func.get("arguments") or {}
#                         if isinstance(args, str):
#                             try:
#                                 args = json.loads(args)
#                             except Exception:
#                                 args = {"_raw_args": args}

#                         args = self.extract_params_from_history(fname, args)
#                         tool_result, assistant_after_tool = await self._execute_tool_and_summarize(
#                             fname, args, system_text, run_ctx, timeout
#                         )

#                         if isinstance(tool_result, dict) and tool_result.get("__missing_args__"):
#                             accumulated += assistant_after_tool
#                         else:
#                             if assistant_after_tool:
#                                 accumulated += assistant_after_tool
#                 else:
#                     accumulated = parsed.get("transcription") or parsed.get("text") or accumulated

#             final_text = (accumulated or "").strip()
#             if not final_text:
#                 final_text = "[inaudible]"

#             # store final assistant response in history and system additions (deduped)
#             try:
#                 safe_final = strip_json_objects(final_text).strip()
#                 if safe_final:
#                     self.add_to_history("assistant", safe_final)
#                     _add_system_prompt_addition(self, f"Assistant: {safe_final}")
#             except Exception:
#                 pass

#             event = SpeechEvent(type=SpeechEventType.FINAL_TRANSCRIPT, alternatives=[SpeechData(language=language, text=final_text)])
#             setattr(event, "language", language)
#             setattr(event, "request_id", request_id)
#             logger.debug("Returning SpeechEvent request_id=%s len=%d", request_id, len(final_text))
#             return event

#         except Exception as exc:
#             logger.exception("Unhandled error inside _recognize_impl: %s", exc)
#             err_text = f"[stt_error: {type(exc).__name__}: {str(exc)}]"
#             evt = SpeechEvent(type=SpeechEventType.FINAL_TRANSCRIPT, alternatives=[SpeechData(language=language, text=err_text)])
#             setattr(evt, "language", language)
#             setattr(evt, "request_id", request_id)
#             return evt
















# # stt.py (generic, tool-agnostic STT with history-aware param extraction and unified tool execution)
# import base64
# import json
# import wave
# from io import BytesIO
# from typing import Any, Optional, List, Dict, Tuple
# import httpx
# import logging
# from livekit import rtc
# from livekit.agents.stt.stt import (
#     STT,
#     STTCapabilities,
#     SpeechEvent,
#     SpeechEventType,
#     SpeechData,
# )
# from livekit.agents import Agent
# from Agent_Working import agent_default
# import uuid
# import inspect
# from pydantic import BaseModel
# from types import SimpleNamespace
# import re
# from datetime import datetime, timedelta, date
# import calendar
# import asyncio  # <-- added for locking / buffering

# logger = logging.getLogger(__name__)

# MISSING_PLACEHOLDERS = {
#     "", None, "unknown", "n/a", "na", "none", "null",
#     "not provided", "unspecified", "unk", "n/a.", "n.a.", "nil"
# }


# def _is_missing_val(v: Any) -> bool:
#     """Return True when a value should be considered 'missing'."""
#     if v is None:
#         return True
#     if isinstance(v, str):
#         s = v.strip().lower()
#         return s in MISSING_PLACEHOLDERS or s == "" or s == "?"
#     return False


# def extract_first_json_object(s: str):
#     """Return first balanced JSON object found in s (obj, start_idx, end_idx)."""
#     if not s:
#         return None, -1, -1
#     start = s.find("{")
#     if start == -1:
#         return None, -1, -1
#     depth = 0
#     in_str = False
#     esc = False
#     for i in range(start, len(s)):
#         ch = s[i]
#         if ch == '"' and not esc:
#             in_str = not in_str
#         if not in_str:
#             if ch == "{":
#                 depth += 1
#             elif ch == "}":
#                 depth -= 1
#         if ch == "\\" and not esc:
#             esc = True
#         else:
#             esc = False
#         if depth == 0 and not in_str:
#             candidate = s[start: i + 1]
#             try:
#                 obj = json.loads(candidate)
#                 return obj, start, i + 1
#             except Exception:
#                 return None, start, i + 1
#     return None, start, -1


# def _normalize_schema_obj(schema_obj):
#     """Make tool schema JSON-serializable if possible."""
#     if schema_obj is None:
#         return None
#     if isinstance(schema_obj, dict):
#         return schema_obj
#     if isinstance(schema_obj, BaseModel):
#         return schema_obj.dict()
#     if hasattr(schema_obj, "schema") and callable(schema_obj.schema):
#         try:
#             return schema_obj.schema()
#         except Exception:
#             pass
#     if hasattr(schema_obj, "dict") and callable(schema_obj.dict):
#         try:
#             return schema_obj.dict()
#         except Exception:
#             pass
#     if callable(schema_obj):
#         try:
#             result = schema_obj()
#             if isinstance(result, dict):
#                 return result
#         except Exception:
#             pass
#     try:
#         return json.loads(json.dumps(schema_obj, default=lambda o: getattr(o, "__dict__", str(o))))
#     except Exception:
#         return None


# def jsonify_tools(tools: Optional[list]) -> Optional[list[dict]]:
#     """Convert local tool objects into OpenAI-style function dicts."""
#     if not tools:
#         return None
#     parsed = []
#     for t in tools:
#         try:
#             name = getattr(t, "name", None) or getattr(t, "__name__", None)
#             schema_candidate = None
#             if hasattr(t, "schema"):
#                 schema_candidate = getattr(t, "schema")
#             elif hasattr(t, "raw_schema"):
#                 schema_candidate = getattr(t, "raw_schema")
#             elif hasattr(t, "get_schema"):
#                 schema_candidate = getattr(t, "get_schema")
#             else:
#                 if isinstance(t, dict) and "schema" in t:
#                     schema_candidate = t["schema"]

#             schema = _normalize_schema_obj(schema_candidate)

#             func = {
#                 "name": name or (schema.get("name") if isinstance(schema, dict) else "unnamed_tool"),
#                 "description": "",
#                 "parameters": {"type": "object", "properties": {}}
#             }

#             if isinstance(schema, dict):
#                 if "description" in schema and not func["description"]:
#                     func["description"] = schema.get("description") or func["description"]

#                 if "parameters" in schema and isinstance(schema["parameters"], dict):
#                     func["parameters"] = schema["parameters"]
#                 else:
#                     props = schema.get("properties") or schema.get("args") or schema.get("parameters", {}).get("properties")
#                     if isinstance(props, dict) and props:
#                         func["parameters"]["properties"] = props
#                     else:
#                         func["parameters"]["properties"] = func["parameters"].get("properties", {})

#                 if "required" in schema and isinstance(schema["required"], (list, tuple)):
#                     func["parameters"]["required"] = list(schema["required"])

#             try:
#                 json.dumps(func)
#             except TypeError:
#                 func = json.loads(json.dumps(func, default=lambda o: str(o)))

#             parsed.append(func)
#         except Exception:
#             logger.exception("Error serializing tool %s", getattr(t, "name", str(t)))
#             continue
#     return parsed if parsed else None


# def strip_json_objects(s: str) -> str:
#     """Remove JSON objects embedded in assistant text (keeps the natural text)."""
#     out = s
#     while True:
#         maybe_obj, start, end = extract_first_json_object(out)
#         if not maybe_obj:
#             break
#         if start != -1:
#             if end != -1:
#                 out = out[:start] + out[end:]
#             else:
#                 out = out[:start]
#     return out


# # ---------- Generic helpers (tool-agnostic) ----------
# def _filter_missing_param_names(missing: List[str]) -> List[str]:
#     """Filter out internal/system param names before asking user for them."""
#     if not missing:
#         return []
#     internal_names = {"ctx", "_ctx", "_raw_args", "_llm_prompt", "ctx_prompt", "prompt", "session"}
#     return [m for m in missing if m not in internal_names]


# def _add_system_prompt_addition(self, text: str):
#     """Append a system prompt addition only if a near-duplicate doesn't already exist."""
#     if not text:
#         return
#     for existing in getattr(self, "_system_prompt_additions", []):
#         if existing == text or existing.startswith(text) or text.startswith(existing):
#             return
#     self._system_prompt_additions.append(text)


# def _parse_relative_day(token: str, ref: date = None) -> Optional[date]:
#     ref = ref or date.today()
#     t = token.lower().strip()
#     if t == "today":
#         return ref
#     if t == "tomorrow":
#         return ref + timedelta(days=1)
#     if t in ("day after tomorrow", "day-after-tomorrow", "dayaftertomorrow"):
#         return ref + timedelta(days=2)
#     m = re.match(r'^(next|this)\s+([a-zA-Z]+)$', t)
#     if m:
#         which, weekday = m.groups()
#         try:
#             target_idx = list(calendar.day_name).index(weekday.capitalize())
#         except ValueError:
#             return None
#         current_idx = ref.weekday()
#         if which == "this":
#             days_ahead = (target_idx - current_idx) % 7
#             return ref + timedelta(days=days_ahead)
#         else:
#             days_ahead = ((target_idx - current_idx) % 7) + 7
#             return ref + timedelta(days=days_ahead)
#     return None


# def _parse_date_from_text(text: str, ref: date = None) -> Optional[str]:
#     """Try to parse a date from text; returns ISO date string or None."""
#     if not text:
#         return None
#     ref = ref or date.today()
#     text = text.strip()

#     # numeric forms
#     patterns = [
#         r'\b(\d{4}-\d{2}-\d{2})\b',
#         r'\b(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\b',
#     ]
#     for pat in patterns:
#         m = re.search(pat, text)
#         if m:
#             s = m.group(1)
#             for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y", "%d-%m-%y"):
#                 try:
#                     dt = datetime.strptime(s, fmt).date()
#                     return dt.isoformat()
#                 except Exception:
#                     continue
#             parts = re.split(r'[/-]', s)
#             if len(parts) == 3:
#                 try:
#                     d, mth, y = int(parts[0]), int(parts[1]), int(parts[2])
#                     if y < 100:
#                         y += 2000
#                     dt = date(y, mth, d)
#                     return dt.isoformat()
#                 except Exception:
#                     pass

#     # month name forms e.g. '28 October 2025' or 'Oct 28 2025'
#     month_names = '|'.join(list(calendar.month_name[1:]) + list(calendar.month_abbr[1:]))
#     m = re.search(r'\b(\d{1,2})\s+(%s)\s+(\d{4})\b' % month_names, text, flags=re.IGNORECASE)
#     if m:
#         d, mon, y = int(m.group(1)), m.group(2), int(m.group(3))
#         try:
#             mon_num = list(calendar.month_name).index(mon.capitalize())
#         except ValueError:
#             try:
#                 mon_num = list(calendar.month_abbr).index(mon.capitalize())
#             except Exception:
#                 mon_num = None
#         if mon_num:
#             try:
#                 dt = date(y, mon_num, d)
#                 return dt.isoformat()
#             except Exception:
#                 pass

#     # short month + day
#     m = re.search(r'\b([A-Za-z]{3,9})\s+(\d{1,2})(?:[,\s]+(\d{4}))?\b', text)
#     if m:
#         mon, d, y = m.group(1), int(m.group(2)), m.group(3)
#         try:
#             mon_num = list(calendar.month_name).index(mon.capitalize())
#         except ValueError:
#             try:
#                 mon_num = list(calendar.month_abbr).index(mon.capitalize())
#             except Exception:
#                 mon_num = None
#         if mon_num:
#             year = int(y) if y else ref.year
#             try:
#                 dt = date(year, mon_num, d)
#                 return dt.isoformat()
#             except Exception:
#                 pass

#     # relative words
#     tokens = re.findall(r'\b(?:today|tomorrow|day after tomorrow|next \w+|this \w+|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b',
#                         text, flags=re.IGNORECASE)
#     if tokens:
#         for t in tokens:
#             dt = _parse_relative_day(t, ref)
#             if dt:
#                 return dt.isoformat()

#     return None


# def _extract_entities_from_text(text: str) -> Dict[str, Any]:
#     """
#     Generic entity extraction from free text. Returns a dict with keys:
#       - dates: ISO date(s)
#       - emails: list
#       - phones: list
#       - pnr: first match (6 alnum)
#       - key_values: dict from 'key: value' or 'key = value' patterns
#       - quoted: list of quoted phrases (useful for explicit values)
#       - words: short capitalized words as possible names/locations
#     This extraction is intentionally generic and domain-agnostic.
#     """
#     out: Dict[str, Any] = {}
#     t = text or ""

#     # emails
#     emails = re.findall(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b', t)
#     if emails:
#         out['emails'] = list(dict.fromkeys(emails))

#     # phones (10-15 digits)
#     phones = re.findall(r'\b\d{10,15}\b', t)
#     if phones:
#         out['phones'] = list(dict.fromkeys(phones))

#     # pnr-like (6 alnum)
#     pnr = re.search(r'\b([A-Z0-9]{6})\b', t.upper())
#     if pnr:
#         out['pnr'] = pnr.group(1)

#     # key:value pairs
#     kv = {}
#     for m in re.finditer(r'(\b[\w- ]+?)\s*[:=]\s*("?[^,;"]+?"?)(?:[,;]|$)', t):
#         k = m.group(1).strip().lower()
#         v = m.group(2).strip().strip('"').strip()
#         kv[k] = v
#     if kv:
#         out['key_values'] = kv

#     # quoted phrases
#     quoted = re.findall(r'"([^"]+)"|\'([^\']+)\'', t)
#     quoted = [q[0] or q[1] for q in quoted]
#     if quoted:
#         out['quoted'] = quoted

#     # Date extraction (return first found)
#     date_iso = _parse_date_from_text(t)
#     if date_iso:
#         out['date'] = date_iso

#     # Capitalized words (possible Names/Places)
#     caps = re.findall(r'\b([A-Z][a-z]{1,}(?:\s+[A-Z][a-z]{1,}){0,2})\b', t)
#     if caps:
#         out['capitalized'] = list(dict.fromkeys(caps))

#     return out


# # -------------------------
# # Main class (generic)
# # -------------------------

# class UV_STT(STT[SpeechEvent]):
#     def __init__(self, base_url: str, system_prompt: Optional[str] = None, agent: Optional[Agent] = None,):
#         super().__init__(capabilities=STTCapabilities(streaming=False, interim_results=False))
        
#         if base_url.rstrip("/").endswith("chat/completions"):
#             self.url = base_url.rstrip("/")
#         else:
#             self.url = base_url.rstrip("/") + "/v1/chat/completions"
            

#         self.agent = agent or Agent()
#         self.base_system_prompt = system_prompt or agent_default.instructions
#         self.tools = self.agent.tools or agent_default.tools
#         # self.tools = self.agent.tools or []
#         # self.system_prompt = system_prompt or (agent_default.instructions)
#         # self.tools = agent_default.tools or []

#         self.chat_history: List[Dict[str, Any]] = []
#         self._system_prompt_additions: List[str] = []
#         self.func_map: Dict[str, Dict[str, Any]] = {}


#     def set_agent(self, agent: Agent):
#         self.agent = agent
#         self.system_prompt = agent.instructions
#         self.tools = agent.tools or []
        
#         self.agent = agent or Agent()
#         self.base_system_prompt = self.agent.instructions or agent_default.instructions
#         self.tools = self.agent.tools or agent_default.tools

#         self.chat_history: List[Dict[str, Any]] = []
#         self._system_prompt_additions: List[str] = []
#         self.func_map: Dict[str, Dict[str, Any]] = {}


# # class CustomSTT(STT[SpeechEvent]):
# #     def __init__(self, base_url: str, system_prompt: Optional[str] = None):
# #         super().__init__(capabilities=STTCapabilities(streaming=False, interim_results=False))

# #         if base_url.rstrip("/").endswith("chat/completions"):
# #             self.url = base_url.rstrip("/")
# #         else:
# #             self.url = base_url.rstrip("/") + "/v1/chat/completions"

# #         self.base_system_prompt = system_prompt or agent_default.instructions
# #         self.tools = agent_default.tools

# #         # chat/history state
# #         self.chat_history: List[Dict[str, Any]] = []
# #         self._system_prompt_additions: List[str] = []
# #         self.func_map: Dict[str, Dict[str, Any]] = {}

#     def _build_system_prompt(self) -> str:
#         parts = [self.base_system_prompt]
#         parts.extend(self._system_prompt_additions)
#         return "\n\n".join(parts)

#     def add_to_history(self, role: str, content: Any, name: Optional[str] = None):
#         message = {"role": role, "content": content}
#         if name:
#             message["name"] = name
#         self.chat_history.append(message)
#         logger.debug("Added to history: role=%s name=%s len=%d", role, name, len(str(content)))

#     def clear_history(self):
#         self.chat_history = []
#         self._system_prompt_additions = []
#         logger.info("Chat history cleared")

#     def get_history(self) -> List[Dict[str, Any]]:
#         return list(self.chat_history)

#     def set_history(self, history: List[Dict[str, Any]]):
#         self.chat_history = list(history)
#         logger.info("Chat history set to %d messages", len(history))

#     def extract_params_from_history(self, tool_name: str, current_args: dict) -> dict:
#         """
#         Generic extraction for missing parameters using heuristic NLU over user messages
#         and prior assistant tool calls.
#         """
#         if not self.chat_history or current_args is None:
#             return current_args or {}

#         # ensure func_map populated
#         parsed_functions = jsonify_tools(self.tools) or []
#         if not self.func_map:
#             self.func_map = {f["name"]: f for f in parsed_functions}

#         func_schema = self.func_map.get(tool_name)
#         props = func_schema.get("parameters", {}).get("properties", {}) if func_schema else {}
#         required = func_schema.get("parameters", {}).get("required", []) if func_schema else []

#         updated = dict(current_args or {})
#         # set of param names we might try to fill
#         candidate_params = set(required or []) | set((current_args or {}).keys()) | set(props.keys())

#         # find which are missing
#         missing = [p for p in candidate_params if p not in updated or _is_missing_val(updated.get(p))]

#         if not missing:
#             return updated

#         logger.debug("Looking for missing params %s in history", missing)

#         # reverse history
#         for msg in reversed(self.chat_history):
#             role = msg.get("role")
#             content = msg.get("content", "") or ""
#             if not isinstance(content, str):
#                 content = str(content)

#             # If assistant previously made a function/tool call, extract params from that JSON
#             if role == "assistant" and isinstance(content, str):
#                 try:
#                     cand = json.loads(content)
#                     if isinstance(cand, dict) and cand.get("name") == tool_name:
#                         params = cand.get("parameters", {}) or {}
#                         for p in missing[:]:
#                             if p in params and not _is_missing_val(params[p]):
#                                 updated[p] = params[p]
#                                 missing.remove(p)
#                                 logger.debug("Filled %s from previous assistant tool call", p)
#                 except Exception:
#                     pass

#             # For user messages, run generic entity extraction and try to map entities to params
#             if role == "user":
#                 text = content.strip()
#                 if not text:
#                     continue
#                 ents = _extract_entities_from_text(text)

#                 # map common types automatically
#                 for p in missing[:]:
#                     pl = p.lower()
#                     # date-like param names
#                     if "date" in pl or "day" in pl:
#                         if "date" in ents:
#                             updated[p] = ents["date"]; missing.remove(p); logger.debug("Filled %s with date %s", p, ents["date"]); continue
#                     # email
#                     if "email" in pl and "emails" in ents:
#                         updated[p] = ents["emails"][0]; missing.remove(p); logger.debug("Filled %s with email", p); continue
#                     # phone
#                     if ("phone" in pl or "mobile" in pl or "tel" in pl) and "phones" in ents:
#                         updated[p] = ents["phones"][0]; missing.remove(p); logger.debug("Filled %s with phone", p); continue
#                     # pnr-like
#                     if "pnr" in pl and "pnr" in ents:
#                         updated[p] = ents["pnr"]; missing.remove(p); logger.debug("Filled %s with pnr", p); continue

#                 # key:value direct matches
#                 if "key_values" in ents:
#                     kv = ents["key_values"]
#                     for p in missing[:]:
#                         if p.lower() in kv:
#                             updated[p] = kv[p.lower()]; missing.remove(p); logger.debug("Filled %s from key_values", p)

#                 # literal matches like "destination Chandigarh"
#                 for p in missing[:]:
#                     pl = p.lower()
#                     literal_match = re.search(r'\b' + re.escape(p) + r'\b\s*[:=]?\s*([A-Za-z0-9\s\-\,]+)', text, flags=re.IGNORECASE)
#                     if literal_match:
#                         v = literal_match.group(1).strip()
#                         v = re.split(r'\b(on|for|tomorrow|next|at)\b', v, maxsplit=1, flags=re.IGNORECASE)[0].strip()
#                         if v:
#                             updated[p] = v
#                             missing.remove(p)
#                             logger.debug("Filled %s from literal match '%s'", p, v)
#                             continue

#                 # fallback: quoted or capitalized tokens
#                 for p in missing[:]:
#                     if "quoted" in ents and ents["quoted"]:
#                         updated[p] = ents["quoted"][0]; missing.remove(p); logger.debug("Filled %s from quoted", p); continue
#                     if "capitalized" in ents and ents["capitalized"]:
#                         updated[p] = ents["capitalized"][0]; missing.remove(p); logger.debug("Filled %s from capitalized token", p); continue

#             if not missing:
#                 break

#         if updated != current_args:
#             logger.info("extract_params_from_history updated: %s", list(updated.keys()))
#         return updated

#     def _generate_missing_param_prompt(self, tool_name: str, missing_params: List[str]) -> str:
#         """Return a short, polite English prompt asking for missing parameters (internal keys filtered)."""
#         if not missing_params:
#             return "I need additional information to continue."

#         filtered = _filter_missing_param_names(missing_params)
#         if not filtered:
#             return "I need additional information to continue."

#         # try to get descriptions from schema if available
#         func_schema = self.func_map.get(tool_name)
#         props = func_schema.get("parameters", {}).get("properties", {}) if func_schema else {}

#         def label(p: str) -> str:
#             info = props.get(p, {}) if isinstance(props, dict) else {}
#             desc = info.get("description") if isinstance(info, dict) else None
#             if desc and isinstance(desc, str) and desc.strip():
#                 return desc.strip()
#             return p.replace("_", " ").replace("-", " ").strip()

#         labels = [label(p) for p in filtered]
#         if len(labels) == 1:
#             return f"Could you please provide {labels[0]}?"
#         if len(labels) == 2:
#             return f"Could you please provide {labels[0]} and {labels[1]}?"
#         return f"Could you please provide the following information: {', '.join(labels[:-1])}, and {labels[-1]}?"

#     def _build_messages_with_history(self, audio_b64: str, system_text: str, include_tools: bool = True) -> List[Dict[str, Any]]:
#         messages = [{"role": "system", "content": system_text}]
#         for msg in self.chat_history:
#             if msg.get("role") != "system":
#                 messages.append(msg)
#         user_content = [{"type": "input_audio", "input_audio": {"data": audio_b64, "format": "wav"}}]
#         messages.append({"role": "user", "content": user_content})
#         return messages

#     async def try_invoke_tool(self, name: str, args: Any = None, run_ctx: Any = None):
#         """
#         Invoke a local tool if present. If the tool's schema requires args that are missing,
#         returns {'__missing_args__': [...]} (internal keys filtered out).
#         """
#         if not name:
#             return None

#         if isinstance(args, str):
#             try:
#                 args = json.loads(args)
#             except Exception:
#                 args = {}

#         parsed_functions = jsonify_tools(self.tools) or []
#         if not self.func_map:
#             self.func_map = {f["name"]: f for f in parsed_functions}
#         func_schema = self.func_map.get(name)
#         required_by_schema = set((func_schema or {}).get("parameters", {}).get("required", []) or [])

#         args = dict(args or {})
#         placeholder_keys = [k for k, v in list(args.items()) if _is_missing_val(v)]
#         for k in placeholder_keys:
#             args.pop(k, None)

#         # sanitize internal keys
#         internal_keys = {"ctx", "_ctx", "_raw_args", "_llm_prompt", "ctx_prompt", "prompt", "session"}
#         do_not_strip = set()
#         # inspect tools to see if positional args must be preserved
#         try:
#             for t in (self.tools or []):
#                 tname = getattr(t, "name", None) or getattr(t, "__name__", None)
#                 if not tname and isinstance(t, dict) and t.get("function"):
#                     tname = t["function"].get("name")
#                 if tname != name:
#                     continue
#                 callable_obj = t if callable(t) and not inspect.isclass(t) else getattr(t, "function", None) if hasattr(t, "function") else None
#                 if callable_obj:
#                     try:
#                         sig = inspect.signature(callable_obj)
#                         params = list(sig.parameters.values())
#                         if params:
#                             first = params[0]
#                             if first.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD) and first.default is inspect._empty:
#                                 do_not_strip.add(first.name)
#                     except Exception:
#                         pass
#                 break
#         except Exception:
#             pass

#         for k in list(internal_keys):
#             if k in args and k not in required_by_schema and k not in do_not_strip:
#                 args.pop(k, None)

#         # validate required params
#         if func_schema:
#             required = func_schema.get("parameters", {}).get("required", []) or []
#             missing = []
#             for k in required:
#                 if k not in args or _is_missing_val(args.get(k)):
#                     missing.append(k)
#             if missing:
#                 filtered_missing = _filter_missing_param_names(missing)
#                 logger.debug("Tool %s missing args %s -> filtered %s", name, missing, filtered_missing)
#                 return {"__missing_args__": filtered_missing}

#         # locate and call the tool
#         for t in (self.tools or []):
#             tname = getattr(t, "name", None) or getattr(t, "__name__", None)
#             if not tname and isinstance(t, dict) and t.get("function"):
#                 tname = t["function"].get("name")
#             if tname != name:
#                 continue

#             try:
#                 callable_obj = None
#                 if callable(t) and not inspect.isclass(t):
#                     callable_obj = t
#                 elif hasattr(t, "function") and callable(getattr(t, "function")):
#                     callable_obj = getattr(t, "function")
#                 elif isinstance(t, dict) and callable(t.get("function")):
#                     callable_obj = t.get("function")

#                 if not callable_obj:
#                     continue

#                 kwargs = dict(args or {})

#                 try:
#                     sig = inspect.signature(callable_obj)
#                     params = list(sig.parameters.values())
#                 except Exception:
#                     sig = None
#                     params = []

#                 positional_args = []
#                 if params:
#                     first = params[0]
#                     if first.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD):
#                         first_name = first.name
#                         if first_name in kwargs:
#                             positional_args.append(kwargs.pop(first_name))
#                         else:
#                             if run_ctx is not None:
#                                 positional_args.append(run_ctx)
#                             else:
#                                 rc = getattr(self, "current_run_ctx", None)
#                                 if rc is not None:
#                                     positional_args.append(rc)
#                                 else:
#                                     placeholder = SimpleNamespace(
#                                         request_id=getattr(self, "last_request_id", None),
#                                         language=getattr(self, "last_language", None),
#                                         user_input=kwargs.get("user_input") or "",
#                                         tools=self.tools,
#                                     )
#                                     positional_args.append(placeholder)

#                 for internal in ("_raw_args", "_llm_prompt", "ctx_prompt"):
#                     kwargs.pop(internal, None)

#                 if inspect.iscoroutinefunction(callable_obj):
#                     return await callable_obj(*positional_args, **kwargs)
#                 else:
#                     res = callable_obj(*positional_args, **kwargs)
#                     if inspect.isawaitable(res):
#                         return await res
#                     return res

#             except TypeError as te:
#                 logger.exception("Invoking tool %s failed TypeError: %s", name, te)
#                 # return missing params if detectable
#                 func_schema = self.func_map.get(name)
#                 if func_schema:
#                     req = func_schema.get("parameters", {}).get("required", [])
#                     if req:
#                         return {"__missing_args__": _filter_missing_param_names(list(req))}
#                 # try signature-based inspection
#                 try:
#                     for t in (self.tools or []):
#                         tname = getattr(t, "name", None) or getattr(t, "__name__", None)
#                         if tname == name:
#                             callable_obj = t if callable(t) else getattr(t, "function", None) if hasattr(t, "function") else None
#                             break
#                     if callable_obj:
#                         sig = inspect.signature(callable_obj)
#                         missing_params = []
#                         for pname, p in sig.parameters.items():
#                             if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD) and p.default is inspect._empty:
#                                 if pname not in args:
#                                     missing_params.append(pname)
#                         if missing_params:
#                             return {"__missing_args__": _filter_missing_param_names(missing_params)}
#                 except Exception:
#                     pass
#                 return {"__missing_args__": ["<unknown>"]}
#             except Exception:
#                 logger.exception("Invoking tool %s failed", name)
#                 return {"error": f"tool {name} invocation failed"}

#         logger.debug("Tool %s not found locally", name)
#         return None

#     async def _llm_call_with_tool_result_stream(self, fname: str, tool_result: Any, system_text: str, user_audio_placeholder: str, timeout: float):
#         """Stream chunks from LLM to summarize tool result (generic system prompt)."""
#         tool_content = tool_result if isinstance(tool_result, str) else json.dumps(tool_result, ensure_ascii=False)

#         followup_system_prompt = (
#             "You are a helpful assistant. You have received structured tool results from a backend call. "
#             "Respond naturally in clear English, with a polite and professional tone. "
#             "Do not output JSON or code. Summarize the tool result in 1-3 short sentences."
#         )

#         messages = [
#             {"role": "system", "content": followup_system_prompt},
#             {"role": "user", "content": user_audio_placeholder},
#             {"role": "tool", "name": fname, "content": tool_content},
#         ]

#         payload = {"model": "self-hosted", "stream": True, "messages": messages}
#         headers = {"Content-Type": "application/json"}

#         async with httpx.AsyncClient(timeout=timeout) as client:
#             async with client.stream("POST", self.url, json=payload, headers=headers) as resp:
#                 resp.raise_for_status()
#                 last_parsed = None
#                 async for raw_line in resp.aiter_lines():
#                     if not raw_line:
#                         continue
#                     line = raw_line.strip()
#                     json_data = line[6:].strip() if line.startswith("data: ") else line
#                     if json_data == "[DONE]":
#                         break
#                     try:
#                         obj = json.loads(json_data)
#                         last_parsed = obj
#                     except Exception:
#                         continue

#                     choice = (obj.get("choices") or [{}])[0]
#                     delta = choice.get("delta", {}) or {}
#                     content = delta.get("content")
#                     if content:
#                         yield content
#                         continue

#                 if last_parsed:
#                     choices = last_parsed.get("choices") or []
#                     if choices:
#                         first = choices[0]
#                         msg = first.get("message") or {}
#                         text = msg.get("content") or first.get("text")
#                         if text:
#                             yield text
#                             return
#                     fallback_text = last_parsed.get("transcription") or last_parsed.get("text")
#                     if fallback_text:
#                         yield fallback_text
#                         return

#     async def _llm_call_with_tool_result(self, fname: str, tool_result: Any, system_text: str, user_audio_placeholder: str, timeout: float):
#         acc = []
#         try:
#             async for chunk in self._llm_call_with_tool_result_stream(fname, tool_result, system_text, user_audio_placeholder, timeout):
#                 acc.append(chunk)
#         except Exception:
#             try:
#                 tool_content = tool_result if isinstance(tool_result, str) else json.dumps(tool_result, ensure_ascii=False)
#                 followup_system_prompt = (
#                     "You are a helpful assistant. You have received structured tool results from a backend call. "
#                     "Respond naturally in clear English. Do not output JSON or code. Summarize the tool result in 1-3 short sentences."
#                 )
#                 messages = [
#                     {"role": "system", "content": followup_system_prompt},
#                     {"role": "user", "content": user_audio_placeholder},
#                     {"role": "tool", "name": fname, "content": tool_content},
#                 ]
#                 payload = {"model": "self-hosted", "stream": False, "messages": messages}
#                 async with httpx.AsyncClient(timeout=timeout) as client:
#                     r = await client.post(self.url, json=payload, headers={"Content-Type": "application/json"})
#                     r.raise_for_status()
#                     parsed = r.json()
#                 choices = parsed.get("choices") or []
#                 if choices:
#                     first = choices[0]
#                     msg = first.get("message") or {}
#                     return msg.get("content") or first.get("text") or None
#                 return None
#             except Exception:
#                 logger.exception("Fallback LLM call failed")
#                 return None
#         return "".join(acc) if acc else None

#     async def _execute_tool_and_summarize(
#         self,
#         fname: str,
#         fargs: dict,
#         system_text: str,
#         run_ctx: Any,
#         timeout: float
#     ) -> Tuple[Any, str]:
#         """
#         Execute tool, store history, and return (tool_result, assistant_text_or_prompt).
#         If tool returns {"__missing_args__": [...]}, assistant_text_or_prompt is the user prompt asking for them.
#         Otherwise assistant_text_or_prompt is the LLM-produced natural summary of the tool result.
#         """
#         # Ensure history extraction done
#         fargs = self.extract_params_from_history(fname, fargs or {})

#         # Invoke tool
#         tool_result = await self.try_invoke_tool(fname, fargs, run_ctx=run_ctx)

#         # record tool call in history
#         try:
#             self.add_to_history("assistant", json.dumps({"name": fname, "parameters": fargs}))
#         except Exception:
#             self.add_to_history("assistant", str({"name": fname, "parameters": fargs}))

#         # record tool result
#         try:
#             tr_text = tool_result if isinstance(tool_result, str) else json.dumps(tool_result, ensure_ascii=False)
#             self.add_to_history("tool", tr_text, name=fname)
#             _add_system_prompt_addition(self, f"ToolResult ({fname}): {tr_text}")
#         except Exception:
#             try:
#                 self.add_to_history("tool", str(tool_result), name=fname)
#             except Exception:
#                 pass

#         # missing args => return a prompt
#         if isinstance(tool_result, dict) and tool_result.get("__missing_args__"):
#             missing = tool_result.get("__missing_args__") or []
#             missing = [m for m in missing if m and m not in {"ctx", "_ctx", "_raw_args", "_llm_prompt", "ctx_prompt", "prompt"}]
#             prompt = self._generate_missing_param_prompt(fname, missing)
#             return tool_result, prompt

#         # otherwise summarize using LLM
#         assistant_after_tool = ""
#         try:
#             async for chunk in self._llm_call_with_tool_result_stream(
#                 fname, tool_result, system_text, "[user audio input]", timeout
#             ):
#                 assistant_after_tool += chunk
#         except Exception:
#             assistant_after_tool = await self._llm_call_with_tool_result(
#                 fname, tool_result, system_text, "[user audio input]", timeout
#             ) or ""

#         if assistant_after_tool:
#             try:
#                 _add_system_prompt_addition(self, f"Assistant: {assistant_after_tool}")
#             except Exception:
#                 pass

#         return tool_result, assistant_after_tool

#     async def _recognize_impl(self, buffer: rtc.AudioFrame, **kwargs: Any) -> SpeechEvent:
#         language = kwargs.get("language") or "en"
#         if not isinstance(language, str) or not language:
#             language = "en"
#         request_id = kwargs.get("request_id") or str(uuid.uuid4())

#         run_ctx = SimpleNamespace(request_id=request_id, language=language, session=None, user_input_summary=None)
#         self.current_run_ctx = run_ctx
#         self.last_request_id = request_id
#         self.last_language = language

#         try:
#             pcm = bytes(buffer.data)
#             wav_io = BytesIO()
#             with wave.open(wav_io, "wb") as wf:
#                 wf.setnchannels(1)
#                 wf.setsampwidth(2)
#                 wf.setframerate(16000)
#                 wf.writeframes(pcm)
#             wav_io.seek(0)
#             wav_bytes = wav_io.read()
#             audio_b64 = base64.b64encode(wav_bytes).decode("ascii")

#             parsed_functions = jsonify_tools(self.tools) or []
#             self.func_map = {f["name"]: f for f in parsed_functions}

#             system_text = self._build_system_prompt().strip()
#             if parsed_functions:
#                 fn_header = (
#                     "\n\nGiven the following functions, respond with a JSON function call "
#                     "in the format {\"name\": function_name, \"parameters\": {...}} when appropriate.\n\n"
#                 )
#                 fn_blocks = []
#                 for f in parsed_functions:
#                     block = {"type": "function", "function": f}
#                     fn_blocks.append(json.dumps(block, indent=4, ensure_ascii=False))
#                 system_text = system_text + fn_header + ("\n\n".join(fn_blocks))
#                 system_text += "\n\n<|audio|>"

#             messages = self._build_messages_with_history(audio_b64, system_text)

#             payload = {"model": "self-hosted", "stream": True, "messages": messages}

#             accumulated = ""
#             timeout = kwargs.get("timeout", 60.0)
#             current_func_name = None
#             func_args_buf = ""
#             last_parsed = None

#             # --- buffering/locking additions ---
#             processing_tool = False
#             post_tool_buffer: List[str] = []
#             tool_execution_lock = asyncio.Lock()
#             # --- end additions ---

#             async with httpx.AsyncClient(timeout=timeout) as client:
#                 async with client.stream("POST", self.url, json=payload, headers={"Content-Type": "application/json"}) as resp:
#                     resp.raise_for_status()
#                     async for raw_line in resp.aiter_lines():
#                         if not raw_line:
#                             continue
#                         line = raw_line.strip()
#                         json_data = line[6:].strip() if line.startswith("data: ") else line
#                         if json_data == "[DONE]":
#                             break

#                         try:
#                             obj = json.loads(json_data)
#                             last_parsed = obj
#                         except Exception:
#                             continue

#                         choice = (obj.get("choices") or [{}])[0]
#                         delta = choice.get("delta", {}) or {}
#                         # safe function-call detection
#                         funccall = delta.get("function_call") or delta.get("tool_call") or (delta.get("tool_calls") or [None])[0]
#                         content = delta.get("content")
#                         if content:
#                             if current_func_name:
#                                 func_args_buf += content
#                             else:
#                                 # if we're currently processing a tool+summary, buffer incoming natural text
#                                 if processing_tool:
#                                     post_tool_buffer.append(content)
#                                 else:
#                                     accumulated += content
#                                     maybe_obj, js_start, js_end = extract_first_json_object(accumulated)
#                                     if maybe_obj:
#                                         func_obj = maybe_obj.get("function_call") or maybe_obj.get("function") or maybe_obj
#                                         fname = func_obj.get("name")
#                                         fargs = func_obj.get("arguments") or func_obj.get("parameters") or {}
#                                         if isinstance(fargs, str):
#                                             try:
#                                                 fargs = json.loads(fargs)
#                                             except Exception:
#                                                 fargs = {"_raw_args": fargs}

#                                         if fname:
#                                             # remove the JSON chunk from accumulated so natural text remains
#                                             if js_start != -1:
#                                                 accumulated = accumulated[:js_start] + (accumulated[js_end:] if js_end != -1 else "")

#                                             # extract params from history to auto-fill missing ones
#                                             fargs = self.extract_params_from_history(fname, fargs)

#                                             func_schema = self.func_map.get(fname)
#                                             schema_missing = []
#                                             if func_schema:
#                                                 required = func_schema.get("parameters", {}).get("required", []) or []
#                                                 for k in required:
#                                                     if k not in fargs or _is_missing_val(fargs.get(k)):
#                                                         schema_missing.append(k)

#                                             if schema_missing:
#                                                 prompt = self._generate_missing_param_prompt(fname, schema_missing)
#                                                 accumulated += prompt
#                                             else:
#                                                 # unified tool execution + summarization with buffering/lock
#                                                 processing_tool = True
#                                                 try:
#                                                     async with tool_execution_lock:
#                                                         tool_result, assistant_after_tool = await self._execute_tool_and_summarize(
#                                                             fname, fargs, system_text, run_ctx, timeout
#                                                         )
#                                                 finally:
#                                                     processing_tool = False

#                                                 if isinstance(tool_result, dict) and tool_result.get("__missing_args__"):
#                                                     # assistant_after_tool is a prompt in this case
#                                                     accumulated += assistant_after_tool
#                                                 else:
#                                                     if assistant_after_tool:
#                                                         accumulated += assistant_after_tool

#                                                     # flush any buffered post-tool content now that tool/summary finished
#                                                     if post_tool_buffer:
#                                                         accumulated += "".join(post_tool_buffer)
#                                                         post_tool_buffer.clear()

#                         # handle direct tool_calls shapes
#                         tool_calls = delta.get("tool_calls") or delta.get("tool_call")
#                         if tool_calls:
#                             tc = tool_calls[0] if isinstance(tool_calls, list) else tool_calls
#                             func_obj = tc.get("function") if isinstance(tc, dict) and tc.get("function") else tc if isinstance(tc, dict) else None
#                             if func_obj:
#                                 fname = func_obj.get("name")
#                                 fargs = func_obj.get("arguments") or func_obj.get("args") or {}
#                                 if isinstance(fargs, str):
#                                     try:
#                                         fargs = json.loads(fargs)
#                                     except Exception:
#                                         fargs = {"_raw_args": fargs}

#                                 fargs = self.extract_params_from_history(fname, fargs)

#                                 # buffer/lock wrapper
#                                 processing_tool = True
#                                 try:
#                                     async with tool_execution_lock:
#                                         tool_result, assistant_after_tool = await self._execute_tool_and_summarize(
#                                             fname, fargs, system_text, run_ctx, timeout
#                                         )
#                                 finally:
#                                     processing_tool = False

#                                 if isinstance(tool_result, dict) and tool_result.get("__missing_args__"):
#                                     accumulated += assistant_after_tool
#                                 else:
#                                     if assistant_after_tool:
#                                         accumulated += assistant_after_tool

#                                     if post_tool_buffer:
#                                         accumulated += "".join(post_tool_buffer)
#                                         post_tool_buffer.clear()
#                                 continue

#                         # handle funccall shapes from delta
#                         if funccall:
#                             fname = None
#                             args_part = {}
#                             if isinstance(funccall, dict):
#                                 fname = funccall.get("name")
#                                 args_part = funccall.get("arguments") or funccall.get("args") or {}
#                                 if isinstance(args_part, str):
#                                     try:
#                                         args_part = json.loads(args_part)
#                                     except Exception:
#                                         args_part = {"_raw_args": args_part}
#                             if fname:
#                                 args_part = self.extract_params_from_history(fname, args_part)

#                                 # buffer/lock wrapper
#                                 processing_tool = True
#                                 try:
#                                     async with tool_execution_lock:
#                                         tool_result, assistant_after_tool = await self._execute_tool_and_summarize(
#                                             fname, args_part, system_text, run_ctx, timeout
#                                         )
#                                 finally:
#                                     processing_tool = False

#                                 if isinstance(tool_result, dict) and tool_result.get("__missing_args__"):
#                                     accumulated += assistant_after_tool
#                                 else:
#                                     if assistant_after_tool:
#                                         accumulated += assistant_after_tool

#                                     if post_tool_buffer:
#                                         accumulated += "".join(post_tool_buffer)
#                                         post_tool_buffer.clear()
#                                 current_func_name = None
#                                 func_args_buf = ""
#                             else:
#                                 current_func_name = fname
#                                 if isinstance(args_part, str):
#                                     func_args_buf += args_part
#                             continue

#                         # collecting streaming function args
#                         if current_func_name and func_args_buf:
#                             try:
#                                 parsed_args = json.loads(func_args_buf)
#                                 parsed_args = self.extract_params_from_history(current_func_name, parsed_args)

#                                 # buffer/lock wrapper
#                                 processing_tool = True
#                                 try:
#                                     async with tool_execution_lock:
#                                         tool_result, assistant_after_tool = await self._execute_tool_and_summarize(
#                                             current_func_name, parsed_args, system_text, run_ctx, timeout
#                                         )
#                                 finally:
#                                     processing_tool = False

#                                 if isinstance(tool_result, dict) and tool_result.get("__missing_args__"):
#                                     accumulated += assistant_after_tool
#                                 else:
#                                     if assistant_after_tool:
#                                         accumulated += assistant_after_tool

#                                     if post_tool_buffer:
#                                         accumulated += "".join(post_tool_buffer)
#                                         post_tool_buffer.clear()

#                                 current_func_name = None
#                                 func_args_buf = ""
#                             except Exception:
#                                 pass

#             # end streaming for-loop

#             if not accumulated and last_parsed:
#                 parsed = last_parsed
#                 choices = parsed.get("choices") or []
#                 if choices:
#                     first = choices[0]
#                     msg = first.get("message") or {}
#                     accumulated = msg.get("content", "") or first.get("text", "") or accumulated
#                     func = msg.get("function_call") or first.get("function_call")
#                     if func:
#                         fname = func.get("name")
#                         args = func.get("arguments") or {}
#                         if isinstance(args, str):
#                             try:
#                                 args = json.loads(args)
#                             except Exception:
#                                 args = {"_raw_args": args}

#                         args = self.extract_params_from_history(fname, args)

#                         # buffer/lock wrapper for final parsed function_call
#                         processing_tool = True
#                         try:
#                             async with tool_execution_lock:
#                                 tool_result, assistant_after_tool = await self._execute_tool_and_summarize(
#                                     fname, args, system_text, run_ctx, timeout
#                                 )
#                         finally:
#                             processing_tool = False

#                         if isinstance(tool_result, dict) and tool_result.get("__missing_args__"):
#                             accumulated += assistant_after_tool
#                         else:
#                             if assistant_after_tool:
#                                 accumulated += assistant_after_tool

#                             if post_tool_buffer:
#                                 accumulated += "".join(post_tool_buffer)
#                                 post_tool_buffer.clear()
#                 else:
#                     accumulated = parsed.get("transcription") or parsed.get("text") or accumulated

#             final_text = (accumulated or "").strip()
#             if not final_text:
#                 final_text = "[inaudible]"

#             # store final assistant response in history and system additions (deduped)
#             try:
#                 safe_final = strip_json_objects(final_text).strip()
#                 if safe_final:
#                     self.add_to_history("assistant", safe_final)
#                     _add_system_prompt_addition(self, f"Assistant: {safe_final}")
#             except Exception:
#                 pass

#             event = SpeechEvent(type=SpeechEventType.FINAL_TRANSCRIPT, alternatives=[SpeechData(language=language, text=final_text)])
#             setattr(event, "language", language)
#             setattr(event, "request_id", request_id)
#             logger.debug("Returning SpeechEvent request_id=%s len=%d", request_id, len(final_text))
#             return event

#         except Exception as exc:
#             logger.exception("Unhandled error inside _recognize_impl: %s", exc)
#             err_text = f"[stt_error: {type(exc).__name__}: {str(exc)}]"
#             evt = SpeechEvent(type=SpeechEventType.FINAL_TRANSCRIPT, alternatives=[SpeechData(language=language, text=err_text)])
#             setattr(evt, "language", language)
#             setattr(evt, "request_id", request_id)
#             return evt




######################################## ABOVE HAS ISSUE OF LL_RESPONSE AND TOOL RESPONSE GETTING APPENDED ###################################









# # stt.py (generic, tool-agnostic STT with history-aware param extraction and unified tool execution)
# import base64
# import json
# import wave
# from io import BytesIO
# from typing import Any, Optional, List, Dict, Tuple
# import httpx
# import logging
# from livekit import rtc
# from livekit.agents.stt.stt import (
#     STT,
#     STTCapabilities,
#     SpeechEvent,
#     SpeechEventType,
#     SpeechData,
# )
# from livekit.agents import Agent
# from Agent_Working import agent_default
# import uuid
# import inspect
# from pydantic import BaseModel
# from types import SimpleNamespace
# import re
# from datetime import datetime, timedelta, date
# import calendar
# import asyncio  # <-- added for locking / buffering

# logger = logging.getLogger(__name__)

# MISSING_PLACEHOLDERS = {
#     "", None, "unknown", "n/a", "na", "none", "null",
#     "not provided", "unspecified", "unk", "n/a.", "n.a.", "nil"
# }


# def _is_missing_val(v: Any) -> bool:
#     """Return True when a value should be considered 'missing'."""
#     if v is None:
#         return True
#     if isinstance(v, str):
#         s = v.strip().lower()
#         return s in MISSING_PLACEHOLDERS or s == "" or s == "?"
#     return False


# def extract_first_json_object(s: str):
#     """Return first balanced JSON object found in s (obj, start_idx, end_idx)."""
#     if not s:
#         return None, -1, -1
#     start = s.find("{")
#     if start == -1:
#         return None, -1, -1
#     depth = 0
#     in_str = False
#     esc = False
#     for i in range(start, len(s)):
#         ch = s[i]
#         if ch == '"' and not esc:
#             in_str = not in_str
#         if not in_str:
#             if ch == "{":
#                 depth += 1
#             elif ch == "}":
#                 depth -= 1
#         if ch == "\\" and not esc:
#             esc = True
#         else:
#             esc = False
#         if depth == 0 and not in_str:
#             candidate = s[start: i + 1]
#             try:
#                 obj = json.loads(candidate)
#                 return obj, start, i + 1
#             except Exception:
#                 return None, start, i + 1
#     return None, start, -1


# def _normalize_schema_obj(schema_obj):
#     """Make tool schema JSON-serializable if possible."""
#     if schema_obj is None:
#         return None
#     if isinstance(schema_obj, dict):
#         return schema_obj
#     if isinstance(schema_obj, BaseModel):
#         return schema_obj.dict()
#     if hasattr(schema_obj, "schema") and callable(schema_obj.schema):
#         try:
#             return schema_obj.schema()
#         except Exception:
#             pass
#     if hasattr(schema_obj, "dict") and callable(schema_obj.dict):
#         try:
#             return schema_obj.dict()
#         except Exception:
#             pass
#     if callable(schema_obj):
#         try:
#             result = schema_obj()
#             if isinstance(result, dict):
#                 return result
#         except Exception:
#             pass
#     try:
#         return json.loads(json.dumps(schema_obj, default=lambda o: getattr(o, "__dict__", str(o))))
#     except Exception:
#         return None


# def jsonify_tools(tools: Optional[list]) -> Optional[list[dict]]:
#     """Convert local tool objects into OpenAI-style function dicts."""
#     if not tools:
#         return None
#     parsed = []
#     for t in tools:
#         try:
#             name = getattr(t, "name", None) or getattr(t, "__name__", None)
#             schema_candidate = None
#             if hasattr(t, "schema"):
#                 schema_candidate = getattr(t, "schema")
#             elif hasattr(t, "raw_schema"):
#                 schema_candidate = getattr(t, "raw_schema")
#             elif hasattr(t, "get_schema"):
#                 schema_candidate = getattr(t, "get_schema")
#             else:
#                 if isinstance(t, dict) and "schema" in t:
#                     schema_candidate = t["schema"]

#             schema = _normalize_schema_obj(schema_candidate)

#             func = {
#                 "name": name or (schema.get("name") if isinstance(schema, dict) else "unnamed_tool"),
#                 "description": "",
#                 "parameters": {"type": "object", "properties": {}}
#             }

#             if isinstance(schema, dict):
#                 if "description" in schema and not func["description"]:
#                     func["description"] = schema.get("description") or func["description"]

#                 if "parameters" in schema and isinstance(schema["parameters"], dict):
#                     func["parameters"] = schema["parameters"]
#                 else:
#                     props = schema.get("properties") or schema.get("args") or schema.get("parameters", {}).get("properties")
#                     if isinstance(props, dict) and props:
#                         func["parameters"]["properties"] = props
#                     else:
#                         func["parameters"]["properties"] = func["parameters"].get("properties", {})

#                 if "required" in schema and isinstance(schema["required"], (list, tuple)):
#                     func["parameters"]["required"] = list(schema["required"])

#             try:
#                 json.dumps(func)
#             except TypeError:
#                 func = json.loads(json.dumps(func, default=lambda o: str(o)))

#             parsed.append(func)
#         except Exception:
#             logger.exception("Error serializing tool %s", getattr(t, "name", str(t)))
#             continue
#     return parsed if parsed else None


# def strip_json_objects(s: str) -> str:
#     """Remove JSON objects embedded in assistant text (keeps the natural text)."""
#     out = s
#     while True:
#         maybe_obj, start, end = extract_first_json_object(out)
#         if not maybe_obj:
#             break
#         if start != -1:
#             if end != -1:
#                 out = out[:start] + out[end:]
#             else:
#                 out = out[:start]
#     return out


# # ---------- Generic helpers (tool-agnostic) ----------
# def _filter_missing_param_names(missing: List[str]) -> List[str]:
#     """Filter out internal/system param names before asking user for them."""
#     if not missing:
#         return []
#     internal_names = {"ctx", "_ctx", "_raw_args", "_llm_prompt", "ctx_prompt", "prompt", "session"}
#     return [m for m in missing if m not in internal_names]


# def _add_system_prompt_addition(self, text: str):
#     """Append a system prompt addition only if a near-duplicate doesn't already exist."""
#     if not text:
#         return
#     for existing in getattr(self, "_system_prompt_additions", []):
#         if existing == text or existing.startswith(text) or text.startswith(existing):
#             return
#     self._system_prompt_additions.append(text)


# def _parse_relative_day(token: str, ref: date = None) -> Optional[date]:
#     ref = ref or date.today()
#     t = token.lower().strip()
#     if t == "today":
#         return ref
#     if t == "tomorrow":
#         return ref + timedelta(days=1)
#     if t in ("day after tomorrow", "day-after-tomorrow", "dayaftertomorrow"):
#         return ref + timedelta(days=2)
#     m = re.match(r'^(next|this)\s+([a-zA-Z]+)$', t)
#     if m:
#         which, weekday = m.groups()
#         try:
#             target_idx = list(calendar.day_name).index(weekday.capitalize())
#         except ValueError:
#             return None
#         current_idx = ref.weekday()
#         if which == "this":
#             days_ahead = (target_idx - current_idx) % 7
#             return ref + timedelta(days=days_ahead)
#         else:
#             days_ahead = ((target_idx - current_idx) % 7) + 7
#             return ref + timedelta(days=days_ahead)
#     return None


# def _parse_date_from_text(text: str, ref: date = None) -> Optional[str]:
#     """Try to parse a date from text; returns ISO date string or None."""
#     if not text:
#         return None
#     ref = ref or date.today()
#     text = text.strip()

#     # numeric forms
#     patterns = [
#         r'\b(\d{4}-\d{2}-\d{2})\b',
#         r'\b(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\b',
#     ]
#     for pat in patterns:
#         m = re.search(pat, text)
#         if m:
#             s = m.group(1)
#             for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y", "%d-%m-%y"):
#                 try:
#                     dt = datetime.strptime(s, fmt).date()
#                     return dt.isoformat()
#                 except Exception:
#                     continue
#             parts = re.split(r'[/-]', s)
#             if len(parts) == 3:
#                 try:
#                     d, mth, y = int(parts[0]), int(parts[1]), int(parts[2])
#                     if y < 100:
#                         y += 2000
#                     dt = date(y, mth, d)
#                     return dt.isoformat()
#                 except Exception:
#                     pass

#     # month name forms e.g. '28 October 2025' or 'Oct 28 2025'
#     month_names = '|'.join(list(calendar.month_name[1:]) + list(calendar.month_abbr[1:]))
#     m = re.search(r'\b(\d{1,2})\s+(%s)\s+(\d{4})\b' % month_names, text, flags=re.IGNORECASE)
#     if m:
#         d, mon, y = int(m.group(1)), m.group(2), int(m.group(3))
#         try:
#             mon_num = list(calendar.month_name).index(mon.capitalize())
#         except ValueError:
#             try:
#                 mon_num = list(calendar.month_abbr).index(mon.capitalize())
#             except Exception:
#                 mon_num = None
#         if mon_num:
#             try:
#                 dt = date(y, mon_num, d)
#                 return dt.isoformat()
#             except Exception:
#                 pass

#     # short month + day
#     m = re.search(r'\b([A-Za-z]{3,9})\s+(\d{1,2})(?:[,\s]+(\d{4}))?\b', text)
#     if m:
#         mon, d, y = m.group(1), int(m.group(2)), m.group(3)
#         try:
#             mon_num = list(calendar.month_name).index(mon.capitalize())
#         except ValueError:
#             try:
#                 mon_num = list(calendar.month_abbr).index(mon.capitalize())
#             except Exception:
#                 mon_num = None
#         if mon_num:
#             year = int(y) if y else ref.year
#             try:
#                 dt = date(year, mon_num, d)
#                 return dt.isoformat()
#             except Exception:
#                 pass

#     # relative words
#     tokens = re.findall(r'\b(?:today|tomorrow|day after tomorrow|next \w+|this \w+|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b',
#                         text, flags=re.IGNORECASE)
#     if tokens:
#         for t in tokens:
#             dt = _parse_relative_day(t, ref)
#             if dt:
#                 return dt.isoformat()

#     return None


# def _extract_entities_from_text(text: str) -> Dict[str, Any]:
#     """
#     Generic entity extraction from free text. Returns a dict with keys:
#       - dates: ISO date(s)
#       - emails: list
#       - phones: list
#       - pnr: first match (6 alnum)
#       - key_values: dict from 'key: value' or 'key = value' patterns
#       - quoted: list of quoted phrases (useful for explicit values)
#       - words: short capitalized words as possible names/locations
#     This extraction is intentionally generic and domain-agnostic.
#     """
#     out: Dict[str, Any] = {}
#     t = text or ""

#     # emails
#     emails = re.findall(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b', t)
#     if emails:
#         out['emails'] = list(dict.fromkeys(emails))

#     # phones (10-15 digits)
#     phones = re.findall(r'\b\d{10,15}\b', t)
#     if phones:
#         out['phones'] = list(dict.fromkeys(phones))

#     # pnr-like (6 alnum)
#     pnr = re.search(r'\b([A-Z0-9]{6})\b', t.upper())
#     if pnr:
#         out['pnr'] = pnr.group(1)

#     # key:value pairs
#     kv = {}
#     for m in re.finditer(r'(\b[\w- ]+?)\s*[:=]\s*("?[^,;"]+?"?)(?:[,;]|$)', t):
#         k = m.group(1).strip().lower()
#         v = m.group(2).strip().strip('"').strip()
#         kv[k] = v
#     if kv:
#         out['key_values'] = kv

#     # quoted phrases
#     quoted = re.findall(r'"([^"]+)"|\'([^\']+)\'', t)
#     quoted = [q[0] or q[1] for q in quoted]
#     if quoted:
#         out['quoted'] = quoted

#     # Date extraction (return first found)
#     date_iso = _parse_date_from_text(t)
#     if date_iso:
#         out['date'] = date_iso

#     # Capitalized words (possible Names/Places)
#     caps = re.findall(r'\b([A-Z][a-z]{1,}(?:\s+[A-Z][a-z]{1,}){0,2})\b', t)
#     if caps:
#         out['capitalized'] = list(dict.fromkeys(caps))

#     return out


# # -------------------------
# # Main class (generic)
# # -------------------------

# class UV_STT(STT[SpeechEvent]):
#     def __init__(self, base_url: str, system_prompt: Optional[str] = None, agent: Optional[Agent] = None,):
#         super().__init__(capabilities=STTCapabilities(streaming=False, interim_results=False))
        
#         if base_url.rstrip("/").endswith("chat/completions"):
#             self.url = base_url.rstrip("/")
#         else:
#             self.url = base_url.rstrip("/") + "/v1/chat/completions"
            

#         self.agent = agent or Agent()
#         self.base_system_prompt = system_prompt or agent_default.instructions
#         self.tools = self.agent.tools or agent_default.tools
#         # self.tools = self.agent.tools or []
#         # self.system_prompt = system_prompt or (agent_default.instructions)
#         # self.tools = agent_default.tools or []

#         self.chat_history: List[Dict[str, Any]] = []
#         self._system_prompt_additions: List[str] = []
#         self.func_map: Dict[str, Dict[str, Any]] = {}


#     def set_agent(self, agent: Agent):
#         self.agent = agent
#         self.system_prompt = agent.instructions
#         self.tools = agent.tools or []
        
#         self.agent = agent or Agent()
#         self.base_system_prompt = self.agent.instructions or agent_default.instructions
#         self.tools = self.agent.tools or agent_default.tools

#         self.chat_history: List[Dict[str, Any]] = []
#         self._system_prompt_additions: List[str] = []
#         self.func_map: Dict[str, Dict[str, Any]] = {}


# # class CustomSTT(STT[SpeechEvent]):
# #     def __init__(self, base_url: str, system_prompt: Optional[str] = None):
# #         super().__init__(capabilities=STTCapabilities(streaming=False, interim_results=False))

# #         if base_url.rstrip("/").endswith("chat/completions"):
# #             self.url = base_url.rstrip("/")
# #         else:
# #             self.url = base_url.rstrip("/") + "/v1/chat/completions"

# #         self.base_system_prompt = system_prompt or agent_default.instructions
# #         self.tools = agent_default.tools

# #         # chat/history state
# #         self.chat_history: List[Dict[str, Any]] = []
# #         self._system_prompt_additions: List[str] = []
# #         self.func_map: Dict[str, Dict[str, Any]] = {}

#     def _build_system_prompt(self) -> str:
#         parts = [self.base_system_prompt]
#         parts.extend(self._system_prompt_additions)
#         return "\n\n".join(parts)

#     def add_to_history(self, role: str, content: Any, name: Optional[str] = None):
#         message = {"role": role, "content": content}
#         if name:
#             message["name"] = name
#         self.chat_history.append(message)
#         logger.debug("Added to history: role=%s name=%s len=%d", role, name, len(str(content)))

#     def clear_history(self):
#         self.chat_history = []
#         self._system_prompt_additions = []
#         logger.info("Chat history cleared")

#     def get_history(self) -> List[Dict[str, Any]]:
#         return list(self.chat_history)

#     def set_history(self, history: List[Dict[str, Any]]):
#         self.chat_history = list(history)
#         logger.info("Chat history set to %d messages", len(history))

#     def extract_params_from_history(self, tool_name: str, current_args: dict) -> dict:
#         """
#         Generic extraction for missing parameters using heuristic NLU over user messages
#         and prior assistant tool calls.
#         """
#         if not self.chat_history or current_args is None:
#             return current_args or {}

#         # ensure func_map populated
#         parsed_functions = jsonify_tools(self.tools) or []
#         if not self.func_map:
#             self.func_map = {f["name"]: f for f in parsed_functions}

#         func_schema = self.func_map.get(tool_name)
#         props = func_schema.get("parameters", {}).get("properties", {}) if func_schema else {}
#         required = func_schema.get("parameters", {}).get("required", []) if func_schema else []

#         updated = dict(current_args or {})
#         # set of param names we might try to fill
#         candidate_params = set(required or []) | set((current_args or {}).keys()) | set(props.keys())

#         # find which are missing
#         missing = [p for p in candidate_params if p not in updated or _is_missing_val(updated.get(p))]

#         if not missing:
#             return updated

#         logger.debug("Looking for missing params %s in history", missing)

#         # reverse history
#         for msg in reversed(self.chat_history):
#             role = msg.get("role")
#             content = msg.get("content", "") or ""
#             if not isinstance(content, str):
#                 content = str(content)

#             # If assistant previously made a function/tool call, extract params from that JSON
#             if role == "assistant" and isinstance(content, str):
#                 try:
#                     cand = json.loads(content)
#                     if isinstance(cand, dict) and cand.get("name") == tool_name:
#                         params = cand.get("parameters", {}) or {}
#                         for p in missing[:]:
#                             if p in params and not _is_missing_val(params[p]):
#                                 updated[p] = params[p]
#                                 missing.remove(p)
#                                 logger.debug("Filled %s from previous assistant tool call", p)
#                 except Exception:
#                     pass

#             # For user messages, run generic entity extraction and try to map entities to params
#             if role == "user":
#                 text = content.strip()
#                 if not text:
#                     continue
#                 ents = _extract_entities_from_text(text)

#                 # map common types automatically
#                 for p in missing[:]:
#                     pl = p.lower()
#                     # date-like param names
#                     if "date" in pl or "day" in pl:
#                         if "date" in ents:
#                             updated[p] = ents["date"]; missing.remove(p); logger.debug("Filled %s with date %s", p, ents["date"]); continue
#                     # email
#                     if "email" in pl and "emails" in ents:
#                         updated[p] = ents["emails"][0]; missing.remove(p); logger.debug("Filled %s with email", p); continue
#                     # phone
#                     if ("phone" in pl or "mobile" in pl or "tel" in pl) and "phones" in ents:
#                         updated[p] = ents["phones"][0]; missing.remove(p); logger.debug("Filled %s with phone", p); continue
#                     # pnr-like
#                     if "pnr" in pl and "pnr" in ents:
#                         updated[p] = ents["pnr"]; missing.remove(p); logger.debug("Filled %s with pnr", p); continue

#                 # key:value direct matches
#                 if "key_values" in ents:
#                     kv = ents["key_values"]
#                     for p in missing[:]:
#                         if p.lower() in kv:
#                             updated[p] = kv[p.lower()]; missing.remove(p); logger.debug("Filled %s from key_values", p)

#                 # literal matches like "destination Chandigarh"
#                 for p in missing[:]:
#                     pl = p.lower()
#                     literal_match = re.search(r'\b' + re.escape(p) + r'\b\s*[:=]?\s*([A-Za-z0-9\s\-\,]+)', text, flags=re.IGNORECASE)
#                     if literal_match:
#                         v = literal_match.group(1).strip()
#                         v = re.split(r'\b(on|for|tomorrow|next|at)\b', v, maxsplit=1, flags=re.IGNORECASE)[0].strip()
#                         if v:
#                             updated[p] = v
#                             missing.remove(p)
#                             logger.debug("Filled %s from literal match '%s'", p, v)
#                             continue

#                 # fallback: quoted or capitalized tokens
#                 for p in missing[:]:
#                     if "quoted" in ents and ents["quoted"]:
#                         updated[p] = ents["quoted"][0]; missing.remove(p); logger.debug("Filled %s from quoted", p); continue
#                     if "capitalized" in ents and ents["capitalized"]:
#                         updated[p] = ents["capitalized"][0]; missing.remove(p); logger.debug("Filled %s from capitalized token", p); continue

#             if not missing:
#                 break

#         if updated != current_args:
#             logger.info("extract_params_from_history updated: %s", list(updated.keys()))
#         return updated

#     def _generate_missing_param_prompt(self, tool_name: str, missing_params: List[str]) -> str:
#         """Return a short, polite English prompt asking for missing parameters (internal keys filtered)."""
#         if not missing_params:
#             return "I need additional information to continue."

#         filtered = _filter_missing_param_names(missing_params)
#         if not filtered:
#             return "I need additional information to continue."

#         # try to get descriptions from schema if available
#         func_schema = self.func_map.get(tool_name)
#         props = func_schema.get("parameters", {}).get("properties", {}) if func_schema else {}

#         def label(p: str) -> str:
#             info = props.get(p, {}) if isinstance(props, dict) else {}
#             desc = info.get("description") if isinstance(info, dict) else None
#             if desc and isinstance(desc, str) and desc.strip():
#                 return desc.strip()
#             return p.replace("_", " ").replace("-", " ").strip()

#         labels = [label(p) for p in filtered]
#         if len(labels) == 1:
#             return f"Could you please provide {labels[0]}?"
#         if len(labels) == 2:
#             return f"Could you please provide {labels[0]} and {labels[1]}?"
#         return f"Could you please provide the following information: {', '.join(labels[:-1])}, and {labels[-1]}?"

#     def _build_messages_with_history(self, audio_b64: str, system_text: str, include_tools: bool = True) -> List[Dict[str, Any]]:
#         messages = [{"role": "system", "content": system_text}]
#         for msg in self.chat_history:
#             if msg.get("role") != "system":
#                 messages.append(msg)
#         user_content = [{"type": "input_audio", "input_audio": {"data": audio_b64, "format": "wav"}}]
#         messages.append({"role": "user", "content": user_content})
#         return messages

#     async def try_invoke_tool(self, name: str, args: Any = None, run_ctx: Any = None):
#         """
#         Invoke a local tool if present. If the tool's schema requires args that are missing,
#         returns {'__missing_args__': [...]} (internal keys filtered out).
#         """
#         if not name:
#             return None

#         if isinstance(args, str):
#             try:
#                 args = json.loads(args)
#             except Exception:
#                 args = {}

#         parsed_functions = jsonify_tools(self.tools) or []
#         if not self.func_map:
#             self.func_map = {f["name"]: f for f in parsed_functions}
#         func_schema = self.func_map.get(name)
#         required_by_schema = set((func_schema or {}).get("parameters", {}).get("required", []) or [])

#         args = dict(args or {})
#         placeholder_keys = [k for k, v in list(args.items()) if _is_missing_val(v)]
#         for k in placeholder_keys:
#             args.pop(k, None)

#         # sanitize internal keys
#         internal_keys = {"ctx", "_ctx", "_raw_args", "_llm_prompt", "ctx_prompt", "prompt", "session"}
#         do_not_strip = set()
#         # inspect tools to see if positional args must be preserved
#         try:
#             for t in (self.tools or []):
#                 tname = getattr(t, "name", None) or getattr(t, "__name__", None)
#                 if not tname and isinstance(t, dict) and t.get("function"):
#                     tname = t["function"].get("name")
#                 if tname != name:
#                     continue
#                 callable_obj = t if callable(t) and not inspect.isclass(t) else getattr(t, "function", None) if hasattr(t, "function") else None
#                 if callable_obj:
#                     try:
#                         sig = inspect.signature(callable_obj)
#                         params = list(sig.parameters.values())
#                         if params:
#                             first = params[0]
#                             if first.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD) and first.default is inspect._empty:
#                                 do_not_strip.add(first.name)
#                     except Exception:
#                         pass
#                 break
#         except Exception:
#             pass

#         for k in list(internal_keys):
#             if k in args and k not in required_by_schema and k not in do_not_strip:
#                 args.pop(k, None)

#         # validate required params
#         if func_schema:
#             required = func_schema.get("parameters", {}).get("required", []) or []
#             missing = []
#             for k in required:
#                 if k not in args or _is_missing_val(args.get(k)):
#                     missing.append(k)
#             if missing:
#                 filtered_missing = _filter_missing_param_names(missing)
#                 logger.debug("Tool %s missing args %s -> filtered %s", name, missing, filtered_missing)
#                 return {"__missing_args__": filtered_missing}

#         # locate and call the tool
#         for t in (self.tools or []):
#             tname = getattr(t, "name", None) or getattr(t, "__name__", None)
#             if not tname and isinstance(t, dict) and t.get("function"):
#                 tname = t["function"].get("name")
#             if tname != name:
#                 continue

#             try:
#                 callable_obj = None
#                 if callable(t) and not inspect.isclass(t):
#                     callable_obj = t
#                 elif hasattr(t, "function") and callable(getattr(t, "function")):
#                     callable_obj = getattr(t, "function")
#                 elif isinstance(t, dict) and callable(t.get("function")):
#                     callable_obj = t.get("function")

#                 if not callable_obj:
#                     continue

#                 kwargs = dict(args or {})

#                 try:
#                     sig = inspect.signature(callable_obj)
#                     params = list(sig.parameters.values())
#                 except Exception:
#                     sig = None
#                     params = []

#                 positional_args = []
#                 if params:
#                     first = params[0]
#                     if first.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD):
#                         first_name = first.name
#                         if first_name in kwargs:
#                             positional_args.append(kwargs.pop(first_name))
#                         else:
#                             if run_ctx is not None:
#                                 positional_args.append(run_ctx)
#                             else:
#                                 rc = getattr(self, "current_run_ctx", None)
#                                 if rc is not None:
#                                     positional_args.append(rc)
#                                 else:
#                                     placeholder = SimpleNamespace(
#                                         request_id=getattr(self, "last_request_id", None),
#                                         language=getattr(self, "last_language", None),
#                                         user_input=kwargs.get("user_input") or "",
#                                         tools=self.tools,
#                                     )
#                                     positional_args.append(placeholder)

#                 for internal in ("_raw_args", "_llm_prompt", "ctx_prompt"):
#                     kwargs.pop(internal, None)

#                 if inspect.iscoroutinefunction(callable_obj):
#                     return await callable_obj(*positional_args, **kwargs)
#                 else:
#                     res = callable_obj(*positional_args, **kwargs)
#                     if inspect.isawaitable(res):
#                         return await res
#                     return res

#             except TypeError as te:
#                 logger.exception("Invoking tool %s failed TypeError: %s", name, te)
#                 # return missing params if detectable
#                 func_schema = self.func_map.get(name)
#                 if func_schema:
#                     req = func_schema.get("parameters", {}).get("required", [])
#                     if req:
#                         return {"__missing_args__": _filter_missing_param_names(list(req))}
#                 # try signature-based inspection
#                 try:
#                     for t in (self.tools or []):
#                         tname = getattr(t, "name", None) or getattr(t, "__name__", None)
#                         if tname == name:
#                             callable_obj = t if callable(t) else getattr(t, "function", None) if hasattr(t, "function") else None
#                             break
#                     if callable_obj:
#                         sig = inspect.signature(callable_obj)
#                         missing_params = []
#                         for pname, p in sig.parameters.items():
#                             if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD) and p.default is inspect._empty:
#                                 if pname not in args:
#                                     missing_params.append(pname)
#                         if missing_params:
#                             return {"__missing_args__": _filter_missing_param_names(missing_params)}
#                 except Exception:
#                     pass
#                 return {"__missing_args__": ["<unknown>"]}
#             except Exception:
#                 logger.exception("Invoking tool %s failed", name)
#                 return {"error": f"tool {name} invocation failed"}

#         logger.debug("Tool %s not found locally", name)
#         return None

#     async def _llm_call_with_tool_result_stream(self, fname: str, tool_result: Any, system_text: str, user_audio_placeholder: str, timeout: float):
#         """Stream chunks from LLM to summarize tool result (generic system prompt)."""
#         tool_content = tool_result if isinstance(tool_result, str) else json.dumps(tool_result, ensure_ascii=False)

#         followup_system_prompt = (
#             "You are a helpful assistant. You have received structured tool results from a backend call. "
#             "Respond naturally in clear English, with a polite and professional tone. "
#             "Do not output JSON or code. Summarize the tool result in 1-3 short sentences."
#         )

#         messages = [
#             {"role": "system", "content": followup_system_prompt},
#             {"role": "user", "content": user_audio_placeholder},
#             {"role": "tool", "name": fname, "content": tool_content},
#         ]

#         payload = {"model": "self-hosted", "stream": True, "messages": messages}
#         headers = {"Content-Type": "application/json"}

#         async with httpx.AsyncClient(timeout=timeout) as client:
#             async with client.stream("POST", self.url, json=payload, headers=headers) as resp:
#                 resp.raise_for_status()
#                 last_parsed = None
#                 async for raw_line in resp.aiter_lines():
#                     if not raw_line:
#                         continue
#                     line = raw_line.strip()
#                     json_data = line[6:].strip() if line.startswith("data: ") else line
#                     if json_data == "[DONE]":
#                         break
#                     try:
#                         obj = json.loads(json_data)
#                         last_parsed = obj
#                     except Exception:
#                         continue

#                     choice = (obj.get("choices") or [{}])[0]
#                     delta = choice.get("delta", {}) or {}
#                     content = delta.get("content")
#                     if content:
#                         yield content
#                         continue

#                 if last_parsed:
#                     choices = last_parsed.get("choices") or []
#                     if choices:
#                         first = choices[0]
#                         msg = first.get("message") or {}
#                         text = msg.get("content") or first.get("text")
#                         if text:
#                             yield text
#                             return
#                     fallback_text = last_parsed.get("transcription") or last_parsed.get("text")
#                     if fallback_text:
#                         yield fallback_text
#                         return

#     async def _llm_call_with_tool_result(self, fname: str, tool_result: Any, system_text: str, user_audio_placeholder: str, timeout: float):
#         acc = []
#         try:
#             async for chunk in self._llm_call_with_tool_result_stream(fname, tool_result, system_text, user_audio_placeholder, timeout):
#                 acc.append(chunk)
#         except Exception:
#             try:
#                 tool_content = tool_result if isinstance(tool_result, str) else json.dumps(tool_result, ensure_ascii=False)
#                 followup_system_prompt = (
#                     "You are a helpful assistant. You have received structured tool results from a backend call. "
#                     "Respond naturally in clear English. Do not output JSON or code. Summarize the tool result in 1-3 short sentences."
#                 )
#                 messages = [
#                     {"role": "system", "content": followup_system_prompt},
#                     {"role": "user", "content": user_audio_placeholder},
#                     {"role": "tool", "name": fname, "content": tool_content},
#                 ]
#                 payload = {"model": "self-hosted", "stream": False, "messages": messages}
#                 async with httpx.AsyncClient(timeout=timeout) as client:
#                     r = await client.post(self.url, json=payload, headers={"Content-Type": "application/json"})
#                     r.raise_for_status()
#                     parsed = r.json()
#                 choices = parsed.get("choices") or []
#                 if choices:
#                     first = choices[0]
#                     msg = first.get("message") or {}
#                     return msg.get("content") or first.get("text") or None
#                 return None
#             except Exception:
#                 logger.exception("Fallback LLM call failed")
#                 return None
#         return "".join(acc) if acc else None

#     async def _execute_tool_and_summarize(
#         self,
#         fname: str,
#         fargs: dict,
#         system_text: str,
#         run_ctx: Any,
#         timeout: float
#     ) -> Tuple[Any, str]:
#         """
#         Execute tool, store history, and return (tool_result, assistant_text_or_prompt).
#         If tool returns {"__missing_args__": [...]}, assistant_text_or_prompt is the user prompt asking for them.
#         Otherwise assistant_text_or_prompt is the LLM-produced natural summary of the tool result.
#         """
#         # Ensure history extraction done
#         fargs = self.extract_params_from_history(fname, fargs or {})

#         # Invoke tool
#         tool_result = await self.try_invoke_tool(fname, fargs, run_ctx=run_ctx)

#         # record tool call in history
#         try:
#             self.add_to_history("assistant", json.dumps({"name": fname, "parameters": fargs}))
#         except Exception:
#             self.add_to_history("assistant", str({"name": fname, "parameters": fargs}))

#         # record tool result
#         try:
#             tr_text = tool_result if isinstance(tool_result, str) else json.dumps(tool_result, ensure_ascii=False)
#             self.add_to_history("tool", tr_text, name=fname)
#             _add_system_prompt_addition(self, f"ToolResult ({fname}): {tr_text}")
#         except Exception:
#             try:
#                 self.add_to_history("tool", str(tool_result), name=fname)
#             except Exception:
#                 pass

#         # missing args => return a prompt
#         if isinstance(tool_result, dict) and tool_result.get("__missing_args__"):
#             missing = tool_result.get("__missing_args__") or []
#             missing = [m for m in missing if m and m not in {"ctx", "_ctx", "_raw_args", "_llm_prompt", "ctx_prompt", "prompt"}]
#             prompt = self._generate_missing_param_prompt(fname, missing)
#             return tool_result, prompt

#         # otherwise summarize using LLM
#         assistant_after_tool = ""
#         try:
#             async for chunk in self._llm_call_with_tool_result_stream(
#                 fname, tool_result, system_text, "[user audio input]", timeout
#             ):
#                 assistant_after_tool += chunk
#         except Exception:
#             assistant_after_tool = await self._llm_call_with_tool_result(
#                 fname, tool_result, system_text, "[user audio input]", timeout
#             ) or ""

#         if assistant_after_tool:
#             try:
#                 _add_system_prompt_addition(self, f"Assistant: {assistant_after_tool}")
#             except Exception:
#                 pass

#         return tool_result, assistant_after_tool

#     async def _recognize_impl(self, buffer: rtc.AudioFrame, **kwargs: Any) -> SpeechEvent:
#         language = kwargs.get("language") or "en"
#         if not isinstance(language, str) or not language:
#             language = "en"
#         request_id = kwargs.get("request_id") or str(uuid.uuid4())

#         run_ctx = SimpleNamespace(request_id=request_id, language=language, session=None, user_input_summary=None)
#         self.current_run_ctx = run_ctx
#         self.last_request_id = request_id
#         self.last_language = language

#         try:
#             pcm = bytes(buffer.data)
#             wav_io = BytesIO()
#             with wave.open(wav_io, "wb") as wf:
#                 wf.setnchannels(1)
#                 wf.setsampwidth(2)
#                 wf.setframerate(16000)
#                 wf.writeframes(pcm)
#             wav_io.seek(0)
#             wav_bytes = wav_io.read()
#             audio_b64 = base64.b64encode(wav_bytes).decode("ascii")

#             parsed_functions = jsonify_tools(self.tools) or []
#             self.func_map = {f["name"]: f for f in parsed_functions}

#             system_text = self._build_system_prompt().strip()
#             if parsed_functions:
#                 fn_header = (
#                     "\n\nGiven the following functions, respond with a JSON function call "
#                     "in the format {\"name\": function_name, \"parameters\": {...}} when appropriate.\n\n"
#                 )
#                 fn_blocks = []
#                 for f in parsed_functions:
#                     block = {"type": "function", "function": f}
#                     fn_blocks.append(json.dumps(block, indent=4, ensure_ascii=False))
#                 system_text = system_text + fn_header + ("\n\n".join(fn_blocks))
#                 system_text += "\n\n<|audio|>"

#             messages = self._build_messages_with_history(audio_b64, system_text)

#             payload = {"model": "self-hosted", "stream": True, "messages": messages}

#             accumulated = ""
#             timeout = kwargs.get("timeout", 60.0)
#             current_func_name = None
#             func_args_buf = ""
#             last_parsed = None

#             # --- buffering/locking additions ---
#             processing_tool = False
#             # NOTE: Per request: do NOT buffer incoming audio/text during tool execution.
#             # Incoming content while processing_tool == True will be dropped.
#             tool_execution_lock = asyncio.Lock()
#             # --- end additions ---

#             async with httpx.AsyncClient(timeout=timeout) as client:
#                 async with client.stream("POST", self.url, json=payload, headers={"Content-Type": "application/json"}) as resp:
#                     resp.raise_for_status()
#                     async for raw_line in resp.aiter_lines():
#                         if not raw_line:
#                             continue
#                         line = raw_line.strip()
#                         json_data = line[6:].strip() if line.startswith("data: ") else line
#                         if json_data == "[DONE]":
#                             break

#                         try:
#                             obj = json.loads(json_data)
#                             last_parsed = obj
#                         except Exception:
#                             continue

#                         choice = (obj.get("choices") or [{}])[0]
#                         delta = choice.get("delta", {}) or {}
#                         # safe function-call detection
#                         funccall = delta.get("function_call") or delta.get("tool_call") or (delta.get("tool_calls") or [None])[0]
#                         content = delta.get("content")
#                         if content:
#                             if current_func_name:
#                                 func_args_buf += content
#                             else:
#                                 # if we're currently processing a tool, DROP incoming content (do not buffer)
#                                 if processing_tool:
#                                     # drop incoming streaming content while tool executes
#                                     continue
#                                 else:
#                                     accumulated += content
#                                     maybe_obj, js_start, js_end = extract_first_json_object(accumulated)
#                                     if maybe_obj:
#                                         func_obj = maybe_obj.get("function_call") or maybe_obj.get("function") or maybe_obj
#                                         fname = func_obj.get("name")
#                                         fargs = func_obj.get("arguments") or func_obj.get("parameters") or {}
#                                         if isinstance(fargs, str):
#                                             try:
#                                                 fargs = json.loads(fargs)
#                                             except Exception:
#                                                 fargs = {"_raw_args": fargs}

#                                         if fname:
#                                             # remove the JSON chunk from accumulated so natural text remains
#                                             if js_start != -1:
#                                                 accumulated = accumulated[:js_start] + (accumulated[js_end:] if js_end != -1 else "")

#                                             # extract params from history to auto-fill missing ones
#                                             fargs = self.extract_params_from_history(fname, fargs)

#                                             func_schema = self.func_map.get(fname)
#                                             schema_missing = []
#                                             if func_schema:
#                                                 required = func_schema.get("parameters", {}).get("required", []) or []
#                                                 for k in required:
#                                                     if k not in fargs or _is_missing_val(fargs.get(k)):
#                                                         schema_missing.append(k)

#                                             if schema_missing:
#                                                 prompt = self._generate_missing_param_prompt(fname, schema_missing)
#                                                 accumulated += prompt
#                                             else:
#                                                 # unified tool execution + summarization with locking
#                                                 processing_tool = True
#                                                 try:
#                                                     async with tool_execution_lock:
#                                                         # await the tool execution & summarization (blocking until returned)
#                                                         tool_result, assistant_after_tool = await self._execute_tool_and_summarize(
#                                                             fname, fargs, system_text, run_ctx, timeout
#                                                         )
#                                                 finally:
#                                                     processing_tool = False

#                                                 if isinstance(tool_result, dict) and tool_result.get("__missing_args__"):
#                                                     # assistant_after_tool is a prompt in this case
#                                                     accumulated += assistant_after_tool
#                                                 else:
#                                                     if assistant_after_tool:
#                                                         accumulated += assistant_after_tool

#                         # handle direct tool_calls shapes
#                         tool_calls = delta.get("tool_calls") or delta.get("tool_call")
#                         if tool_calls:
#                             tc = tool_calls[0] if isinstance(tool_calls, list) else tool_calls
#                             func_obj = tc.get("function") if isinstance(tc, dict) and tc.get("function") else tc if isinstance(tc, dict) else None
#                             if func_obj:
#                                 fname = func_obj.get("name")
#                                 fargs = func_obj.get("arguments") or func_obj.get("args") or {}
#                                 if isinstance(fargs, str):
#                                     try:
#                                         fargs = json.loads(fargs)
#                                     except Exception:
#                                         fargs = {"_raw_args": fargs}

#                                 fargs = self.extract_params_from_history(fname, fargs)

#                                 # buffer/lock wrapper — DO NOT buffer incoming content while this executes
#                                 processing_tool = True
#                                 try:
#                                     async with tool_execution_lock:
#                                         tool_result, assistant_after_tool = await self._execute_tool_and_summarize(
#                                             fname, fargs, system_text, run_ctx, timeout
#                                         )
#                                 finally:
#                                     processing_tool = False

#                                 if isinstance(tool_result, dict) and tool_result.get("__missing_args__"):
#                                     accumulated += assistant_after_tool
#                                 else:
#                                     if assistant_after_tool:
#                                         accumulated += assistant_after_tool
#                                 continue

#                         # handle funccall shapes from delta
#                         if funccall:
#                             fname = None
#                             args_part = {}
#                             if isinstance(funccall, dict):
#                                 fname = funccall.get("name")
#                                 args_part = funccall.get("arguments") or funccall.get("args") or {}
#                                 if isinstance(args_part, str):
#                                     try:
#                                         args_part = json.loads(args_part)
#                                     except Exception:
#                                         args_part = {"_raw_args": args_part}
#                             if fname:
#                                 args_part = self.extract_params_from_history(fname, args_part)

#                                 # buffer/lock wrapper — DO NOT buffer incoming content while this executes
#                                 processing_tool = True
#                                 try:
#                                     async with tool_execution_lock:
#                                         tool_result, assistant_after_tool = await self._execute_tool_and_summarize(
#                                             fname, args_part, system_text, run_ctx, timeout
#                                         )
#                                 finally:
#                                     processing_tool = False

#                                 if isinstance(tool_result, dict) and tool_result.get("__missing_args__"):
#                                     accumulated += assistant_after_tool
#                                 else:
#                                     if assistant_after_tool:
#                                         accumulated += assistant_after_tool

#                                 current_func_name = None
#                                 func_args_buf = ""
#                             else:
#                                 current_func_name = fname
#                                 if isinstance(args_part, str):
#                                     func_args_buf += args_part
#                             continue

#                         # collecting streaming function args
#                         if current_func_name and func_args_buf:
#                             try:
#                                 parsed_args = json.loads(func_args_buf)
#                                 parsed_args = self.extract_params_from_history(current_func_name, parsed_args)

#                                 # buffer/lock wrapper — DO NOT buffer incoming content while this executes
#                                 processing_tool = True
#                                 try:
#                                     async with tool_execution_lock:
#                                         tool_result, assistant_after_tool = await self._execute_tool_and_summarize(
#                                             current_func_name, parsed_args, system_text, run_ctx, timeout
#                                         )
#                                 finally:
#                                     processing_tool = False

#                                 if isinstance(tool_result, dict) and tool_result.get("__missing_args__"):
#                                     accumulated += assistant_after_tool
#                                 else:
#                                     if assistant_after_tool:
#                                         accumulated += assistant_after_tool

#                                 current_func_name = None
#                                 func_args_buf = ""
#                             except Exception:
#                                 pass

#             # end streaming for-loop

#             if not accumulated and last_parsed:
#                 parsed = last_parsed
#                 choices = parsed.get("choices") or []
#                 if choices:
#                     first = choices[0]
#                     msg = first.get("message") or {}
#                     accumulated = msg.get("content", "") or first.get("text", "") or accumulated
#                     func = msg.get("function_call") or first.get("function_call")
#                     if func:
#                         fname = func.get("name")
#                         args = func.get("arguments") or {}
#                         if isinstance(args, str):
#                             try:
#                                 args = json.loads(args)
#                             except Exception:
#                                 args = {"_raw_args": args}

#                         args = self.extract_params_from_history(fname, args)

#                         # buffer/lock wrapper for final parsed function_call — DO NOT buffer incoming content while this executes
#                         processing_tool = True
#                         try:
#                             async with tool_execution_lock:
#                                 tool_result, assistant_after_tool = await self._execute_tool_and_summarize(
#                                     fname, args, system_text, run_ctx, timeout
#                                 )
#                         finally:
#                             processing_tool = False

#                         if isinstance(tool_result, dict) and tool_result.get("__missing_args__"):
#                             accumulated += assistant_after_tool
#                         else:
#                             if assistant_after_tool:
#                                 accumulated += assistant_after_tool
#                 else:
#                     accumulated = parsed.get("transcription") or parsed.get("text") or accumulated

#             final_text = (accumulated or "").strip()
#             if not final_text:
#                 final_text = "[inaudible]"

#             # store final assistant response in history and system additions (deduped)
#             try:
#                 safe_final = strip_json_objects(final_text).strip()
#                 if safe_final:
#                     self.add_to_history("assistant", safe_final)
#                     _add_system_prompt_addition(self, f"Assistant: {safe_final}")
#             except Exception:
#                 pass

#             event = SpeechEvent(type=SpeechEventType.FINAL_TRANSCRIPT, alternatives=[SpeechData(language=language, text=final_text)])
#             setattr(event, "language", language)
#             setattr(event, "request_id", request_id)
#             logger.debug("Returning SpeechEvent request_id=%s len=%d", request_id, len(final_text))
#             return event

#         except Exception as exc:
#             logger.exception("Unhandled error inside _recognize_impl: %s", exc)
#             err_text = f"[stt_error: {type(exc).__name__}: {str(exc)}]"
#             evt = SpeechEvent(type=SpeechEventType.FINAL_TRANSCRIPT, alternatives=[SpeechData(language=language, text=err_text)])
#             setattr(evt, "language", language)
#             setattr(evt, "request_id", request_id)
#             return evt










# stt.py (generic, tool-agnostic STT with history-aware param extraction and unified tool execution)
import base64
import json
import wave
from io import BytesIO
from typing import Any, Optional, List, Dict, Tuple
import httpx
import logging
from livekit import rtc
from livekit.agents.stt.stt import (
    STT,
    STTCapabilities,
    SpeechEvent,
    SpeechEventType,
    SpeechData,
)
from livekit.agents import Agent
from Agent_Working import agent_default
import uuid
import inspect
from pydantic import BaseModel
from types import SimpleNamespace
import re
from datetime import datetime, timedelta, date
import calendar

logger = logging.getLogger(__name__)

MISSING_PLACEHOLDERS = {
    "", None, "unknown", "n/a", "na", "none", "null",
    "not provided", "unspecified", "unk", "n/a.", "n.a.", "nil"
}


def _is_missing_val(v: Any) -> bool:
    """Return True when a value should be considered 'missing'."""
    if v is None:
        return True
    if isinstance(v, str):
        s = v.strip().lower()
        return s in MISSING_PLACEHOLDERS or s == "" or s == "?"
    return False


def extract_first_json_object(s: str):
    """Return first balanced JSON object found in s (obj, start_idx, end_idx)."""
    if not s:
        return None, -1, -1
    start = s.find("{")
    if start == -1:
        return None, -1, -1
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(s)):
        ch = s[i]
        if ch == '"' and not esc:
            in_str = not in_str
        if not in_str:
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
        if ch == "\\" and not esc:
            esc = True
        else:
            esc = False
        if depth == 0 and not in_str:
            candidate = s[start: i + 1]
            try:
                obj = json.loads(candidate)
                return obj, start, i + 1
            except Exception:
                return None, start, i + 1
    return None, start, -1


def _normalize_schema_obj(schema_obj):
    """Make tool schema JSON-serializable if possible."""
    if schema_obj is None:
        return None
    if isinstance(schema_obj, dict):
        return schema_obj
    if isinstance(schema_obj, BaseModel):
        return schema_obj.dict()
    if hasattr(schema_obj, "schema") and callable(schema_obj.schema):
        try:
            return schema_obj.schema()
        except Exception:
            pass
    if hasattr(schema_obj, "dict") and callable(schema_obj.dict):
        try:
            return schema_obj.dict()
        except Exception:
            pass
    if callable(schema_obj):
        try:
            result = schema_obj()
            if isinstance(result, dict):
                return result
        except Exception:
            pass
    try:
        return json.loads(json.dumps(schema_obj, default=lambda o: getattr(o, "__dict__", str(o))))
    except Exception:
        return None


def jsonify_tools(tools: Optional[list]) -> Optional[list[dict]]:
    """Convert local tool objects into OpenAI-style function dicts."""
    if not tools:
        return None
    parsed = []
    for t in tools:
        try:
            name = getattr(t, "name", None) or getattr(t, "__name__", None)
            schema_candidate = None
            if hasattr(t, "schema"):
                schema_candidate = getattr(t, "schema")
            elif hasattr(t, "raw_schema"):
                schema_candidate = getattr(t, "raw_schema")
            elif hasattr(t, "get_schema"):
                schema_candidate = getattr(t, "get_schema")
            else:
                if isinstance(t, dict) and "schema" in t:
                    schema_candidate = t["schema"]

            schema = _normalize_schema_obj(schema_candidate)

            func = {
                "name": name or (schema.get("name") if isinstance(schema, dict) else "unnamed_tool"),
                "description": "",
                "parameters": {"type": "object", "properties": {}}
            }

            if isinstance(schema, dict):
                if "description" in schema and not func["description"]:
                    func["description"] = schema.get("description") or func["description"]

                if "parameters" in schema and isinstance(schema["parameters"], dict):
                    func["parameters"] = schema["parameters"]
                else:
                    props = schema.get("properties") or schema.get("args") or schema.get("parameters", {}).get("properties")
                    if isinstance(props, dict) and props:
                        func["parameters"]["properties"] = props
                    else:
                        func["parameters"]["properties"] = func["parameters"].get("properties", {})

                if "required" in schema and isinstance(schema["required"], (list, tuple)):
                    func["parameters"]["required"] = list(schema["required"])

            try:
                json.dumps(func)
            except TypeError:
                func = json.loads(json.dumps(func, default=lambda o: str(o)))

            parsed.append(func)
        except Exception:
            logger.exception("Error serializing tool %s", getattr(t, "name", str(t)))
            continue
    return parsed if parsed else None


def strip_json_objects(s: str) -> str:
    """Remove JSON objects embedded in assistant text (keeps the natural text)."""
    out = s
    while True:
        maybe_obj, start, end = extract_first_json_object(out)
        if not maybe_obj:
            break
        if start != -1:
            if end != -1:
                out = out[:start] + out[end:]
            else:
                out = out[:start]
    return out


# ---------- Generic helpers (tool-agnostic) ----------
def _filter_missing_param_names(missing: List[str]) -> List[str]:
    """Filter out internal/system param names before asking user for them."""
    if not missing:
        return []
    internal_names = {"ctx", "_ctx", "_raw_args", "_llm_prompt", "ctx_prompt", "prompt", "session"}
    return [m for m in missing if m not in internal_names]


def _add_system_prompt_addition(self, text: str):
    """Append a system prompt addition only if a near-duplicate doesn't already exist."""
    if not text:
        return
    for existing in getattr(self, "_system_prompt_additions", []):
        if existing == text or existing.startswith(text) or text.startswith(existing):
            return
    self._system_prompt_additions.append(text)


def _parse_relative_day(token: str, ref: date = None) -> Optional[date]:
    ref = ref or date.today()
    t = token.lower().strip()
    if t == "today":
        return ref
    if t == "tomorrow":
        return ref + timedelta(days=1)
    if t in ("day after tomorrow", "day-after-tomorrow", "dayaftertomorrow"):
        return ref + timedelta(days=2)
    m = re.match(r'^(next|this)\s+([a-zA-Z]+)$', t)
    if m:
        which, weekday = m.groups()
        try:
            target_idx = list(calendar.day_name).index(weekday.capitalize())
        except ValueError:
            return None
        current_idx = ref.weekday()
        if which == "this":
            days_ahead = (target_idx - current_idx) % 7
            return ref + timedelta(days=days_ahead)
        else:
            days_ahead = ((target_idx - current_idx) % 7) + 7
            return ref + timedelta(days=days_ahead)
    return None


def _parse_date_from_text(text: str, ref: date = None) -> Optional[str]:
    """Try to parse a date from text; returns ISO date string or None."""
    if not text:
        return None
    ref = ref or date.today()
    text = text.strip()

    # numeric forms
    patterns = [
        r'\b(\d{4}-\d{2}-\d{2})\b',
        r'\b(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\b',
    ]
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            s = m.group(1)
            for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y", "%d-%m-%y"):
                try:
                    dt = datetime.strptime(s, fmt).date()
                    return dt.isoformat()
                except Exception:
                    continue
            parts = re.split(r'[/-]', s)
            if len(parts) == 3:
                try:
                    d, mth, y = int(parts[0]), int(parts[1]), int(parts[2])
                    if y < 100:
                        y += 2000
                    dt = date(y, mth, d)
                    return dt.isoformat()
                except Exception:
                    pass

    # month name forms e.g. '28 October 2025' or 'Oct 28 2025'
    month_names = '|'.join(list(calendar.month_name[1:]) + list(calendar.month_abbr[1:]))
    m = re.search(r'\b(\d{1,2})\s+(%s)\s+(\d{4})\b' % month_names, text, flags=re.IGNORECASE)
    if m:
        d, mon, y = int(m.group(1)), m.group(2), int(m.group(3))
        try:
            mon_num = list(calendar.month_name).index(mon.capitalize())
        except ValueError:
            try:
                mon_num = list(calendar.month_abbr).index(mon.capitalize())
            except Exception:
                mon_num = None
        if mon_num:
            try:
                dt = date(y, mon_num, d)
                return dt.isoformat()
            except Exception:
                pass

    # short month + day
    m = re.search(r'\b([A-Za-z]{3,9})\s+(\d{1,2})(?:[,\s]+(\d{4}))?\b', text)
    if m:
        mon, d, y = m.group(1), int(m.group(2)), m.group(3)
        try:
            mon_num = list(calendar.month_name).index(mon.capitalize())
        except ValueError:
            try:
                mon_num = list(calendar.month_abbr).index(mon.capitalize())
            except Exception:
                mon_num = None
        if mon_num:
            year = int(y) if y else ref.year
            try:
                dt = date(year, mon_num, d)
                return dt.isoformat()
            except Exception:
                pass

    # relative words
    tokens = re.findall(r'\b(?:today|tomorrow|day after tomorrow|next \w+|this \w+|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b',
                        text, flags=re.IGNORECASE)
    if tokens:
        for t in tokens:
            dt = _parse_relative_day(t, ref)
            if dt:
                return dt.isoformat()

    return None


def _extract_entities_from_text(text: str) -> Dict[str, Any]:
    """
    Generic entity extraction from free text. Returns a dict with keys:
      - dates: ISO date(s)
      - emails: list
      - phones: list
      - pnr: first match (6 alnum)
      - key_values: dict from 'key: value' or 'key = value' patterns
      - quoted: list of quoted phrases (useful for explicit values)
      - words: short capitalized words as possible names/locations
    This extraction is intentionally generic and domain-agnostic.
    """
    out: Dict[str, Any] = {}
    t = text or ""

    # emails
    emails = re.findall(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b', t)
    if emails:
        out['emails'] = list(dict.fromkeys(emails))

    # phones (10-15 digits)
    phones = re.findall(r'\b\d{10,15}\b', t)
    if phones:
        out['phones'] = list(dict.fromkeys(phones))

    # pnr-like (6 alnum)
    pnr = re.search(r'\b([A-Z0-9]{6})\b', t.upper())
    if pnr:
        out['pnr'] = pnr.group(1)

    # key:value pairs
    kv = {}
    for m in re.finditer(r'(\b[\w- ]+?)\s*[:=]\s*("?[^,;"]+?"?)(?:[,;]|$)', t):
        k = m.group(1).strip().lower()
        v = m.group(2).strip().strip('"').strip()
        kv[k] = v
    if kv:
        out['key_values'] = kv

    # quoted phrases
    quoted = re.findall(r'"([^"]+)"|\'([^\']+)\'', t)
    quoted = [q[0] or q[1] for q in quoted]
    if quoted:
        out['quoted'] = quoted

    # Date extraction (return first found)
    date_iso = _parse_date_from_text(t)
    if date_iso:
        out['date'] = date_iso

    # Capitalized words (possible Names/Places)
    caps = re.findall(r'\b([A-Z][a-z]{1,}(?:\s+[A-Z][a-z]{1,}){0,2})\b', t)
    if caps:
        out['capitalized'] = list(dict.fromkeys(caps))

    return out



# -------------------------
# Main class (generic)
# -------------------------

class UV_STT(STT[SpeechEvent]):
    def __init__(self, base_url: str, system_prompt: Optional[str] = None, agent: Optional[Agent] = None,):
        super().__init__(capabilities=STTCapabilities(streaming=False, interim_results=False))
        
        if base_url.rstrip("/").endswith("chat/completions"):
            self.url = base_url.rstrip("/")
        else:
            self.url = base_url.rstrip("/") + "/v1/chat/completions"
            

        self.agent = agent or Agent()
        self.base_system_prompt = system_prompt or agent_default.instructions
        self.tools = self.agent.tools or agent_default.tools
        # self.tools = self.agent.tools or []
        # self.system_prompt = system_prompt or (agent_default.instructions)
        # self.tools = agent_default.tools or []

        self.chat_history: List[Dict[str, Any]] = []
        self._system_prompt_additions: List[str] = []
        self.func_map: Dict[str, Dict[str, Any]] = {}


    def set_agent(self, agent: Agent):
        self.agent = agent
        self.system_prompt = agent.instructions
        self.tools = agent.tools or []
        
        self.agent = agent or Agent()
        self.base_system_prompt = self.agent.instructions or agent_default.instructions
        self.tools = self.agent.tools or agent_default.tools

        self.chat_history: List[Dict[str, Any]] = []
        self._system_prompt_additions: List[str] = []
        self.func_map: Dict[str, Dict[str, Any]] = {}
    
# class CustomSTT(STT[SpeechEvent]):
#     def __init__(self, base_url: str, system_prompt: Optional[str] = None):
#         super().__init__(capabilities=STTCapabilities(streaming=False, interim_results=False))

#         if base_url.rstrip("/").endswith("chat/completions"):
#             self.url = base_url.rstrip("/")
#         else:
#             self.url = base_url.rstrip("/") + "/v1/chat/completions"

#         self.base_system_prompt = system_prompt or agent_default.instructions
#         self.tools = agent_default.tools

#         # chat/history state
#         self.chat_history: List[Dict[str, Any]] = []
#         self._system_prompt_additions: List[str] = []
#         self.func_map: Dict[str, Dict[str, Any]] = {}

    def _build_system_prompt(self) -> str:
        parts = [self.base_system_prompt]
        parts.extend(self._system_prompt_additions)
        return "\n\n".join(parts)

    def add_to_history(self, role: str, content: Any, name: Optional[str] = None):
        message = {"role": role, "content": content}
        if name:
            message["name"] = name
        self.chat_history.append(message)
        logger.debug("Added to history: role=%s name=%s len=%d", role, name, len(str(content)))

    def clear_history(self):
        self.chat_history = []
        self._system_prompt_additions = []
        logger.info("Chat history cleared")

    def get_history(self) -> List[Dict[str, Any]]:
        return list(self.chat_history)

    def set_history(self, history: List[Dict[str, Any]]):
        self.chat_history = list(history)
        logger.info("Chat history set to %d messages", len(history))

    def extract_params_from_history(self, tool_name: str, current_args: dict) -> dict:
        """
        Generic extraction for missing parameters using heuristic NLU over user messages
        and prior assistant tool calls.
        """
        if not self.chat_history or current_args is None:
            return current_args or {}

        # ensure func_map populated
        parsed_functions = jsonify_tools(self.tools) or []
        if not self.func_map:
            self.func_map = {f["name"]: f for f in parsed_functions}

        func_schema = self.func_map.get(tool_name)
        props = func_schema.get("parameters", {}).get("properties", {}) if func_schema else {}
        required = func_schema.get("parameters", {}).get("required", []) if func_schema else []

        updated = dict(current_args or {})
        # set of param names we might try to fill
        candidate_params = set(required or []) | set((current_args or {}).keys()) | set(props.keys())

        # find which are missing
        missing = [p for p in candidate_params if p not in updated or _is_missing_val(updated.get(p))]

        if not missing:
            return updated

        logger.debug("Looking for missing params %s in history", missing)

        # reverse history
        for msg in reversed(self.chat_history):
            role = msg.get("role")
            content = msg.get("content", "") or ""
            if not isinstance(content, str):
                content = str(content)

            # If assistant previously made a function/tool call, extract params from that JSON
            if role == "assistant" and isinstance(content, str):
                try:
                    cand = json.loads(content)
                    if isinstance(cand, dict) and cand.get("name") == tool_name:
                        params = cand.get("parameters", {}) or {}
                        for p in missing[:]:
                            if p in params and not _is_missing_val(params[p]):
                                updated[p] = params[p]
                                missing.remove(p)
                                logger.debug("Filled %s from previous assistant tool call", p)
                except Exception:
                    pass

            # For user messages, run generic entity extraction and try to map entities to params
            if role == "user":
                text = content.strip()
                if not text:
                    continue
                ents = _extract_entities_from_text(text)

                # map common types automatically
                for p in missing[:]:
                    pl = p.lower()
                    # date-like param names
                    if "date" in pl or "day" in pl:
                        if "date" in ents:
                            updated[p] = ents["date"]; missing.remove(p); logger.debug("Filled %s with date %s", p, ents["date"]); continue
                    # email
                    if "email" in pl and "emails" in ents:
                        updated[p] = ents["emails"][0]; missing.remove(p); logger.debug("Filled %s with email", p); continue
                    # phone
                    if ("phone" in pl or "mobile" in pl or "tel" in pl) and "phones" in ents:
                        updated[p] = ents["phones"][0]; missing.remove(p); logger.debug("Filled %s with phone", p); continue
                    # pnr-like
                    if "pnr" in pl and "pnr" in ents:
                        updated[p] = ents["pnr"]; missing.remove(p); logger.debug("Filled %s with pnr", p); continue

                # key:value direct matches
                if "key_values" in ents:
                    kv = ents["key_values"]
                    for p in missing[:]:
                        if p.lower() in kv:
                            updated[p] = kv[p.lower()]; missing.remove(p); logger.debug("Filled %s from key_values", p)

                # literal matches like "destination Chandigarh"
                for p in missing[:]:
                    pl = p.lower()
                    literal_match = re.search(r'\b' + re.escape(p) + r'\b\s*[:=]?\s*([A-Za-z0-9\s\-\,]+)', text, flags=re.IGNORECASE)
                    if literal_match:
                        v = literal_match.group(1).strip()
                        v = re.split(r'\b(on|for|tomorrow|next|at)\b', v, maxsplit=1, flags=re.IGNORECASE)[0].strip()
                        if v:
                            updated[p] = v
                            missing.remove(p)
                            logger.debug("Filled %s from literal match '%s'", p, v)
                            continue

                # fallback: quoted or capitalized tokens
                for p in missing[:]:
                    if "quoted" in ents and ents["quoted"]:
                        updated[p] = ents["quoted"][0]; missing.remove(p); logger.debug("Filled %s from quoted", p); continue
                    if "capitalized" in ents and ents["capitalized"]:
                        updated[p] = ents["capitalized"][0]; missing.remove(p); logger.debug("Filled %s from capitalized token", p); continue

            if not missing:
                break

        if updated != current_args:
            logger.info("extract_params_from_history updated: %s", list(updated.keys()))
        return updated

    def _generate_missing_param_prompt(self, tool_name: str, missing_params: List[str]) -> str:
        """Return a short, polite English prompt asking for missing parameters (internal keys filtered)."""
        if not missing_params:
            return "I need additional information to continue."

        filtered = _filter_missing_param_names(missing_params)
        if not filtered:
            return "I need additional information to continue."

        # try to get descriptions from schema if available
        func_schema = self.func_map.get(tool_name)
        props = func_schema.get("parameters", {}).get("properties", {}) if func_schema else {}

        def label(p: str) -> str:
            info = props.get(p, {}) if isinstance(props, dict) else {}
            desc = info.get("description") if isinstance(info, dict) else None
            if desc and isinstance(desc, str) and desc.strip():
                return desc.strip()
            return p.replace("_", " ").replace("-", " ").strip()

        labels = [label(p) for p in filtered]
        if len(labels) == 1:
            return f"Could you please provide {labels[0]}?"
        if len(labels) == 2:
            return f"Could you please provide {labels[0]} and {labels[1]}?"
        return f"Could you please provide the following information: {', '.join(labels[:-1])}, and {labels[-1]}?"

    def _build_messages_with_history(self, audio_b64: str, system_text: str, include_tools: bool = True) -> List[Dict[str, Any]]:
        """
        Build messages from system_text + chat_history. Append the audio user message only if not already present
        in the history (prevents duplicate input_audio entries).
        """
        messages = [{"role": "system", "content": system_text}]
        for msg in self.chat_history:
            if msg.get("role") != "system":
                messages.append(msg)

        # decide whether to append the audio as a user message
        append_audio = True
        for msg in reversed(self.chat_history):
            # if a user message contains an input_audio with same data, skip appending
            if msg.get("role") == "user":
                c = msg.get("content")
                if isinstance(c, list):
                    for item in c:
                        if isinstance(item, dict) and item.get("type") == "input_audio":
                            ia = item.get("input_audio", {})
                            if ia.get("data") == audio_b64:
                                append_audio = False
                                break
                # also check simple dict shape
                if isinstance(c, dict) and c.get("type") == "input_audio":
                    ia = c.get("input_audio", {})
                    if ia.get("data") == audio_b64:
                        append_audio = False
                if not append_audio:
                    break

        if append_audio:
            user_content = [{"type": "input_audio", "input_audio": {"data": audio_b64, "format": "wav"}}]
            messages.append({"role": "user", "content": user_content})
        return messages

    async def try_invoke_tool(self, name: str, args: Any = None, run_ctx: Any = None):
        """
        Invoke a local tool if present. If the tool's schema requires args that are missing,
        returns {'__missing_args__': [...]} (internal keys filtered out).
        """
        if not name:
            return None

        if isinstance(args, str):
            try:
                args = json.loads(args)
            except Exception:
                args = {}

        parsed_functions = jsonify_tools(self.tools) or []
        if not self.func_map:
            self.func_map = {f["name"]: f for f in parsed_functions}
        func_schema = self.func_map.get(name)
        required_by_schema = set((func_schema or {}).get("parameters", {}).get("required", []) or [])

        args = dict(args or {})
        placeholder_keys = [k for k, v in list(args.items()) if _is_missing_val(v)]
        for k in placeholder_keys:
            args.pop(k, None)

        # sanitize internal keys
        internal_keys = {"ctx", "_ctx", "_raw_args", "_llm_prompt", "ctx_prompt", "prompt", "session"}
        do_not_strip = set()
        # inspect tools to see if positional args must be preserved
        try:
            for t in (self.tools or []):
                tname = getattr(t, "name", None) or getattr(t, "__name__", None)
                if not tname and isinstance(t, dict) and t.get("function"):
                    tname = t["function"].get("name")
                if tname != name:
                    continue
                callable_obj = t if callable(t) and not inspect.isclass(t) else getattr(t, "function", None) if hasattr(t, "function") else None
                if callable_obj:
                    try:
                        sig = inspect.signature(callable_obj)
                        params = list(sig.parameters.values())
                        if params:
                            first = params[0]
                            if first.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD) and first.default is inspect._empty:
                                do_not_strip.add(first.name)
                    except Exception:
                        pass
                break
        except Exception:
            pass

        for k in list(internal_keys):
            if k in args and k not in required_by_schema and k not in do_not_strip:
                args.pop(k, None)

        # validate required params
        if func_schema:
            required = func_schema.get("parameters", {}).get("required", []) or []
            missing = []
            for k in required:
                if k not in args or _is_missing_val(args.get(k)):
                    missing.append(k)
            if missing:
                filtered_missing = _filter_missing_param_names(missing)
                logger.debug("Tool %s missing args %s -> filtered %s", name, missing, filtered_missing)
                return {"__missing_args__": filtered_missing}

        # locate and call the tool
        for t in (self.tools or []):
            tname = getattr(t, "name", None) or getattr(t, "__name__", None)
            if not tname and isinstance(t, dict) and t.get("function"):
                tname = t["function"].get("name")
            if tname != name:
                continue

            try:
                callable_obj = None
                if callable(t) and not inspect.isclass(t):
                    callable_obj = t
                elif hasattr(t, "function") and callable(getattr(t, "function")):
                    callable_obj = getattr(t, "function")
                elif isinstance(t, dict) and callable(t.get("function")):
                    callable_obj = t.get("function")

                if not callable_obj:
                    continue

                kwargs = dict(args or {})

                try:
                    sig = inspect.signature(callable_obj)
                    params = list(sig.parameters.values())
                except Exception:
                    sig = None
                    params = []

                positional_args = []
                if params:
                    first = params[0]
                    if first.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD):
                        first_name = first.name
                        if first_name in kwargs:
                            positional_args.append(kwargs.pop(first_name))
                        else:
                            if run_ctx is not None:
                                positional_args.append(run_ctx)
                            else:
                                rc = getattr(self, "current_run_ctx", None)
                                if rc is not None:
                                    positional_args.append(rc)
                                else:
                                    placeholder = SimpleNamespace(
                                        request_id=getattr(self, "last_request_id", None),
                                        language=getattr(self, "last_language", None),
                                        user_input=kwargs.get("user_input") or "",
                                        tools=self.tools,
                                    )
                                    positional_args.append(placeholder)

                for internal in ("_raw_args", "_llm_prompt", "ctx_prompt"):
                    kwargs.pop(internal, None)

                if inspect.iscoroutinefunction(callable_obj):
                    return await callable_obj(*positional_args, **kwargs)
                else:
                    res = callable_obj(*positional_args, **kwargs)
                    if inspect.isawaitable(res):
                        return await res
                    return res

            except TypeError as te:
                logger.exception("Invoking tool %s failed TypeError: %s", name, te)
                # return missing params if detectable
                func_schema = self.func_map.get(name)
                if func_schema:
                    req = func_schema.get("parameters", {}).get("required", [])
                    if req:
                        return {"__missing_args__": _filter_missing_param_names(list(req))}
                # try signature-based inspection
                try:
                    for t in (self.tools or []):
                        tname = getattr(t, "name", None) or getattr(t, "__name__", None)
                        if tname == name:
                            callable_obj = t if callable(t) else getattr(t, "function", None) if hasattr(t, "function") else None
                            break
                    if callable_obj:
                        sig = inspect.signature(callable_obj)
                        missing_params = []
                        for pname, p in sig.parameters.items():
                            if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD) and p.default is inspect._empty:
                                if pname not in args:
                                    missing_params.append(pname)
                        if missing_params:
                            return {"__missing_args__": _filter_missing_param_names(missing_params)}
                except Exception:
                    pass
                return {"__missing_args__": ["<unknown>"]}
            except Exception:
                logger.exception("Invoking tool %s failed", name)
                return {"error": f"tool {name} invocation failed"}

        logger.debug("Tool %s not found locally", name)
        return None

    async def _llm_call_with_tool_result_stream(self, fname: str, tool_result: Any, system_text: str, user_audio_placeholder: str, timeout: float):
        """Stream chunks from LLM to summarize tool result (generic system prompt)."""
        tool_content = tool_result if isinstance(tool_result, str) else json.dumps(tool_result, ensure_ascii=False)

        followup_system_prompt = (
            "You are a helpful assistant. You have received structured tool results from a backend call. "
            "Respond naturally in clear English, with a polite and professional tone. "
            "Do not output JSON or code. Summarize the tool result in 1-3 short sentences."
        )

        messages = [
            {"role": "system", "content": followup_system_prompt},
            {"role": "user", "content": user_audio_placeholder},
            {"role": "tool", "name": fname, "content": tool_content},
        ]

        payload = {"model": "self-hosted", "stream": True, "messages": messages}
        headers = {"Content-Type": "application/json"}

        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream("POST", self.url, json=payload, headers=headers) as resp:
                resp.raise_for_status()
                last_parsed = None
                async for raw_line in resp.aiter_lines():
                    if not raw_line:
                        continue
                    line = raw_line.strip()
                    json_data = line[6:].strip() if line.startswith("data: ") else line
                    if json_data == "[DONE]":
                        break
                    try:
                        obj = json.loads(json_data)
                        last_parsed = obj
                    except Exception:
                        continue

                    choice = (obj.get("choices") or [{}])[0]
                    delta = choice.get("delta", {}) or {}
                    content = delta.get("content")
                    if content:
                        yield content
                        continue

                if last_parsed:
                    choices = last_parsed.get("choices") or []
                    if choices:
                        first = choices[0]
                        msg = first.get("message") or {}
                        text = msg.get("content") or first.get("text")
                        if text:
                            yield text
                            return
                    fallback_text = last_parsed.get("transcription") or last_parsed.get("text")
                    if fallback_text:
                        yield fallback_text
                        return

    async def _llm_call_with_tool_result(self, fname: str, tool_result: Any, system_text: str, user_audio_placeholder: str, timeout: float):
        acc = []
        try:
            async for chunk in self._llm_call_with_tool_result_stream(fname, tool_result, system_text, user_audio_placeholder, timeout):
                acc.append(chunk)
        except Exception:
            try:
                tool_content = tool_result if isinstance(tool_result, str) else json.dumps(tool_result, ensure_ascii=False)
                followup_system_prompt = (
                    "You are a helpful assistant. You have received structured tool results from a backend call. "
                    "Respond naturally in clear English. Do not output JSON or code. Summarize the tool result in 1-3 short sentences."
                )
                messages = [
                    {"role": "system", "content": followup_system_prompt},
                    {"role": "user", "content": user_audio_placeholder},
                    {"role": "tool", "name": fname, "content": tool_content},
                ]
                payload = {"model": "self-hosted", "stream": False, "messages": messages}
                async with httpx.AsyncClient(timeout=timeout) as client:
                    r = await client.post(self.url, json=payload, headers={"Content-Type": "application/json"})
                    r.raise_for_status()
                    parsed = r.json()
                choices = parsed.get("choices") or []
                if choices:
                    first = choices[0]
                    msg = first.get("message") or {}
                    return msg.get("content") or first.get("text") or None
                return None
            except Exception:
                logger.exception("Fallback LLM call failed")
                return None
        return "".join(acc) if acc else None

    async def _execute_tool_and_summarize(
        self,
        fname: str,
        fargs: dict,
        system_text: str,
        run_ctx: Any,
        timeout: float
    ) -> Tuple[Any, str]:
        """
        Execute tool, store history, and return (tool_result, assistant_text_or_prompt).
        If tool returns {"__missing_args__": [...]}, assistant_text_or_prompt is the user prompt asking for them.
        Otherwise assistant_text_or_prompt is the LLM-produced natural summary of the tool result.
        """
        # Ensure history extraction done
        fargs = self.extract_params_from_history(fname, fargs or {})

        # Invoke tool
        tool_result = await self.try_invoke_tool(fname, fargs, run_ctx=run_ctx)

        # record tool call in history
        try:
            self.add_to_history("assistant", json.dumps({"name": fname, "parameters": fargs}))
        except Exception:
            self.add_to_history("assistant", str({"name": fname, "parameters": fargs}))

        # record tool result
        try:
            tr_text = tool_result if isinstance(tool_result, str) else json.dumps(tool_result, ensure_ascii=False)
            self.add_to_history("tool", tr_text, name=fname)
            _add_system_prompt_addition(self, f"ToolResult ({fname}): {tr_text}")
        except Exception:
            try:
                self.add_to_history("tool", str(tool_result), name=fname)
            except Exception:
                pass

        # missing args => return a prompt
        if isinstance(tool_result, dict) and tool_result.get("__missing_args__"):
            missing = tool_result.get("__missing_args__") or []
            missing = [m for m in missing if m and m not in {"ctx", "_ctx", "_raw_args", "_llm_prompt", "ctx_prompt", "prompt"}]
            prompt = self._generate_missing_param_prompt(fname, missing)
            return tool_result, prompt

        # otherwise summarize using LLM
        assistant_after_tool = ""
        try:
            async for chunk in self._llm_call_with_tool_result_stream(
                fname, tool_result, system_text, "[user audio input]", timeout
            ):
                assistant_after_tool += chunk
        except Exception:
            assistant_after_tool = await self._llm_call_with_tool_result(
                fname, tool_result, system_text, "[user audio input]", timeout
            ) or ""

        if assistant_after_tool:
            try:
                _add_system_prompt_addition(self, f"Assistant: {assistant_after_tool}")
            except Exception:
                pass

        return tool_result, assistant_after_tool

    async def _recognize_impl(self, buffer: rtc.AudioFrame, **kwargs: Any) -> SpeechEvent:
        language = kwargs.get("language") or "en"
        if not isinstance(language, str) or not language:
            language = "en"
        request_id = kwargs.get("request_id") or str(uuid.uuid4())

        run_ctx = SimpleNamespace(request_id=request_id, language=language, session=None, user_input_summary=None)
        self.current_run_ctx = run_ctx
        self.last_request_id = request_id
        self.last_language = language

        try:
            pcm = bytes(buffer.data)
            wav_io = BytesIO()
            with wave.open(wav_io, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                wf.writeframes(pcm)
            wav_io.seek(0)
            wav_bytes = wav_io.read()
            audio_b64 = base64.b64encode(wav_bytes).decode("ascii")

            # --- NEW: append the base64 audio as a user message in history ---
            # This matches the example conversation shape:
            # {"role":"user","content":[{"type":"text","text":"Transcribe this:"},{"type":"input_audio","input_audio":{"data": audio_b64, "format":"wav"}}]}
            try:
                user_msg = [
                    {"type": "text", "text": "Transcribe this:"},
                    {"type": "input_audio", "input_audio": {"data": audio_b64, "format": "wav"}}
                ]
                self.add_to_history("user", user_msg)
            except Exception:
                logger.exception("Failed to append audio to history")

            parsed_functions = jsonify_tools(self.tools) or []
            self.func_map = {f["name"]: f for f in parsed_functions}

            system_text = self._build_system_prompt().strip()
            if parsed_functions:
                fn_header = (
                    "\n\nGiven the following functions, respond with a JSON function call "
                    "in the format {\"name\": function_name, \"parameters\": {...}} when appropriate.\n\n"
                )
                fn_blocks = []
                for f in parsed_functions:
                    block = {"type": "function", "function": f}
                    fn_blocks.append(json.dumps(block, indent=4, ensure_ascii=False))
                system_text = system_text + fn_header + ("\n\n".join(fn_blocks))
                system_text += "\n\n<|audio|>"

            messages = self._build_messages_with_history(audio_b64, system_text)

            payload = {"model": "self-hosted", "stream": True, "messages": messages}

            accumulated = ""
            timeout = kwargs.get("timeout", 60.0)
            current_func_name = None
            func_args_buf = ""
            last_parsed = None

            async with httpx.AsyncClient(timeout=timeout) as client:
                async with client.stream("POST", self.url, json=payload, headers={"Content-Type": "application/json"}) as resp:
                    resp.raise_for_status()
                    async for raw_line in resp.aiter_lines():
                        if not raw_line:
                            continue
                        line = raw_line.strip()
                        json_data = line[6:].strip() if line.startswith("data: ") else line
                        if json_data == "[DONE]":
                            break

                        try:
                            obj = json.loads(json_data)
                            last_parsed = obj
                        except Exception:
                            continue

                        choice = (obj.get("choices") or [{}])[0]
                        delta = choice.get("delta", {}) or {}
                        # safe function-call detection
                        funccall = delta.get("function_call") or delta.get("tool_call") or (delta.get("tool_calls") or [None])[0]
                        content = delta.get("content")
                        if content:
                            if current_func_name:
                                func_args_buf += content
                            else:
                                accumulated += content
                                maybe_obj, js_start, js_end = extract_first_json_object(accumulated)
                                if maybe_obj:
                                    func_obj = maybe_obj.get("function_call") or maybe_obj.get("function") or maybe_obj
                                    fname = func_obj.get("name")
                                    fargs = func_obj.get("arguments") or func_obj.get("parameters") or {}
                                    if isinstance(fargs, str):
                                        try:
                                            fargs = json.loads(fargs)
                                        except Exception:
                                            fargs = {"_raw_args": fargs}

                                    if fname:
                                        # remove the JSON chunk from accumulated so natural text remains
                                        if js_start != -1:
                                            accumulated = accumulated[:js_start] + (accumulated[js_end:] if js_end != -1 else "")

                                        # extract params from history to auto-fill missing ones
                                        fargs = self.extract_params_from_history(fname, fargs)

                                        func_schema = self.func_map.get(fname)
                                        schema_missing = []
                                        if func_schema:
                                            required = func_schema.get("parameters", {}).get("required", []) or []
                                            for k in required:
                                                if k not in fargs or _is_missing_val(fargs.get(k)):
                                                    schema_missing.append(k)

                                        if schema_missing:
                                            prompt = self._generate_missing_param_prompt(fname, schema_missing)
                                            accumulated += prompt
                                        else:
                                            # unified tool execution + summarization
                                            tool_result, assistant_after_tool = await self._execute_tool_and_summarize(
                                                fname, fargs, system_text, run_ctx, timeout
                                            )

                                            if isinstance(tool_result, dict) and tool_result.get("__missing_args__"):
                                                # assistant_after_tool is a prompt in this case
                                                accumulated += assistant_after_tool
                                            else:
                                                if assistant_after_tool:
                                                    accumulated += assistant_after_tool

                        # handle direct tool_calls shapes
                        tool_calls = delta.get("tool_calls") or delta.get("tool_call")
                        if tool_calls:
                            tc = tool_calls[0] if isinstance(tool_calls, list) else tool_calls
                            func_obj = tc.get("function") if isinstance(tc, dict) and tc.get("function") else tc if isinstance(tc, dict) else None
                            if func_obj:
                                fname = func_obj.get("name")
                                fargs = func_obj.get("arguments") or func_obj.get("args") or {}
                                if isinstance(fargs, str):
                                    try:
                                        fargs = json.loads(fargs)
                                    except Exception:
                                        fargs = {"_raw_args": fargs}

                                fargs = self.extract_params_from_history(fname, fargs)
                                tool_result, assistant_after_tool = await self._execute_tool_and_summarize(
                                    fname, fargs, system_text, run_ctx, timeout
                                )

                                if isinstance(tool_result, dict) and tool_result.get("__missing_args__"):
                                    accumulated += assistant_after_tool
                                else:
                                    if assistant_after_tool:
                                        accumulated += assistant_after_tool
                                continue

                        # handle funccall shapes from delta
                        if funccall:
                            fname = None
                            args_part = {}
                            if isinstance(funccall, dict):
                                fname = funccall.get("name")
                                args_part = funccall.get("arguments") or funccall.get("args") or {}
                                if isinstance(args_part, str):
                                    try:
                                        args_part = json.loads(args_part)
                                    except Exception:
                                        args_part = {"_raw_args": args_part}
                            if fname:
                                args_part = self.extract_params_from_history(fname, args_part)
                                tool_result, assistant_after_tool = await self._execute_tool_and_summarize(
                                    fname, args_part, system_text, run_ctx, timeout
                                )

                                if isinstance(tool_result, dict) and tool_result.get("__missing_args__"):
                                    accumulated += assistant_after_tool
                                else:
                                    if assistant_after_tool:
                                        accumulated += assistant_after_tool
                                current_func_name = None
                                func_args_buf = ""
                            else:
                                current_func_name = fname
                                if isinstance(args_part, str):
                                    func_args_buf += args_part
                            continue

                        # collecting streaming function args
                        if current_func_name and func_args_buf:
                            try:
                                parsed_args = json.loads(func_args_buf)
                                parsed_args = self.extract_params_from_history(current_func_name, parsed_args)
                                tool_result, assistant_after_tool = await self._execute_tool_and_summarize(
                                    current_func_name, parsed_args, system_text, run_ctx, timeout
                                )

                                if isinstance(tool_result, dict) and tool_result.get("__missing_args__"):
                                    accumulated += assistant_after_tool
                                else:
                                    if assistant_after_tool:
                                        accumulated += assistant_after_tool

                                current_func_name = None
                                func_args_buf = ""
                            except Exception:
                                pass

            # end streaming for-loop

            if not accumulated and last_parsed:
                parsed = last_parsed
                choices = parsed.get("choices") or []
                if choices:
                    first = choices[0]
                    msg = first.get("message") or {}
                    accumulated = msg.get("content", "") or first.get("text", "") or accumulated
                    func = msg.get("function_call") or first.get("function_call")
                    if func:
                        fname = func.get("name")
                        args = func.get("arguments") or {}
                        if isinstance(args, str):
                            try:
                                args = json.loads(args)
                            except Exception:
                                args = {"_raw_args": args}

                        args = self.extract_params_from_history(fname, args)
                        tool_result, assistant_after_tool = await self._execute_tool_and_summarize(
                            fname, args, system_text, run_ctx, timeout
                        )

                        if isinstance(tool_result, dict) and tool_result.get("__missing_args__"):
                            accumulated += assistant_after_tool
                        else:
                            if assistant_after_tool:
                                accumulated += assistant_after_tool
                else:
                    accumulated = parsed.get("transcription") or parsed.get("text") or accumulated

            final_text = (accumulated or "").strip()
            if not final_text:
                final_text = "[inaudible]"

            # store final assistant response in history and system additions (deduped)
            try:
                safe_final = strip_json_objects(final_text).strip()
                if safe_final:
                    self.add_to_history("assistant", safe_final)
                    _add_system_prompt_addition(self, f"Assistant: {safe_final}")
            except Exception:
                pass

            event = SpeechEvent(type=SpeechEventType.FINAL_TRANSCRIPT, alternatives=[SpeechData(language=language, text=final_text)])
            setattr(event, "language", language)
            setattr(event, "request_id", request_id)
            logger.debug("Returning SpeechEvent request_id=%s len=%d", request_id, len(final_text))
            return event

        except Exception as exc:
            logger.exception("Unhandled error inside _recognize_impl: %s", exc)
            err_text = f"[stt_error: {type(exc).__name__}: {str(exc)}]"
            evt = SpeechEvent(type=SpeechEventType.FINAL_TRANSCRIPT, alternatives=[SpeechData(language=language, text=err_text)])
            setattr(evt, "language", language)
            setattr(evt, "request_id", request_id)
            return evt
