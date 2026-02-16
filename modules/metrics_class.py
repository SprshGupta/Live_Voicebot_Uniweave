class MetricsAverager:
    """LiveKit session helper to collect metrics events and compute averages."""

    def __init__(self) -> None:
        self._averager = AvgMetrics()

    def collect(self, m: AgentMetrics) -> None:
        """Handle each metric event: accumulate averages."""
        self._averager.record(m)

    def get_summary(self) -> Dict[str, Any]:
        """Return averages summary (same pattern as usage_collector.get_summary())."""
        return self._averager.averages()


def _on_metrics_collected(mtrcs: metrics.AgentMetrics):
            usage_collector.collect(mtrcs.metrics)
            averages_collector.collect(mtrcs.metrics)

            room_name = ctx.room.name if ctx.room else "unknown_room"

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
                    except:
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
                    except:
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


def on_function_tools_executed(event: FunctionToolsExecutedEvent):
    """Log tool calls when they are executed."""
    logger1.info(f"=== TOOL EXECUTION EVENT ===")
    logger1.info(f"Tools executed: {len(event.function_calls)} function calls")
    
    for i, (call, output) in enumerate(event.zipped()):
        logger1.info(f"Tool {i+1}: {call.name} with args: {call.arguments}")
    
    turn_tracker.record_tool_calls(event.function_calls, event.function_call_outputs)
    logger1.info(f"=== END TOOL EXECUTION EVENT ===")



async def dump_transcript_and_usage():
    nonlocal did_dump
    if did_dump:
        return
    did_dump = True

    session_id = ctx.room.name

    # Add debug logging before dumping
    logger1.info("=== TURN DEBUG BEFORE DUMP ===")
    completed_turns = turn_tracker.get_completed_turns()
    for turn in completed_turns:
        logger1.info(f"Turn {turn.turn_number} (speech_id: {turn.speech_id}): {len(turn.tool_calls)} tool calls")
        logger1.info(f"  User input: '{turn.user_input[:50]}...'")
        for i, tool_call in enumerate(turn.tool_calls):
            logger1.info(f"    Tool {i+1}: {tool_call['function_name']} at {tool_call['timestamp']}")
    logger1.info("=== END TURN DEBUG ===")

    try:
        all_counts = await get_all_counts()
    except Exception as e:
        logger1.exception("Failed to get_all_counts: %s", e)
        all_counts = {}

    try:
        counts_by_turn = await get_tool_counts_by_turn(session_id)
    except Exception as e:
        logger1.exception("Failed to get_tool_counts_by_turn: %s", e)
        counts_by_turn = {}

    if not counts_by_turn:
        counts_by_turn = (all_counts.get("per_session_by_turn", {}) or {}).get(session_id, {}) or {}

    get_counters_local = handlers.get("get_counters")
    local_snapshot = get_counters_local() if callable(get_counters_local) else {}

    print("Local snapshot:", local_snapshot)
    print("Counts_by_turn (raw):", counts_by_turn)

    from collections import defaultdict
    per_turn_tools = defaultdict(list)

    if isinstance(counts_by_turn, dict):
        for tool_name, turns_map in counts_by_turn.items():
            if not isinstance(turns_map, dict):
                continue
            for turn_key, cnt in turns_map.items():
                try:
                    turn_num = int(turn_key)
                except Exception:
                    continue
                try:
                    n = int(cnt)
                except Exception:
                    continue
                if n > 0:
                    per_turn_tools[turn_num].append({"tool": tool_name, "count": n})

    final_transcript = ""
    try:
        final_transcript = format_transcript(session.history.to_dict())
    except Exception:
        final_transcript = ""

    log_data["local_totals"] = local_snapshot
    log_data["all_counts"] = all_counts
    log_data["counts_by_turn"] = counts_by_turn
    log_data["transcript"] = final_transcript
    log_data["room_name"] = session_id
    log_data["mobile_number"] = meta.get("phone_no", "+910123456789")
    log_data["start_time"] = time_entry.strftime("%Y-%m-%d %H:%M:%S")
    log_data["end_time"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log_data["timestamp"] = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")

    summary = usage_collector.get_summary()
    averages_summary = averages_collector.get_summary()
    log_data["model_metrics"] = format_usage_summary(summary, averages_summary)

    pending_turns = turn_tracker.get_pending_turns()

    turns_list = []
    for turn in completed_turns:
        turns_list.append({
            "turn_number": turn.turn_number,
            "speech_id": turn.speech_id,
            "stt": {
                "duration": turn.stt_duration,
                "audio_duration": turn.stt_audio_duration,
                "streamed": getattr(turn, "stt_streamed", False),
            },
            "llm": {
                "ttft": turn.llm_ttft,
                "duration": turn.llm_duration,
                "prompt_tokens": turn.llm_prompt_tokens,
                "completion_tokens": turn.llm_completion_tokens,
                "prompt_cached_tokens": turn.llm_prompt_cached_tokens,
                "total_tokens": turn.llm_total_tokens,
                "tokens_per_second": turn.llm_tokens_per_second,
            },
            "tts": {
                "ttfb": turn.tts_ttfb,
                "duration": turn.tts_duration,
                "audio_duration": turn.tts_audio_duration,
                "characters_count": turn.tts_characters_count,
            },
            "eou": {
                "end_of_utterance_delay": turn.eou_end_of_utterance_delay,
                "transcription_delay": turn.eou_transcription_delay,
                "on_user_turn_completed_delay": turn.eou_on_user_turn_completed_delay,
            },
            "total_latency": turn.total_latency,
            "tool_calls": turn.tool_calls,  # NEW: Detailed tool call information
            "tool_executed": per_turn_tools.get(turn.turn_number, []),  # Keep existing summary
        })

    pending_detail = []
    for turn in pending_turns:
        pending_detail.append({
            "turn_number": turn.turn_number,
            "speech_id": turn.speech_id,
            "tool_executed": per_turn_tools.get(turn.turn_number, []),
        })

    log_data["turn_metrics"] = {
        "total_turns": len(completed_turns),
        "pending_turns": len(pending_turns),
        "successful_api_logs": 0,
        "turns": turns_list,
        "pending_turns_detail": pending_detail
    }

    logger1.info("Final log summary: %s", json.dumps(log_data, default=str))

    try:
        session_result = dump_logs(log_data)
        logger1.info("Session Logger Response: %s", session_result)
    except Exception:
        logger1.exception("dump_logs() failed")
