"""
indigo_bot/utils.py

Merged utilities (old + new), improved to accept multiple log_payload shapes:
- dump_logs, convert_simple_transcript_to_detailed
- dump_stt_metrics, dump_llm_metrics, dump_tts_metrics, dump_complete_turn_metrics
- format_transcript, format_usage_summary
- small helpers and in-memory counters/mappings used by agent code:
    map_speech_to_session, increment_session_turn, get_all_counts, get_tool_counts_by_turn

This module is defensive: handles missing LOGGER_URL, accepts both dict & object shapes
for usage summaries, and has a dry-run mode for dump_logs. It now also understands
the alternate payload shapes produced by your entrypoint (e.g. keys like 'room_name',
'model_metrics', 'turn_metrics').
"""

import os
import json
import uuid
import requests
from datetime import datetime
from typing import Any, Dict, List, Optional, Union

# logging setup (consistent with other indigo_bot modules)
import logging
logger = logging.getLogger(__name__)
if not logger.handlers:
    h = logging.StreamHandler()
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logger.addHandler(h)
logger.setLevel(logging.INFO)

# dotenv (optional)
try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

API_URL = os.getenv("LOGGER_URL", "")  # may be None; dump_logs supports dry_run

# -------------------------------
# Internal helpers
# -------------------------------
def _round_number(val: float, ndigits: int = 3) -> float:
    try:
        return round(float(val), ndigits)
    except Exception:
        return val

def _sanitize(obj: Any) -> Any:
    """
    Recursively sanitize payload:
      - round floats to 3 decimals
      - drop None values
      - remove empty dicts
    """
    if isinstance(obj, dict):
        new_d: Dict[str, Any] = {}
        for k, v in obj.items():
            if v is None:
                continue
            sv = _sanitize(v)
            # skip empty dicts to avoid sending noise
            if isinstance(sv, dict) and not sv:
                continue
            new_d[k] = sv
        return new_d
    if isinstance(obj, list):
        return [_sanitize(v) for v in obj]
    if isinstance(obj, float):
        return _round_number(obj)
    return obj

# -------------------------------
# In-memory mappings & counters
# -------------------------------
_speech_to_session_map: Dict[str, str] = {}
_session_turn_counts: Dict[str, int] = {}
_tool_counts_by_turn: Dict[str, Dict[str, int]] = {}  # session_id -> { turn_number: count }

def map_speech_to_session(speech_id: str, session_id: str) -> None:
    _speech_to_session_map[speech_id] = session_id
    logger.debug("map_speech_to_session: %s -> %s", speech_id, session_id)

def increment_session_turn(session_id: str) -> None:
    _session_turn_counts[session_id] = _session_turn_counts.get(session_id, 0) + 1
    logger.debug("increment_session_turn: %s -> %d", session_id, _session_turn_counts[session_id])

async def get_all_counts() -> dict:
    return {
        "per_session_by_turn": {
            sid: {} for sid in _session_turn_counts.keys()
        },
        "session_turn_counts": _session_turn_counts.copy()
    }

async def get_tool_counts_by_turn(session_id: str) -> dict:
    return _tool_counts_by_turn.get(session_id, {})

def _register_tool_call_for_turn(session_id: str, turn_number: int, tool_name: str) -> None:
    if session_id not in _tool_counts_by_turn:
        _tool_counts_by_turn[session_id] = {}
    key = str(turn_number)
    _tool_counts_by_turn[session_id][key] = _tool_counts_by_turn[session_id].get(key, 0) + 1
    logger.debug("Registered tool call: %s turn %s -> %s", session_id, key, _tool_counts_by_turn[session_id][key])

