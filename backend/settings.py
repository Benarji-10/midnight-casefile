"""Runtime configuration (every variable is documented in ARCHITECTURE.md §14)."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent

ThinkingLevel = Literal["", "minimal", "low", "medium", "high", "xhigh"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "dev"
    public_base_url: str = "http://localhost:8000"
    db_path: str = str(BACKEND_DIR / "midnight_casefile.db")
    session_token_secret: str = "dev-secret-change-me"
    cases_dir: str = str(BACKEND_DIR / "cases")
    cors_origins: str = "*"

    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_phone_number: str = ""
    twilio_api_key: str = ""
    twilio_api_secret: str = ""
    twilio_twiml_app_sid: str = ""
    twilio_validate_signature: bool = False

    voice_strategy: Literal["config_switch", "lang_slots"] = "config_switch"
    tts_provider: str = "ElevenLabs"
    tts_language: str = "en-US"
    stt_language: str = "en-US"
    tts_start_s: float = 0.6
    words_per_s: float = 2.6

    # LLM. Live AI backend reacts as distinct voice-first NPCs whenever LLM_API_KEY is set;
    # otherwise (or on provider error) falls back automatically to the deterministic mock.
    # Note: casegen (dynamic story creation) remains commented out in main.py / http_routes.py.
    offline_mode: bool = False
    llm_provider: str = "gemini"
    llm_api_key: str = ""
    llm_base_url: str = ""
    llm_model: str = ""  # one model for every role; empty = provider default (gemini-4-hydrogen for gemini)
    llm_model_dialogue: str = ""  # per-role overrides
    llm_model_planner: str = ""
    llm_model_router: str = ""
    llm_model_casegen: str = ""
    llm_thinking_level: ThinkingLevel = "high"  # Gemini thinking level for every role
    llm_thinking_router: ThinkingLevel = ""  # per-role overrides; empty = LLM_THINKING_LEVEL
    llm_thinking_casegen: ThinkingLevel = ""
    llm_timeout_s: float = 60.0
    llm_casegen_timeout_s: float = 300.0
    llm_casegen_max_tokens: int = 8000  # case-file size for non-Gemini providers (Groq counts it against its token limit)
    llm_max_concurrency: int = 4
    llm_session_call_cap: int = 900

    # Game pacing and rules (all game timers are scaled by GAME_TIME_SCALE).
    game_time_scale: float = 1.0  # < 1 speeds up every game timer (tests use 0.01)
    game_scene_max_turns: int = 6  # officer questions per scene
    game_line_gap_ms: int = 450  # pause between lines
    game_closing_window_s: int = 30  # time to lock a final guess once Aryan is ready
    game_max_minutes: int = 30  # Aryan wraps up after this many game minutes
    game_tip_enabled: bool = True
    game_tip_fallback_s: int = 180  # Control forwards an unforwarded tip to Aryan after this long
    game_whispers: bool = True
    game_randomize_code: bool = False
    casegen_simulate: bool = True  # reject generated cases the headless investigation cannot solve

    @property
    def public_url_ready(self) -> bool:
        base = self.public_base_url.rstrip("/")
        return base.startswith("https://")

    @property
    def twilio_configured(self) -> bool:
        return bool(self.twilio_account_sid and self.twilio_auth_token and self.twilio_phone_number)

    @property
    def voice_sdk_configured(self) -> bool:
        return bool(self.twilio_account_sid and self.twilio_api_key and self.twilio_api_secret and self.twilio_twiml_app_sid)


@lru_cache
def get_settings() -> Settings:
    return Settings()
