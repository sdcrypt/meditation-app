from typing import Literal
from uuid import UUID
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field


class BreathingProgress(BaseModel):
    attempt: UUID
    device_id: int = Field(gt=0)
    technique: Literal["Equal breathing", "Box breathing", "4-7-8 breathing",
                       "Extended exhale", "Coherent breathing"]
    cycles: int | None = Field(default=None, ge=1, le=20)  # Legacy clients
    duration_sec: int | None = Field(default=None, ge=60, le=3600, multiple_of=60)
    skip_holds: bool = False
    elapsed_sec: int = Field(ge=0, le=3600)


class SessionStart(BaseModel):
    """Information needed to start listening on one device."""
    meditation_id: int = Field(gt=0)
    device_id: int = Field(gt=0)
    program_id: int | None = Field(default=None, gt=0)


class SessionProgress(BaseModel):
    """Current listening position and mindful time for a session."""
    device_id: int = Field(gt=0)
    position_sec: int = Field(ge=0)
    seconds_listened: int = Field(ge=0)


class SessionComplete(SessionProgress):
    """Final progress sent when a meditation has finished playing."""
    pass


class SessionRead(BaseModel):
    """Listening session details returned to the frontend."""
    id: int
    meditation_id: int
    user_id: int | None
    program_id: int | None
    device_id: int
    started_at: datetime
    completed_at: datetime | None
    last_listened_at: datetime | None
    seconds_listened: int
    last_position_sec: int

    model_config = ConfigDict(from_attributes=True)


class DailyActivity(BaseModel):
    """Mindful time recorded for one calendar day."""
    date: date
    day_label: str
    mindful_seconds: int
    mindful_minutes: int
    qualifies_for_streak: bool


class ProgressSummary(BaseModel):
    """Overall progress, streaks, and recent activity for a device."""
    mindful_seconds: int
    mindful_minutes: int
    total_sessions: int
    completed_sessions: int
    current_streak: int
    longest_streak: int
    today_seconds: int
    today_minutes: int
    last_7_days: list[DailyActivity]


class SessionHistoryItem(BaseModel):
    """One row in the user's listening history."""
    id: int
    meditation_id: int | None
    practice_type: Literal["meditation", "breathing"] = "meditation"
    cycles: int | None = None
    completed_cycles: int | None = None
    skip_holds: bool | None = None
    title: str
    category: str
    teacher_name: str
    artwork_url: str | None
    meditation_duration_sec: int
    seconds_listened: int
    last_position_sec: int
    progress_percent: int
    started_at: datetime
    last_activity_at: datetime
    completed_at: datetime | None
    is_completed: bool


class SessionHistoryResponse(BaseModel):
    """A paginated list of listening history rows."""
    items: list[SessionHistoryItem]
    total: int
    limit: int
    offset: int


class DeviceSyncRequest(BaseModel):
    """The anonymous device that should be linked to the signed-in user."""
    device_id: int = Field(gt=0)


class DeviceSyncResponse(BaseModel):
    """Summary of anonymous sessions linked to the signed-in user."""
    device_id: int
    user_id: int
    attached_sessions: int