# -------------------------------
# Transcript conversion & dump
# -------------------------------
def convert_simple_transcript_to_detailed(
    transcript_simple: List[dict],
    model_metrics_in: Optional[dict] = None,
    turn_metrics: Optional[dict] = None
) -> List[dict]:
    if model_metrics_in is None:
        model_metrics_in = {}
    if turn_metrics is None:
        turn_metrics = {}

    detailed: List[dict] = []

    # Build a map of provided turn_metrics by integer turn_number
    turn_metrics_map: Dict[int, dict] = {}
    if isinstance(turn_metrics, dict) and "turns" in turn_metrics:
        for turn_data in turn_metrics.get("turns", []):
            try:
                tn = int(turn_data.get("turn_number"))
                turn_metrics_map[tn] = turn_data
            except Exception:
                continue

    avg_stt_time = model_metrics_in.get('performance', {}).get('average_stt_time', 0.919)
    avg_llm_time = model_metrics_in.get('performance', {}).get('average_llm_time', 0.485)
    avg_tts_time = model_metrics_in.get('performance', {}).get('average_tts_time', 1.878)

    for idx, pair in enumerate(transcript_simple, start=1):
        pair = pair if isinstance(pair, dict) else {}
        user_text = (pair.get("user") or "").strip()
        assistant_text = (pair.get("assistant") or "").strip()

        turn_data = None
        for offset in (0, 1, -1, 2, -2):
            check_turn = idx + offset
            if check_turn in turn_metrics_map:
                turn_data = turn_metrics_map[check_turn]
                break

        tool_calls = []
        if turn_data and isinstance(turn_data, dict):
            tool_calls = turn_data.get("tool_calls", []) or []

        if turn_data:
            def _safe_float(obj, *path, default=0.0):
                try:
                    v = obj
                    for p in path:
                        v = v.get(p, {})
                    return float(v) if v != {} else default
                except Exception:
                    return default

            stt_duration = _safe_float(turn_data, 'stt', 'duration', default=0.0)
            stt_audio_duration = _safe_float(turn_data, 'stt', 'audio_duration', default=0.0)

            llm_duration = _safe_float(turn_data, 'llm', 'duration', default=0.0)
            ttft = _safe_float(turn_data, 'llm', 'ttft', default=0.0)
            prompt_tokens = int(turn_data.get('llm', {}).get('prompt_tokens', 0))
            completion_tokens = int(turn_data.get('llm', {}).get('completion_tokens', 0))
            total_tokens = int(turn_data.get('llm', {}).get('total_tokens', prompt_tokens + completion_tokens))
            tokens_per_second = float(turn_data.get('llm', {}).get('tokens_per_second', 0.0))

            tts_duration = _safe_float(turn_data, 'tts', 'duration', default=0.0)
            tts_audio_duration = _safe_float(turn_data, 'tts', 'audio_duration', default=0.0)
            ttfb = _safe_float(turn_data, 'tts', 'ttfb', default=0.0)
            tts_characters = int(turn_data.get('tts', {}).get('characters_count', 0))

            eou_end_delay = _safe_float(turn_data, 'eou', 'end_of_utterance_delay', default=0.0)
            eou_transcription_delay = _safe_float(turn_data, 'eou', 'transcription_delay', default=0.0)
            eou_turn_completed_delay = _safe_float(turn_data.get('eou', {}), 'on_user_turn_completed_delay', default=0.0) if isinstance(turn_data.get('eou', {}), dict) else 0.0

            total_latency = float(turn_data.get('total_latency', stt_duration + llm_duration + tts_duration))

            speech_id = turn_data.get('speech_id', pair.get('speech_id', str(uuid.uuid4())))
        else:
            words_user = len(user_text.split()) if user_text else 0
            words_assistant = len(assistant_text.split()) if assistant_text else 0
            chars_assistant = len(assistant_text) if assistant_text else 0

            stt_audio_duration = float(round(words_user / 2.5, 3)) if words_user > 0 else 0.0
            stt_duration = float(round(avg_stt_time if words_user > 0 else 0.0, 3))

            prompt_tokens = int(max(0, round(words_user * 1.3)))
            completion_tokens = int(max(0, round(words_assistant * 1.3)))
            total_tokens = prompt_tokens + completion_tokens

            llm_duration = float(round(avg_llm_time if total_tokens > 0 else 0.0, 3))
            ttft = float(round(max(0.01, llm_duration * 0.08), 3))
            tokens_per_second = float(round(total_tokens / llm_duration if llm_duration > 0 else 0.0, 3))

            tts_characters = chars_assistant
            tts_audio_duration = float(round(tts_characters / 15.0 if tts_characters > 0 else 0.0, 3))
            tts_duration = float(round(avg_tts_time if tts_characters > 0 else 0.0, 3))
            ttfb = float(round(max(0.02, 0.05 + completion_tokens * 0.001), 3))

            eou_end_delay = float(round(max(0.0, stt_audio_duration - stt_duration), 3))
            eou_transcription_delay = float(round(stt_duration, 3))
            eou_turn_completed_delay = 0.0

            total_latency = float(round(stt_duration + llm_duration + tts_duration, 3))
            speech_id = str(uuid.uuid4())

        turn_duration = float(round((stt_audio_duration if 'stt_audio_duration' in locals() else 0.0) + llm_duration + (tts_audio_duration if 'tts_audio_duration' in locals() else 0.0), 3))

        turn = {
            "turn_number": str(idx),
            "speech_id": speech_id,
            "timestamp": pair.get("timestamp", datetime.utcnow().isoformat() + "Z"),
            "user_input": {
                "text": user_text,
                "stt_duration": float(stt_duration),
                "stt_audio_duration": float(stt_audio_duration),
                "stt_transcription": pair.get("stt_transcription", user_text)
            },
            "llm_processing": {
                "response": pair.get("llm_response", pair.get("assistant_response", assistant_text)),
                "ttft": float(ttft),
                "duration": float(llm_duration),
                "prompt_tokens": int(prompt_tokens),
                "completion_tokens": int(completion_tokens),
                "prompt_cached_tokens": int(pair.get("prompt_cached_tokens", 0)),
                "total_tokens": int(total_tokens),
                "tokens_per_second": float(tokens_per_second)
            },
            "tts_output": {
                "synthesized_text": pair.get("tts_synthesized_text", assistant_text),
                "ttfb": float(ttfb),
                "duration": float(tts_duration),
                "audio_duration": float(tts_audio_duration) if 'tts_audio_duration' in locals() else 0.0,
                "characters_count": int(tts_characters)
            },
            "eou_metrics": {
                "end_of_utterance_delay": float(eou_end_delay),
                "transcription_delay": float(eou_transcription_delay),
                "turn_completed_delay": float(eou_turn_completed_delay)
            },
            "performance": {
                "total_latency": float(total_latency),
                "turn_duration": float(turn_duration)
            },
            "tool_calls": tool_calls,
            "has_real_metrics": turn_data is not None
        }

        if isinstance(pair, dict):
            for key in ("user_input", "llm_processing", "tts_output", "eou_metrics", "performance"):
                if key in pair and isinstance(pair[key], dict):
                    turn[key].update(pair[key])

        detailed.append(turn)

    return detailed


