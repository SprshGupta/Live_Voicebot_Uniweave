class ConversationTurn:
    """Aggregate all metrics for one complete conversation turn (User Input → LLM Output → TTS)."""
    speech_id: str
    ts: datetime = field(default_factory=datetime.datetime.now)
    # User Input (STT)
    user_input: str = ""
    stt_duration: float = 0.0
    stt_audio_duration: float = 0.0
    stt_transcription: str = ""
    # LLM Processing
    llm_ttft: float = 0.0
    llm_duration: float = 0.0
    llm_prompt_tokens: int = 0
    llm_completion_tokens: int = 0
    llm_prompt_cached_tokens: int = 0
    llm_total_tokens: int = 0
    llm_tokens_per_second: float = 0.0
    llm_response: str = ""
    # TTS Output
    tts_ttfb: float = 0.0
    tts_duration: float = 0.0
    tts_audio_duration: float = 0.0
    tts_characters_count: int = 0
    tts_synthesized_text: str = ""
    # EOU - using original LiveKit names from debug output
    eou_end_of_utterance_delay: float = 0.0
    eou_transcription_delay: float = 0.0
    eou_on_user_turn_completed_delay: float = 0.0
    # Turn identification
    turn_number: int = 1
    is_complete: bool = False # True when all three components are present
    # Tool calls - NEW ADDITION
    tool_calls: List[Dict[str, Union[str, dict]]] = field(default_factory=list)

    def to_dict(self) -> dict:
        """Convert ConversationTurn to dictionary format with original field names preserved."""
        return {
            "speech_id": self.speech_id,
            "ts": self.ts.isoformat() if isinstance(self.ts, datetime.datetime) else self.ts,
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
            "tool_calls": self.tool_calls, # NEW ADDITION
            "is_complete": self.is_complete,
        }

    @property
    def total_latency(self) -> float:
        """Latency definition from LiveKit docs."""
        return self.eou_end_of_utterance_delay + self.llm_ttft + self.tts_ttfb

    @property
    def has_user_input(self) -> bool:
        """Check if turn has user input (STT)."""
        return bool(self.user_input and self.stt_duration > 0)

    @property
    def has_llm_output(self) -> bool:
        """Check if turn has LLM output."""
        return bool(self.llm_response and self.llm_duration > 0)

    @property
    def has_tts_output(self) -> bool:
        """Check if turn has TTS output."""
        return bool(self.tts_synthesized_text and self.tts_duration > 0)

    @property
    def is_complete_turn(self) -> bool:
        """Check if this is a complete turn with all three components."""
        return self.has_user_input and self.has_llm_output and self.has_tts_output
