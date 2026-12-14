"""
Pydantic models for the System Topics API.
Backed by system_topics + video_system_topic_mappings tables.
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class SystemTopicItem(BaseModel):
    """Single system topic."""
    id: int
    name: str
    slug: str
    description: Optional[str] = None
    icon: Optional[str] = None
    sort_order: int = 0
    active: bool = True
    time_sensitive: bool = False
    freshness_days: int = 90
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = {"populate_by_name": True}


class SystemTopicListResponse(BaseModel):
    """Returned by GET /system-topics."""
    ok: bool = True
    items: list[SystemTopicItem]


class SystemTopicCreateRequest(BaseModel):
    """Body for POST /system-topics."""
    name: str = Field(..., min_length=2, max_length=100)
    description: Optional[str] = None
    icon: Optional[str] = None
    sort_order: int = 0
    active: bool = True
    time_sensitive: bool = False
    freshness_days: int = Field(90, ge=1, le=365)


class SystemTopicUpdateRequest(BaseModel):
    """Body for PATCH /system-topics/{id}."""
    name: Optional[str] = None
    description: Optional[str] = None
    icon: Optional[str] = None
    sort_order: Optional[int] = None
    active: Optional[bool] = None
    time_sensitive: Optional[bool] = None
    freshness_days: Optional[int] = None


class SuggestedSystemTopicItem(BaseModel):
    """Single suggested system topic."""
    id: int
    name: str
    suggested_by: str
    source_video_id: Optional[str] = None
    reason: Optional[str] = None
    status: str
    reviewed_by: Optional[str] = None
    reviewed_at: Optional[datetime] = None
    created_at: Optional[datetime] = None


class SuggestedTopicListResponse(BaseModel):
    """Returned by GET /system-topics/suggested."""
    ok: bool = True
    items: list[SuggestedSystemTopicItem]
    total: int


class VideoSystemTopicItem(BaseModel):
    """Video-to-system-topic mapping."""
    yt_video_id: str
    system_topic_id: int
    system_topic_name: str
    system_topic_slug: str
    confidence: float
    mapped_by: str


class ArticleItem(BaseModel):
    """Single video/article under a system topic."""
    yt_video_id: str
    title: str
    published_at: Optional[str] = None
    thumbnail_url: Optional[str] = None
    summary: Optional[str] = None
    key_insights: Optional[list[str]] = None
    confidence: float = 0.0


class ArticleListResponse(BaseModel):
    """Returned by GET /system-topics/{slug}/videos."""
    ok: bool = True
    items: list[ArticleItem]
    total: int


# ---------------------------------------------------------------------------
# Admin: overview + video listing per topic
# ---------------------------------------------------------------------------

class SystemTopicOverviewItem(BaseModel):
    """System topic with aggregated video count."""
    id: int
    name: str
    slug: str
    description: Optional[str] = None
    icon: Optional[str] = None
    sort_order: int = 0
    active: bool = True
    time_sensitive: bool = False
    freshness_days: int = 90
    video_count: int = 0
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class SystemTopicOverviewResponse(BaseModel):
    """Returned by GET /admin/system-topics/overview."""
    ok: bool = True
    items: list[SystemTopicOverviewItem]
    total_videos_mapped: int = 0


class AdminVideoMappingItem(BaseModel):
    """Single video mapped to a system topic — admin-level detail."""
    yt_video_id: str
    title: str
    published_at: Optional[str] = None
    thumbnail_url: Optional[str] = None
    channel_name: Optional[str] = None
    yt_channel_id: Optional[str] = None
    confidence: float = 0.0
    mapped_by: str = "llm"
    mapped_at: Optional[str] = None


class AdminVideoMappingListResponse(BaseModel):
    """Returned by GET /admin/system-topics/{topic_id}/videos."""
    ok: bool = True
    topic: Optional[SystemTopicItem] = None
    items: list[AdminVideoMappingItem]
    total: int