def format_transcript(transcript: dict) -> List[dict]:
    items = transcript.get("items", []) if isinstance(transcript, dict) else []
    temp: Dict[str, str] = {}
    conversation: List[Dict[str, str]] = []

    for item in items:
        if item.get("type") != "message":
            continue

        role = item.get("role")
        content = " ".join(item.get("content", [])).strip() if isinstance(item.get("content", []), list) else str(item.get("content", "")).strip()
        if not content:
            continue

        if role == "user":
            temp = {"user": content}
        elif role == "assistant" and "user" in temp:
            if content and content.strip():
                temp["assistant"] = content
                conversation.append(temp)
            temp = {}

    if "user" in temp and temp["user"]:
        temp["assistant"] = "[No response recorded]"
        conversation.append(temp)

    return conversation

def _summary_attr_or_key(summary: Any, key: str, default: Any = 0):
    if summary is None:
        return default
    try:
        if hasattr(summary, key):
            return getattr(summary, key)
        if isinstance(summary, dict) and key in summary:
            return summary[key]
    except Exception:
        pass
    return default

def format_usage_summary(summary: Any, averages_summary: Any) -> dict:
    prompt_tokens = _summary_attr_or_key(summary, "llm_prompt_tokens", 0)
    completion_tokens = _summary_attr_or_key(summary, "llm_completion_tokens", 0)
    stt_audio_duration = _summary_attr_or_key(summary, "stt_audio_duration", 0.0)
    tts_audio_duration = _summary_attr_or_key(summary, "tts_audio_duration", 0.0)
    tts_characters_count = _summary_attr_or_key(summary, "tts_characters_count", 0)

    avg_llm = averages_summary.get("avg_llm_duration", 0) if isinstance(averages_summary, dict) else _summary_attr_or_key(averages_summary, "avg_llm_duration", 0)
    avg_stt = averages_summary.get("avg_stt_duration", 0) if isinstance(averages_summary, dict) else _summary_attr_or_key(averages_summary, "avg_stt_duration", 0)
    avg_tts = averages_summary.get("avg_tts_duration", 0) if isinstance(averages_summary, dict) else _summary_attr_or_key(averages_summary, "avg_tts_duration", 0)

    return {
        "performance": {
            "average_tts_time": round(avg_tts or 0, 3),
            "average_llm_time": round(avg_llm or 0, 3),
            "average_stt_time": round(avg_stt or 0, 3),
            "total_session_duration": round((stt_audio_duration or 0) + (tts_audio_duration or 0), 3)
        },
        "token_usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
            "tokens_per_request": round((prompt_tokens + completion_tokens) / max(completion_tokens, 1), 2) if completion_tokens > 0 else 0
        },
        "audio_processing": {
            "stt_audio_duration": round(stt_audio_duration, 3),
            "tts_audio_duration": round(tts_audio_duration, 3),
            "total_audio_processed": round((stt_audio_duration or 0) + (tts_audio_duration or 0), 3),
            "tts_characters_count": tts_characters_count,
            "characters_per_second": round(tts_characters_count / max((tts_audio_duration or 0.1), 0.1), 2) if (tts_audio_duration or 0) > 0 else 0
        },
        "efficiency": {
            "stt_efficiency": round((stt_audio_duration or 0) / max((avg_stt or 0.1), 0.1), 2) if (avg_stt or 0) > 0 else 0,
            "llm_efficiency": round((completion_tokens or 0) / max((avg_llm or 0.1), 0.1), 2) if (avg_llm or 0) > 0 else 0,
            "tts_efficiency": round((tts_characters_count or 0) / max((avg_tts or 0.1), 0.1), 2) if (avg_tts or 0) > 0 else 0
        },
        "cost_estimation": {
            "input_cost_per_1k": 0.0015,
            "output_cost_per_1k": 0.006,
            "estimated_input_cost": round((prompt_tokens or 0) * 0.0015 / 1000, 4),
            "estimated_output_cost": round((completion_tokens or 0) * 0.006 / 1000, 4),
            "total_estimated_cost": round(((prompt_tokens or 0) * 0.0015 + (completion_tokens or 0) * 0.006) / 1000, 4)
        }
    }

