"""
Pydantic models for the User Articles API.
Backed by video_articles + videos + channels + topics tables.
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class ArticleSpeaker(BaseModel):
    """Identified speaker with role."""
    name: str
    role: str = ""
    label: str = ""


class ArticleListItem(BaseModel):
    """Single article in the articles list."""
    article_id: int
    yt_video_id: str = Field(..., description="YouTube video ID")
    title: str = Field(..., description="Article headline")
    summary: str = Field("", description="1-2 sentence article preview")
    thumbnail_url: str | None = Field(None, description="Video thumbnail URL")
    channel_name: str | None = Field(None, description="Source channel name")
    tags: list[str] = Field(default_factory=list, description="Article topic tags")
    categories: list[str] = Field(default_factory=list, description="Video categories")
    speaker_names: list[str] = Field(default_factory=list, description="Speakers mentioned")
    like_count: int = Field(0, description="Total likes on this article")
    comment_count: int = Field(0, description="Total comments on this article")
    view_count: int = Field(0, description="YouTube video view count")
    is_liked: bool = Field(False, description="Whether the current user liked this article")
    is_bookmarked: bool = Field(False, description="Whether the current user bookmarked this article")
    published_at: datetime | None = Field(None, description="Original video publish date")
    created_at: datetime | None = None
    channel_score: float | None = Field(None, description="Channel total score (0-100)")
    subscriber_count: int | None = Field(None, description="Estimated subscriber count")
    trust_tag: str | None = Field(None, description="Channel trust tag (trusted/reliable/mixed/dubious/untrusted)")
    source: str = Field(
        ...,
        description=(
            "Origin of this article as stored in video_articles.source: "
            "'transcription' (full diarized pipeline) or 'srt' (subtitle-derived stop-gap). "
            "Frontend can use this to render a badge."
        ),
    )

    model_config = {"populate_by_name": True}


class ArticleDetailResponse(BaseModel):
    """Full article detail for a single video."""
    article_id: int
    yt_video_id: str
    title: str
    summary: str = Field("", description="1-2 sentence article preview")
    body: str = Field(..., description="Full article body in Markdown")
    thumbnail_url: str | None = Field(None, description="Video thumbnail URL")
    channel_name: str | None = None
    channel_hint: str = Field("", description="Source attribution line, e.g. 'Shared on TechPod'")
    key_takeaways: list[str] = Field(default_factory=list, description="3-5 key takeaway bullet points")
    tags: list[str] = Field(default_factory=list, description="Article topic tags")
    speakers: list[ArticleSpeaker] = Field(default_factory=list, description="Identified speakers with roles")
    speaker_map: dict = Field(default_factory=dict, description="Speaker label to name mapping")
    categories: list[str] = Field(default_factory=list)
    topics: list[str] = Field(default_factory=list, description="Topic titles from the video")
    published_at: datetime | None = None
    like_count: int = Field(0, description="Total likes on this article")
    comment_count: int = Field(0, description="Total comments on this article")
    share_count: int = Field(0, description="Total shares of this article")
    bookmark_count: int = Field(0, description="Total bookmarks on this article")
    view_count: int = Field(0, description="YouTube video view count")
    is_liked: bool = Field(False, description="Whether the current user liked this article")
    is_bookmarked: bool = Field(False, description="Whether the current user bookmarked this article")
    estimated_read_time_minutes: int = Field(0, description="Estimated reading time in minutes")
    created_at: datetime | None = None
    updated_at: datetime | None = None
    source: str = Field(
        ...,
        description=(
            "Origin of this article as stored in video_articles.source: "
            "'transcription' (full diarized pipeline) or 'srt' (subtitle-derived stop-gap)."
        ),
    )

    model_config = {"populate_by_name": True}


class ArticleListResponse(BaseModel):
    """Returned by GET /user-app/feeds/articles."""
    items: list[ArticleListItem]
    total: int
    limit: int
    offset: int

    model_config = {"populate_by_name": True}


class RelatedArticlesResponse(BaseModel):
    """Returned by GET /user-app/feeds/articles/{article_id}/related.

    Three rails grouped by relationship type. Each rail is capped at `limit`
    (default 6). Articles may appear in multiple rails.
    """
    more_from_channel: list[ArticleListItem] = Field(
        default_factory=list,
        description="Other articles from the same YouTube channel, newest first.",
    )
    from_same_speakers: list[ArticleListItem] = Field(
        default_factory=list,
        description="Articles featuring at least one of the same speakers (different channel), ranked by shared-speaker count then recency.",
    )
    similar_topics: list[ArticleListItem] = Field(
        default_factory=list,
        description="Articles sharing at least one system topic (different channel), ranked by shared-topic count then recency.",
    )

    model_config = {"populate_by_name": True}
