from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator


class CallStatus(str, Enum):
    initiated = "initiated"
    ringing = "ringing"
    in_progress = "in-progress"
    completed = "completed"
    failed = "failed"


# Lifecycle position. Terminal states share the top rank.
STATUS_RANK = {
    CallStatus.initiated: 0,
    CallStatus.ringing: 1,
    CallStatus.in_progress: 2,
    CallStatus.completed: 3,
    CallStatus.failed: 3,
}
TERMINAL_RANK = 3


class WebhookEvent(BaseModel):
    event_id: str = Field(min_length=1)
    call_id: str = Field(min_length=1)
    status: CallStatus
    timestamp: datetime
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("timestamp")
    @classmethod
    def must_be_timezone_aware(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise ValueError("timestamp must include a timezone (e.g. 'Z')")
        return v


class IngestResult(BaseModel):
    result: str  # "accepted" | "duplicate"
    call_id: str


class EventOut(BaseModel):
    event_id: str
    status: CallStatus
    timestamp: datetime
    received_at: datetime
    metadata: dict[str, Any]


class CallOut(BaseModel):
    call_id: str
    status: CallStatus
    is_terminal: bool
    status_event_id: str
    status_timestamp: datetime
    last_event_at: datetime
    conflict: bool
    updated_at: datetime
    events: list[EventOut]