# -------------------------------
# Improved dump_logs (accepts multiple payload shapes)
# -------------------------------
def dump_logs(log_payload: dict, dry_run: bool = False) -> Union[str, dict]:
    """
    Build payload and POST to LOGGER_URL. If dry_run=True, return sanitized payload instead of posting.
    Accepts multiple shapes:
      - New refactor shape: { "metaMap": {...}, "modelMetrics": {...}, "transcript": [...] }
      - Your entrypoint shape: { "room_name": "...", "model_metrics": {"usage_summary":..., "averages_summary":...}, "turn_metrics": {"turns":[...]} }
      - Older shape variations
    Returns:
      - "True" on success (HTTP 200/201),
      - "False - ..." string on error,
      - sanitized payload dict when dry_run or LOGGER_URL not configured.
    """
    url = API_URL
    logger.debug("dump_logs() called. LOGGER_URL configured=%s", bool(url))
    if not url:
        logger.warning("LOGGER_URL not configured. dump_logs will run in dry mode.")
        if not dry_run:
            # keep backward behaviour if someone calls without dry_run
            return "False - No LOGGER_URL configured"
        # else proceed to build and return sanitized payload

    # Normalize meta map: accept metaMap or top-level keys
    meta_map = {}
    if isinstance(log_payload.get("metaMap"), dict):
        meta_map = log_payload.get("metaMap", {})
    else:
        # fallback to top-level fields often used by run.py
        meta_map = {
            "room_name": log_payload.get("room_name", "") or log_payload.get("room", ""),
            "timestamp": log_payload.get("timestamp", "") or log_payload.get("ts", ""),
            "pid": log_payload.get("pid", ""),
            "job_id": log_payload.get("job_id", ""),
            "mobile_number": log_payload.get("mobile_number", "") or log_payload.get("phone_no", "") or (log_payload.get("model_metrics", {}) or {}).get("mobile_number", "") ,
            "start_time": log_payload.get("start_time", "") or (log_payload.get("model_metrics", {}) or {}).get("start_time", ""),
            "end_time": log_payload.get("end_time", "") or (log_payload.get("model_metrics", {}) or {}).get("end_time", "")
        }

    # Normalize model metrics: accept modelMetrics or model_metrics or a wrapper with usage_summary
    model_metrics_in = {}
    if isinstance(log_payload.get("modelMetrics"), dict):
        model_metrics_in = log_payload.get("modelMetrics", {})
    elif isinstance(log_payload.get("model_metrics"), dict):
        model_metrics_in = log_payload.get("model_metrics", {})
    else:
        # Some callers pass {"model_metrics":{"usage_summary":..., "averages_summary":...}}
        model_metrics_in = log_payload.get("model_metrics") or log_payload.get("modelMetrics") or {}

    # If model_metrics_in contains usage_summary & averages_summary, convert to numeric form
    if isinstance(model_metrics_in, dict) and ("usage_summary" in model_metrics_in or "usageSummary" in model_metrics_in):
        usage = model_metrics_in.get("usage_summary") or model_metrics_in.get("usageSummary") or model_metrics_in.get("usage", {})
        averages = model_metrics_in.get("averages_summary") or model_metrics_in.get("averagesSummary") or model_metrics_in.get("averages", {})
        try:
            formatted = format_usage_summary(usage, averages)
            # formatted contains nested 'performance','token_usage' etc. Convert to expected flat modelMetrics totals:
            model_metrics_in = {
                "total_turns": int(model_metrics_in.get("total_turns", formatted.get("token_usage", {}).get("total_tokens", 0) and 0) or log_payload.get("total_turns", 0)),
                "pending_turns": int(model_metrics_in.get("pending_turns", 0)),
                "successful_api_logs": int(model_metrics_in.get("successful_api_logs", 0)),
                "total_stt_duration": float(formatted.get("audio_processing", {}).get("stt_audio_duration", 0.0)),
                "total_llm_duration": float(formatted.get("performance", {}).get("average_llm_time", 0.0)) * (int(model_metrics_in.get("total_turns", 0)) or 1) if formatted.get("performance", {}).get("average_llm_time") else formatted.get("performance", {}).get("average_llm_time", 0.0),
                "total_tts_duration": float(formatted.get("audio_processing", {}).get("tts_audio_duration", 0.0)),
                "total_latency": float(formatted.get("performance", {}).get("total_session_duration", 0.0)),
                "total_prompt_tokens": int(formatted.get("token_usage", {}).get("prompt_tokens", 0)),
                "total_completion_tokens": int(formatted.get("token_usage", {}).get("completion_tokens", 0)),
                "total_tts_characters": int(formatted.get("audio_processing", {}).get("tts_characters_count", 0))
            }
        except Exception:
            # If conversion fails, leave the dict as-is and allow fallback aggregations below
            pass

    # Normalize turn metrics (refactor uses "turn_metrics")
    turn_metrics = log_payload.get("turn_metrics") or log_payload.get("turnMetrics") or log_payload.get("turns") or log_payload.get("turns_list") or log_payload.get("turns", {})

    # Normalize transcript: either 'transcript' or 'transcripts' or use turn_metrics['turns'] if present
    transcript_in = log_payload.get("transcript") if "transcript" in log_payload else log_payload.get("transcripts", None)
    if transcript_in is None:
        # attempt to pull transcript from turn_metrics structure
        if isinstance(turn_metrics, dict) and "turns" in turn_metrics and isinstance(turn_metrics["turns"], list):
            transcript_in = turn_metrics["turns"]
        else:
            transcript_in = []

    transcript_detailed: List[dict] = []
    if isinstance(transcript_in, list) and transcript_in:
        first = transcript_in[0]
        if isinstance(first, dict) and (("user" in first) or ("assistant" in first)) and not ("turn_number" in first or "user_input" in first):
            logger.debug("Detected simple transcript format — converting to detailed turns.")
            transcript_detailed = convert_simple_transcript_to_detailed(transcript_in, model_metrics_in or {}, turn_metrics or {})
        else:
            # if items look like complete turn dicts (already detailed), pass through
            transcript_detailed = transcript_in
    else:
        transcript_detailed = []

    # compute aggregates across turns (if model_metrics_in doesn't already contain totals)
    agg = {
        "total_turns": len(transcript_detailed),
        "pending_turns": int((model_metrics_in or {}).get("pending_turns", 0)),
        "successful_api_logs": int((model_metrics_in or {}).get("successful_api_logs", 0)),
        "total_stt_duration": 0.0,
        "total_llm_duration": 0.0,
        "total_tts_duration": 0.0,
        "total_latency": 0.0,
        "total_prompt_tokens": 0,
        "total_completion_tokens": 0,
        "total_tts_characters": 0
    }

    for turn in transcript_detailed:
        try:
            stt_d = float(turn.get("user_input", {}).get("stt_duration", 0.0))
        except Exception:
            stt_d = 0.0
        try:
            llm_d = float(turn.get("llm_processing", {}).get("duration", 0.0))
        except Exception:
            llm_d = 0.0
        try:
            tts_d = float(turn.get("tts_output", {}).get("duration", 0.0))
        except Exception:
            tts_d = 0.0

        prompt_t = int(turn.get("llm_processing", {}).get("prompt_tokens", 0))
        completion_t = int(turn.get("llm_processing", {}).get("completion_tokens", 0))
        tts_chars = int(turn.get("tts_output", {}).get("characters_count", 0))

        agg["total_stt_duration"] += stt_d
        agg["total_llm_duration"] += llm_d
        agg["total_tts_duration"] += tts_d
        agg["total_latency"] += float(turn.get("performance", {}).get("total_latency", 0.0)) or 0.0
        agg["total_prompt_tokens"] += prompt_t
        agg["total_completion_tokens"] += completion_t
        agg["total_tts_characters"] += tts_chars

    def use_or_agg(key: str, agg_val: Any):
        provided = (model_metrics_in or {}).get(key)
        if provided is None:
            return agg_val
        try:
            if isinstance(provided, (int, float)) and float(provided) != 0:
                return provided
            pv = float(provided)
            if pv != 0:
                return pv
        except Exception:
            pass
        return agg_val

    # Build final model_metrics by preferring provided totals or aggregations
    model_metrics = {
        "total_turns": int(use_or_agg("total_turns", agg["total_turns"])),
        "pending_turns": int(use_or_agg("pending_turns", agg["pending_turns"])),
        "successful_api_logs": int(use_or_agg("successful_api_logs", agg["successful_api_logs"])),
        "total_stt_duration": _round_number(use_or_agg("total_stt_duration", agg["total_stt_duration"])),
        "total_llm_duration": _round_number(use_or_agg("total_llm_duration", agg["total_llm_duration"])),
        "total_tts_duration": _round_number(use_or_agg("total_tts_duration", agg["total_tts_duration"])),
        "total_latency": _round_number(use_or_agg("total_latency", agg["total_latency"])),
        "total_prompt_tokens": int(use_or_agg("total_prompt_tokens", agg["total_prompt_tokens"])),
        "total_completion_tokens": int(use_or_agg("total_completion_tokens", agg["total_completion_tokens"])),
        "total_tts_characters": int(use_or_agg("total_tts_characters", agg["total_tts_characters"]))
    }

    payload_dict = {
        "auditCategory": log_payload.get("auditCategory", "voicebot_auth_key"),
        "metaMap": {
            "room_name": meta_map.get("room_name", log_payload.get("room_name", "")),
            "timestamp": meta_map.get("timestamp", log_payload.get("timestamp", "")),
            "pid": meta_map.get("pid", log_payload.get("pid", "")),
            "job_id": meta_map.get("job_id", log_payload.get("job_id", "")),
            "mobile_number": meta_map.get("mobile_number", log_payload.get("mobile_number", "")),
            "start_time": meta_map.get("start_time", log_payload.get("start_time", "")),
            "end_time": meta_map.get("end_time", log_payload.get("end_time", ""))
        },
        "modelMetrics": model_metrics,
        "transcript": transcript_detailed,
        "createdBy": log_payload.get("createdBy", "indigo-agent-service"),
        "description": log_payload.get("description", f"User logged in on device: {log_payload.get('device_id', '')}"),
        "message": log_payload.get("message", "call is successfull"),
        "entity": log_payload.get("entity", log_payload.get("createdBy", "SSE")),
        "sentBy": log_payload.get("sentBy", "voicebot-indigo-agent"),
        "orgId": log_payload.get("orgId", "Whilter-voicebot"),
        "eventType": log_payload.get("eventType", "VOICEBOT_CONV")
    }

    payload_sanitized = _sanitize(payload_dict)

    if dry_run or not url:
        return payload_sanitized

    payload_json = json.dumps(payload_sanitized)
    logger.debug("Posting session log, size=%d", len(payload_json))
    print(payload_json)
    try:
        headers = {'Content-Type': 'application/json'}
        response = requests.post(url, headers=headers, data=payload_json, timeout=15)
        print(f"DEBUG: Response status: {response.status_code}")
        print(f"DEBUG: Response headers: {dict(response.headers)}")
        print(f"DEBUG: Response body: {response.text}")
        # logger.debug("dump_logs response: %s", response.status_code)
        if response.status_code in (200, 201):
            return "True"
        else:
            return f"False - HTTP {response.status_code}: {response.text}"
    except requests.RequestException as e:
        logger.exception("dump_logs: request exception")
        return f"False - Request failed: {e}"

