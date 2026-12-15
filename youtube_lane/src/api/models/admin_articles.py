"""
Pydantic models for the Admin Articles API.
Backed by video_articles table.
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class AdminArticleItem(BaseModel):
    """Single article returned by admin endpoints."""
    article_id: int
    yt_video_id: str
    title: str
    summary: str = ""
    body: str
    key_takeaways: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    speakers: list[dict] = Field(default_factory=list)
    speaker_map: dict = Field(default_factory=dict)
    status: str = "completed"
    channel_name: str | None = None
    published_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    model_config = {"populate_by_name": True}


class AdminArticleListResponse(BaseModel):
    """Returned by GET /admin/articles."""
    ok: bool = True
    items: list[AdminArticleItem]
    total: int
    limit: int
    offset: int


class AdminArticleCreateRequest(BaseModel):
    """Body for POST /admin/articles."""
    yt_video_id: str = Field(..., min_length=1, max_length=11)
    title: str = Field(..., min_length=1, max_length=500)
    body: str = Field(..., min_length=1)
    speaker_map: dict = Field(default_factory=dict)
    status: str = Field("completed", pattern=r"^(completed|pending|failed)$")


class AdminArticleUpdateRequest(BaseModel):
    """Body for PATCH /admin/articles/{article_id}."""
    title: Optional[str] = Field(None, min_length=1, max_length=500)
    body: Optional[str] = Field(None, min_length=1)
    speaker_map: Optional[dict] = None
    status: Optional[str] = Field(None, pattern=r"^(completed|pending|failed)$")
