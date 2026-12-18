from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


class SetupRequest(StrictModel):
    password: str = Field(min_length=1, max_length=128)


class LoginRequest(StrictModel):
    password: str = Field(min_length=1, max_length=128)


class ChangePasswordRequest(StrictModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=1, max_length=128)


class NoteUpdateRequest(StrictModel):
    note: str = Field(default="", max_length=100)


class PermanentDeleteRequest(StrictModel):
    confirm_phone: str = Field(min_length=1, max_length=20)


class ChallengeRequest(StrictModel):
    phone: str = Field(min_length=1, max_length=20)
    account_id: int | None = None


class SendSmsRequest(StrictModel):
    distance: float
    track: str = Field(min_length=1, max_length=8192)
    start_time: int = Field(ge=0)
    end_time: int = Field(ge=0)


class VerifySmsRequest(StrictModel):
    code: str = Field(min_length=1, max_length=10)


class CompleteOnboardingRequest(StrictModel):
    service_password: str = Field(min_length=1, max_length=128)
    note: str = Field(default="", max_length=100)


class SchedulerUpdateRequest(StrictModel):
    enabled: bool
    mode: str = Field(min_length=1, max_length=20)
    interval_minutes: int = Field(default=120, ge=1, le=1440)
    daily_times: list[str] = Field(default_factory=lambda: ["08:00"], max_length=12)


class NotificationSettingsUpdate(StrictModel):
    enabled: bool = False
    channel: str = Field(default="none", max_length=20)
    email_to: str = Field(default="", max_length=320)
    telegram_chat_id: str = Field(default="", max_length=128)
    notify_on_schedule: bool = True
    notify_on_anomaly: bool = True
    notify_on_manual: bool = False
    low_balance_yuan: float = Field(default=10.0, ge=0, le=1_000_000)
    low_flow_mb: int = Field(default=1024, ge=0, le=100_000_000)
    consecutive_failure_threshold: int = Field(default=3, ge=1, le=100)
    fields: list[str] = Field(default_factory=lambda: ["phone", "balance", "flow_remaining", "query_time", "query_status"])


class RetentionUpdateRequest(StrictModel):
    retention_days: int = Field(ge=1, le=3650)


class RestoreRequest(StrictModel):
    confirm: bool = False