# -------------------------------
# Per-component metrics logging (unchanged)
# -------------------------------
def dump_stt_metrics(stt_data: dict, room_name: str, transcription: str) -> bool:
    url = API_URL
    if not url:
        logger.warning("LOGGER_URL not set, skipping STT metrics logging")
        return False
    try:
        payload = json.dumps({
            "id": stt_data.get('speech_id', str(uuid.uuid4())),
            "auditCategory": "VOICE_ASSISTANT_METRICS",
            "metaMap": {
                "room_name": room_name,
                "timestamp": datetime.utcnow().isoformat(),
                "turn_type": "stt_completion",
                "speech_id": stt_data.get('speech_id', str(uuid.uuid4()))
            },
            "transcript": {
                "user_input": transcription,
                "assistant_response": "",
                "turn_number": stt_data.get('turn_number', 1)
            },
            "modelMetrics": {
                "stt_metrics": {
                    "duration": stt_data.get('duration', 0.0),
                    "audio_duration": stt_data.get('audio_duration', 0.0),
                    "transcription": transcription
                }
            },
            "createdBy": "voice-assistant",
            "description": f"STT metrics for speech_id: {stt_data.get('speech_id', 'unknown')}",
            "message": "STT completion",
            "entity": stt_data.get('speech_id', str(uuid.uuid4())),
            "sentBy": "voice-assistant-metrics",
            "orgId": "voice-assistant-org",
            "eventType": "STT_METRICS"
        })
        print(f"DEBUG: STT Metrics payload: {payload}")
        headers = {'Content-Type': 'application/json'}
        response = requests.post(url, headers=headers, data=payload)
        if response.status_code in (200, 201):
            logger.info("STT metrics logged for %s", stt_data.get('speech_id', 'unknown'))
            return True
        else:
            logger.warning("STT metrics failed: %s", response.status_code)
            return False
    except Exception:
        logger.exception("dump_stt_metrics failed")
        return False

