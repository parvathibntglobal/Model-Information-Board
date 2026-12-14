import threading  # PORT FIX (2026-12-14): used below, never imported (ruff F821)
import time  # PORT FIX (2026-12-14): same
from typing import Optional, Dict, Any, List
from pydantic import BaseModel, ConfigDict, Field

class SlidingWindowLimiter:
    def __init__(self, max_rpm: int) -> None:
        self.max_rpm = max(1, int(max_rpm))
        self._lock = threading.Lock()
        self._hits: dict[str, list[float]] = {}

    def allow(self, key: str) -> bool:
        now = time.time()
        cutoff = now - 60.0
        with self._lock:
            arr = self._hits.get(key, [])
            arr = [t for t in arr if t >= cutoff]
            if len(arr) >= self.max_rpm:
                self._hits[key] = arr
                return False
            arr.append(now)
            self._hits[key] = arr
            return True

# Job-related constants
JOB_KEY_TO_INTERNAL_JOB = {
    "subscriptions_daily": "subscriptions",
    "home_recs_daily": "home",
    "ai_filtered_daily": "ai_filtered",
    "keywords_daily": "keywords",
}

JOB_INTERNAL_TO_SOURCE = {
    "subscriptions": "SUBSCRIPTIONS",
    "home": "HOME",
    "ai_filtered": "AI_FILTERED",
    "new_to_you": "NEW_TO_YOU",
    "keywords": "KEYWORDS",
}

DEFAULT_SCHEDULER_TIMEZONE = "UTC"

# Job status types
JOB_STATUSES = {
    "SUCCESS",
    "PARTIAL",
    "FAILED"
}

# Job source types
JOB_SOURCES = {
    "SUBSCRIPTIONS",
    "HOME",
    "NEW_TO_YOU",
    "AI_FILTERED",
    "KEYWORDS"
}

class JobRunRequest(BaseModel):
    job: str

    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True)

class JobListRequest(BaseModel):
    source: Optional[str] = None
    status: Optional[str] = None
    period: Optional[str] = None
    from_: Optional[str] = Field(None, alias="from")
    to: Optional[str] = Field(None, alias="to")
    limit: int = Field(20, ge=1, le=200)
    offset: int = Field(0, ge=0)
    index: Optional[int] = Field(None, ge=0)

    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True)

class MetricsRequest(BaseModel):
    range: Optional[str] = None
    bucket: Optional[str] = None

    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True)

class ActiveJobsRequest(BaseModel):
    stage: Optional[str] = None
    limit: int = Field(100, ge=1, le=500)

    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True)