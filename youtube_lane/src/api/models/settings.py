from datetime import datetime
from typing import Optional, Any
from pydantic import BaseModel, ConfigDict, Field

class SettingRecord(BaseModel):
    key: str
    display_name: str = Field(..., alias="displayName")
    value: Optional[str] = None
    type: str
    options: Optional[Any] = None
    category: str
    visible: bool
    created_at: Optional[datetime] = Field(None, alias="createdAt")
    updated_at: Optional[datetime] = Field(None, alias="updatedAt")

    model_config = ConfigDict(populate_by_name=True)

class SettingCreateRequest(BaseModel):
    key: str
    display_name: str = Field(..., alias="displayName")
    value: Optional[Any] = None
    type: str
    options: Optional[Any] = None
    category: str = Field("General")
    visible: bool = False

    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True)

class SettingUpdateRequest(BaseModel):
    display_name: Optional[str] = Field(None, alias="displayName")
    value: Optional[Any] = None
    type: Optional[str] = None
    options: Optional[Any] = None
    category: Optional[str] = None
    visible: Optional[bool] = None

    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True)

# Constants for settings
ALLOWED_SETTING_TYPES = {"text", "password", "dropdown", "cron", "number", "boolean"}

# Mapping of DB setting keys -> config.jobs.* keys
SETTING_TO_CONFIG_KEY = {
    "SUBSCRIPTIONS_DAILY_CRON": "subscriptions_daily",
    "HOME_RECS_DAILY_CRON": "home_recs_daily",
    "KEYWORD_RECS_DAILY_CRON": "keywords_daily",
}