def dump_llm_metrics(llm_data: dict, room_name: str, response_text: str) -> bool:
    url = API_URL
    if not url:
        logger.warning("LOGGER_URL not set, skipping LLM metrics logging")
        return False
    try:
        payload = json.dumps({
            "id": llm_data.get('speech_id', str(uuid.uuid4())),
            "auditCategory": "VOICE_ASSISTANT_METRICS",
            "metaMap": {
                "room_name": room_name,
                "timestamp": datetime.utcnow().isoformat(),
                "turn_type": "llm_completion",
                "speech_id": llm_data.get('speech_id', str(uuid.uuid4()))
            },
            "transcript": {
                "user_input": "",
                "assistant_response": response_text,
                "turn_number": llm_data.get('turn_number', 1)
            },
            "modelMetrics": {
                "llm_metrics": {
                    "ttft": llm_data.get('ttft', 0.0),
                    "duration": llm_data.get('duration', 0.0),
                    "prompt_tokens": llm_data.get('prompt_tokens', 0),
                    "completion_tokens": llm_data.get('completion_tokens', 0),
                    "prompt_cached_tokens": llm_data.get('prompt_cached_tokens', 0),
                    "total_tokens": llm_data.get('total_tokens', 0),
                    "tokens_per_second": llm_data.get('tokens_per_second', 0.0),
                    "response": response_text
                }
            },
            "createdBy": "voice-assistant",
            "description": f"LLM metrics for speech_id: {llm_data.get('speech_id', 'unknown')}",
            "message": "LLM completion",
            "entity": llm_data.get('speech_id', str(uuid.uuid4())),
            "sentBy": "voice-assistant-metrics",
            "orgId": "voice-assistant-org",
            "eventType": "LLM_METRICS"
        })
        print(f"DEBUG: LLM Metrics payload: {payload}")
        headers = {'Content-Type': 'application/json'}
        response = requests.post(url, headers=headers, data=payload)
        if response.status_code in (200, 201):
            logger.info("LLM metrics logged for %s", llm_data.get('speech_id', 'unknown'))
            return True
        else:
            logger.warning("LLM metrics failed: %s", response.status_code)
            return False
    except Exception:
        logger.exception("dump_llm_metrics failed")
        return False

