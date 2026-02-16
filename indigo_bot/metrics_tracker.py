import datetime
import uuid
from dataclasses import dataclass, field
from typing import Dict, List, Any, Optional, Union
from .logger import get_logger
from livekit.agents.metrics import LLMMetrics, TTSMetrics, STTMetrics, EOUMetrics, AgentMetrics

logger = get_logger(__name__)

@dataclass
class AvgMetrics:
    total_stt_duration: float = 0.0
    stt_count: int = 0
    total_llm_duration: float = 0.0
    llm_count: int = 0
    total_tts_duration: float = 0.0
    tts_count: int = 0

    def record(self, m: AgentMetrics) -> None:
        if isinstance(m, STTMetrics):
            self.total_stt_duration += m.duration
            self.stt_count += 1
        elif isinstance(m, LLMMetrics):
            self.total_llm_duration += m.duration
            self.llm_count += 1
        elif isinstance(m, TTSMetrics):
            self.total_tts_duration += m.duration
            self.tts_count += 1

    def averages(self) -> Dict[str, Optional[float]]:
        return {
            "avg_stt_duration": (self.total_stt_duration / self.stt_count) if self.stt_count else None,
            "avg_llm_duration": (self.total_llm_duration / self.llm_count) if self.llm_count else None,
            "avg_tts_duration": (self.total_tts_duration / self.tts_count) if self.tts_count else None,
        }

@dataclass
class ConversationTurn:
    speech_id: str
    ts: datetime.datetime = field(default_factory=datetime.datetime.now)
    user_input: str = ""
    stt_duration: float = 0.0
    stt_audio_duration: float = 0.0
    stt_transcription: str = ""
    llm_ttft: float = 0.0
    llm_duration: float = 0.0
    llm_prompt_tokens: int = 0
    llm_completion_tokens: int = 0
    llm_prompt_cached_tokens: int = 0
    llm_total_tokens: int = 0
    llm_tokens_per_second: float = 0.0
    llm_response: str = ""
    tts_ttfb: float = 0.0
    tts_duration: float = 0.0
    tts_audio_duration: float = 0.0
    tts_characters_count: int = 0
    tts_synthesized_text: str = ""
    eou_end_of_utterance_delay: float = 0.0
    eou_transcription_delay: float = 0.0
    eou_on_user_turn_completed_delay: float = 0.0
    turn_number: int = 1
    is_complete: bool = False
    tool_calls: List[Dict[str, Union[str, dict]]] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "speech_id": self.speech_id,
            "ts": self.ts.isoformat(),
            "turn_number": self.turn_number,
            "user_input": self.user_input,
            "stt_duration": self.stt_duration,
            "stt_audio_duration": self.stt_audio_duration,
            "stt_transcription": self.stt_transcription,
            "llm_ttft": self.llm_ttft,
            "llm_duration": self.llm_duration,
            "llm_prompt_tokens": self.llm_prompt_tokens,
            "llm_completion_tokens": self.llm_completion_tokens,
            "llm_prompt_cached_tokens": self.llm_prompt_cached_tokens,
            "llm_total_tokens": self.llm_total_tokens,
            "llm_tokens_per_second": self.llm_tokens_per_second,
            "llm_response": self.llm_response,
            "tts_ttfb": self.tts_ttfb,
            "tts_duration": self.tts_duration,
            "tts_audio_duration": self.tts_audio_duration,
            "tts_characters_count": self.tts_characters_count,
            "tts_synthesized_text": self.tts_synthesized_text,
            "eou_end_of_utterance_delay": self.eou_end_of_utterance_delay,
            "eou_transcription_delay": self.eou_transcription_delay,
            "eou_on_user_turn_completed_delay": self.eou_on_user_turn_completed_delay,
            "total_latency": self.total_latency,
            "tool_calls": self.tool_calls,
            "is_complete": self.is_complete,
        }

    @property
    def total_latency(self) -> float:
        return self.eou_end_of_utterance_delay + self.llm_ttft + self.tts_ttfb

    @property
    def has_user_input(self) -> bool:
        return bool(self.user_input and self.stt_duration > 0)

    @property
    def has_llm_output(self) -> bool:
        return bool(self.llm_response and self.llm_duration > 0)

    @property
    def has_tts_output(self) -> bool:
        return bool(self.tts_synthesized_text and self.tts_duration > 0)

    @property
    def is_complete_turn(self) -> bool:
        return self.has_user_input and self.has_llm_output and self.has_tts_output

