from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Kájovo Hotel API"
    app_version: str = "0.1.0"
    environment: str = "development"
    database_url: str = "sqlite:///./kajovo_hotel.db"
    warehouse_separate_databases: bool | None = None
    admin_email: str = Field(
        default="admin@kajovohotel.local",
        validation_alias=AliasChoices("KAJOVO_API_ADMIN_EMAIL", "HOTEL_ADMIN_EMAIL"),
    )
    admin_password: str = Field(
        default="admin123",
        validation_alias=AliasChoices("KAJOVO_API_ADMIN_PASSWORD", "HOTEL_ADMIN_PASSWORD"),
    )
    voice_release_sha: str = "unknown"
    voice_mail_enabled: bool = False
    voice_mail_acceptance_sha: str = ""
    voice_mail_max_continuations: int = Field(default=64, ge=1, le=256)
    voice_mail_max_calls: int = Field(default=128, ge=1, le=512)
    voice_mail_max_seconds: int = Field(default=600, ge=10, le=1800)
    voice_mail_max_bytes: int = Field(default=524288, ge=1024, le=2097152)
    voice_context_prune_tokens: int = Field(default=24000, ge=8000, le=80000)
    voice_memory_context_max_tokens: int = Field(default=2000, ge=500, le=12000, validation_alias="VOICE_MEMORY_CONTEXT_MAX_TOKENS")
    voice_memory_curator_model: str = "gpt-4.1-mini-2025-04-14"
    voice_memory_batch_seconds: int = Field(default=90, ge=15, le=300)
    voice_memory_max_calls_per_hour: int = Field(default=40, ge=1, le=120)
    voice_memory_mcp_enabled: bool = False
    voice_memory_mcp_authorization: str = Field(default='', repr=False)
    voice_input_noise_reduction: Literal["near_field", "far_field"] | None = None
    voice_master_key: str = Field(default="", repr=False)
    smtp_enabled: bool = False
    smtp_from_email: str = "noreply@kajovohotel.local"
    smtp_encryption_key: str = "dev-only-smtp-key-change-in-production"
    smtp_capture_path: str = ""
    lost_found_whatsapp_enabled: bool = False
    lost_found_whatsapp_recipient: str = ""
    lost_found_whatsapp_token_file: str = ""
    media_root: str = "/app/data/media"
    breakfast_scheduler_enabled: bool = True
    breakfast_scheduler_interval_seconds: int = 300
    breakfast_scheduler_retry_seconds: int = 30
    breakfast_scheduler_max_retries: int = 3
    better_hotel_breakfast_window_days_forward: int = Field(
        default=7,
        validation_alias=AliasChoices("KAJOVO_API_BETTER_HOTEL_BREAKFAST_WINDOW_DAYS_FORWARD"),
    )
    better_hotel_breakfast_food_codes: str = Field(
        default="1,2,3",
        validation_alias=AliasChoices("KAJOVO_API_BETTER_HOTEL_BREAKFAST_FOOD_CODES"),
    )
    breakfast_runtime_artifact_dir: str = "/app/data/runtime-artifacts"
    breakfast_whatsapp_config_path: str = "/app/data/credentials/breakfast-whatsapp.json"
    device_bootstrap_key: str = ""
    device_challenge_ttl_seconds: int = 300
    device_token_ttl_seconds: int = 86400
    trusted_hosts: list[str] = Field(
        default_factory=lambda: [
            "hotel.hcasc.cz",
            "kajovohotel-staging.hcasc.cz",
            "kajovohotel.local",
            "localhost",
            "127.0.0.1",
        ]
    )
    cors_allow_origins: list[str] = Field(
        default_factory=lambda: [
            "https://hotel.hcasc.cz",
            "https://kajovohotel-staging.hcasc.cz",
            "http://localhost:4173",
            "http://127.0.0.1:4173",
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ]
    )
    session_max_age_seconds: int = 3600
    session_remember_me_max_age_seconds: int = 2592000
    web_session_idle_seconds: int = 172800
    device_token_pepper: str = ""
    device_challenge_max_age_seconds: int = 300
    web_push_vapid_public_key: str = ""
    web_push_vapid_private_key: str = ""
    web_push_vapid_subject: str = "mailto:admin@hotel.hcasc.cz"
    firebase_service_account_json_b64: str = ""
    content_security_policy: str = (
        "default-src 'self'; "
        "img-src 'self' data:; "
        "style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; "
        "connect-src 'self'; "
        "font-src 'self'; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self'"
    )

    model_config = SettingsConfigDict(env_prefix="KAJOVO_API_")


@lru_cache
def get_settings() -> Settings:
    return Settings()