def dump_tts_metrics(tts_data: dict, room_name: str, synthesized_text: str) -> bool:
    url = API_URL
    if not url:
        logger.warning("LOGGER_URL not set, skipping TTS metrics logging")
        return False
    try:
        payload = json.dumps({
            "id": tts_data.get('speech_id', str(uuid.uuid4())),
            "auditCategory": "VOICE_ASSISTANT_METRICS",
            "metaMap": {
                "room_name": room_name,
                "timestamp": datetime.utcnow().isoformat(),
                "turn_type": "tts_completion",
                "speech_id": tts_data.get('speech_id', str(uuid.uuid4()))
            },
            "transcript": {
                "user_input": "",
                "assistant_response": synthesized_text,
                "turn_number": tts_data.get('turn_number', 1)
            },
            "modelMetrics": {
                "tts_metrics": {
                    "ttfb": tts_data.get('ttfb', 0.0),
                    "duration": tts_data.get('duration', 0.0),
                    "audio_duration": tts_data.get('audio_duration', 0.0),
                    "characters_count": tts_data.get('characters_count', 0),
                    "synthesized_text": synthesized_text
                }
            },
            "createdBy": "voice-assistant",
            "description": f"TTS metrics for speech_id: {tts_data.get('speech_id', 'unknown')}",
            "message": "TTS completion",
            "entity": tts_data.get('speech_id', str(uuid.uuid4())),
            "sentBy": "voice-assistant-metrics",
            "orgId": "voice-assistant-org",
            "eventType": "TTS_METRICS"
        })
        print(f"DEBUG: TTS Metrics payload: {payload}")
        headers = {'Content-Type': 'application/json'}
        response = requests.post(url, headers=headers, data=payload)
        if response.status_code in (200, 201):
            logger.info("TTS metrics logged for %s", tts_data.get('speech_id', 'unknown'))
            return True
        else:
            logger.warning("TTS metrics failed: %s", response.status_code)
            return False
    except Exception:
        logger.exception("dump_tts_metrics failed")
        return False