class TurnTracker:
    def __init__(self) -> None:
        self._turns: Dict[str, ConversationTurn] = {}
        self._current_turn_number = 1
        self._pending_turns: List[ConversationTurn] = []
        self._pending_tool_calls: List[Dict[str, Any]] = []

    def get_or_create_turn(self, speech_id: str) -> ConversationTurn:
        if speech_id not in self._turns:
            self._turns[speech_id] = ConversationTurn(
                speech_id=speech_id,
                turn_number=self._current_turn_number
            )
            self._current_turn_number += 1
        return self._turns[speech_id]

    def record_stt(self, speech_id: str, metrics: STTMetrics, transcription: str) -> None:
        turn = self.get_or_create_turn(speech_id)
        turn.stt_duration = metrics.duration
        turn.stt_audio_duration = metrics.audio_duration
        turn.stt_transcription = transcription
        turn.user_input = transcription
        logger.info(f"STT recorded for turn {turn.turn_number} (speech_id: {speech_id})")
        if turn.is_complete_turn:
            turn.is_complete = True
            self._pending_turns.append(turn)

    def record_llm(self, speech_id: str, metrics: LLMMetrics, response: str) -> None:
        target_turn = None
        for turn in reversed(list(self._turns.values())):
            if turn.has_user_input and not turn.has_llm_output:
                target_turn = turn
                break
        if target_turn:
            target_turn.llm_ttft = metrics.ttft
            target_turn.llm_duration = metrics.duration
            target_turn.llm_prompt_tokens = metrics.prompt_tokens
            target_turn.llm_completion_tokens = metrics.completion_tokens
            target_turn.llm_prompt_cached_tokens = getattr(metrics, 'prompt_cached_tokens', 0)
            target_turn.llm_total_tokens = getattr(metrics, 'total_tokens', 0)
            target_turn.llm_tokens_per_second = getattr(metrics, 'tokens_per_second', 0.0)
            target_turn.llm_response = response
            logger.info(f"LLM recorded for turn {target_turn.turn_number}")
            self._assign_pending_tool_calls(target_turn)
            if target_turn.is_complete_turn:
                target_turn.is_complete = True
                if target_turn not in self._pending_turns:
                    self._pending_turns.append(target_turn)

    def record_tts(self, speech_id: str, metrics: TTSMetrics, synthesized_text: str) -> None:
        target_turn = None
        for turn in reversed(list(self._turns.values())):
            if turn.has_user_input and turn.has_llm_output and not turn.has_tts_output:
                target_turn = turn
                break
        if target_turn:
            target_turn.tts_ttfb = metrics.ttfb
            target_turn.tts_duration = metrics.duration
            target_turn.tts_audio_duration = metrics.audio_duration
            target_turn.tts_characters_count = metrics.characters_count
            target_turn.tts_synthesized_text = synthesized_text
            logger.info(f"TTS recorded for turn {target_turn.turn_number}")
            if target_turn.is_complete_turn:
                target_turn.is_complete = True
                if target_turn not in self._pending_turns:
                    self._pending_turns.append(target_turn)

    def record_eou(self, speech_id: str, metrics: EOUMetrics) -> None:
        target_turn = None
        for turn in reversed(list(self._turns.values())):
            if turn.has_user_input and not turn.eou_end_of_utterance_delay:
                target_turn = turn
                break
        if target_turn:
            target_turn.eou_end_of_utterance_delay = getattr(metrics, 'end_of_utterance_delay', 0.0)
            target_turn.eou_transcription_delay = getattr(metrics, 'transcription_delay', 0.0)
            target_turn.eou_on_user_turn_completed_delay = getattr(metrics, 'on_user_turn_completed_delay', 0.0)

    def record_tool_calls(self, function_calls, function_call_outputs) -> None:
        if not function_calls:
            return
        logger.info(f"Recording {len(function_calls)} tool calls")
        tool_call_infos = []
        for call, output in zip(function_calls, function_call_outputs):
            tool_call_info = {
                "function_name": call.name,
                "arguments": call.arguments,
                "result": getattr(output, 'result', str(output)),
                "timestamp": datetime.datetime.now().isoformat()
            }
            tool_call_infos.append(tool_call_info)
        target_turn = None
        for turn in reversed(list(self._turns.values())):
            if (turn.has_user_input and turn.has_llm_output and len(turn.tool_calls) == 0):
                target_turn = turn
                break
        if target_turn:
            logger.info(f"Assigning {len(tool_call_infos)} tool calls to turn {target_turn.turn_number}")
            target_turn.tool_calls.extend(tool_call_infos)
            logger.info(f"Turn {target_turn.turn_number} now has {len(target_turn.tool_calls)} tool calls")
        else:
            logger.warning(f"No suitable turn found, storing {len(tool_call_infos)} tool calls for later assignment")
            self._pending_tool_calls.extend(tool_call_infos)

    def _assign_pending_tool_calls(self, turn: ConversationTurn) -> None:
        if self._pending_tool_calls and len(turn.tool_calls) == 0:
            logger.info(f"Assigning {len(self._pending_tool_calls)} pending tool calls to turn {turn.turn_number}")
            turn.tool_calls.extend(self._pending_tool_calls)
            self._pending_tool_calls.clear()

    def get_completed_turns(self) -> List[ConversationTurn]:
        return [turn for turn in self._turns.values() if turn.is_complete_turn]

    def get_pending_turns(self) -> List[ConversationTurn]:
        return self._pending_turns

    def clear_turns(self) -> None:
        self._turns.clear()
        self._pending_turns.clear()
        self._current_turn_number = 1
        self._pending_tool_calls.clear()

class MetricsAverager:
    def __init__(self) -> None:
        self._averager = AvgMetrics()

    def collect(self, m: AgentMetrics) -> None:
        self._averager.record(m)

    def get_summary(self) -> dict:
        return self._averager.averages()