def dump_complete_turn_metrics(complete_turn: dict, room_name: str) -> bool:
    url = API_URL
    if not url:
        logger.warning("LOGGER_URL not set, skipping complete turn metrics logging")
        return False
    try:
        payload = json.dumps({
            "id": complete_turn.get('speech_id', str(uuid.uuid4())),
            "auditCategory": "VOICE_ASSISTANT_METRICS",
            "metaMap": {
                "room_name": room_name,
                "timestamp": complete_turn.get('ts', datetime.utcnow().isoformat()),
                "turn_type": "complete_turn",
                "speech_id": complete_turn.get('speech_id', str(uuid.uuid4()))
            },
            "transcript": {
                "user_input": complete_turn.get('user_input', ""),
                "assistant_response": complete_turn.get('assistant_response', ""),
                "turn_number": complete_turn.get('turn_number', 1)
            },
            "modelMetrics": {
                "stt_metrics": {
                    "duration": complete_turn.get('stt_duration', 0.0),
                    "audio_duration": complete_turn.get('stt_audio_duration', 0.0),
                    "transcription": complete_turn.get('stt_transcription', "")
                },
                "llm_metrics": {
                    "ttft": complete_turn.get('llm_ttft', 0.0),
                    "duration": complete_turn.get('llm_duration', 0.0),
                    "prompt_tokens": complete_turn.get('llm_prompt_tokens', 0),
                    "completion_tokens": complete_turn.get('llm_completion_tokens', 0),
                    "prompt_cached_tokens": complete_turn.get('llm_prompt_cached_tokens', 0),
                    "total_tokens": complete_turn.get('llm_total_tokens', 0),
                    "tokens_per_second": complete_turn.get('llm_tokens_per_second', 0.0),
                    "response": complete_turn.get('llm_response', "")
                },
                "tts_metrics": {
                    "ttfb": complete_turn.get('tts_ttfb', 0.0),
                    "duration": complete_turn.get('tts_duration', 0.0),
                    "audio_duration": complete_turn.get('tts_audio_duration', 0.0),
                    "characters_count": complete_turn.get('tts_characters_count', 0),
                    "synthesized_text": complete_turn.get('tts_synthesized_text', "")
                },
                "eou_metrics": {
                    "end_delay": complete_turn.get('eou_end_of_utterance_delay', 0.0),
                    "transcription_delay": complete_turn.get('eou_transcription_delay', 0.0),
                    "turn_completed_delay": complete_turn.get('eou_on_user_turn_completed_delay', 0.0)
                },
                "total_latency": complete_turn.get('total_latency', 0.0)
            },
            "createdBy": "voice-assistant",
            "description": f"Complete turn metrics for speech_id: {complete_turn.get('speech_id', 'unknown')}",
            "message": "Turn completed",
            "entity": complete_turn.get('speech_id', str(uuid.uuid4())),
            "sentBy": "voice-assistant-metrics",
            "orgId": "voice-assistant-org",
            "eventType": "TURN_METRICS"
        })
        headers = {'Content-Type': 'application/json'}
        response = requests.post(url, headers=headers, data=payload)
        if response.status_code in (200, 201):
            logger.info("Complete turn metrics logged for %s", complete_turn.get('speech_id', 'unknown'))
            return True
        else:
            logger.warning("Complete turn metrics failed: %s", response.status_code)
            return False
    except Exception:
        logger.exception("dump_complete_turn_metrics failed")
        return False
