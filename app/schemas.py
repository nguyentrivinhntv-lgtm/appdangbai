import datetime
from typing import Optional, List, Literal
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator


def _normalize_utc(dt: Optional[datetime.datetime]) -> Optional[datetime.datetime]:
    """Convert timezone-aware datetimes to naive UTC to match DB storage."""
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return dt


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=6, max_length=128)


class UserOut(BaseModel):
    id: int
    email: EmailStr
    created_at: Optional[datetime.datetime] = None

    class Config:
        from_attributes = True


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class SocialAccountOut(BaseModel):
    id: int
    platform: str = "facebook"
    fb_page_id: str
    page_name: Optional[str] = None
    is_active: bool
    created_at: Optional[datetime.datetime] = None

    class Config:
        from_attributes = True


class SocialAccountUpdate(BaseModel):
    is_active: bool


class PostCreate(BaseModel):
    caption: Optional[str] = None
    media_type: Literal["text", "image", "video", "link"] = "text"
    media_path: Optional[str] = None
    media_paths: List[str] = Field(default_factory=list)
    link_url: Optional[str] = None
    scheduled_at: Optional[datetime.datetime] = None
    tiktok_consent: bool = False
    tiktok_privacy_level: Optional[Literal["SELF_ONLY"]] = None
    tiktok_allow_comment: bool = False
    tiktok_allow_duet: bool = False
    tiktok_allow_stitch: bool = False
    tiktok_disclose_commercial: bool = False
    tiktok_brand_content: bool = False
    tiktok_brand_organic: bool = False
    is_draft: bool = False
    target_account_ids: List[int] = Field(default_factory=list)

    @field_validator("scheduled_at")
    @classmethod
    def normalize_scheduled_at(cls, v: Optional[datetime.datetime]) -> Optional[datetime.datetime]:
        return _normalize_utc(v)

    @model_validator(mode="after")
    def validate_post(self):
        if not self.is_draft and not self.target_account_ids:
            raise ValueError("Select at least one target Page to publish or schedule.")
        all_media = [m for m in self.media_paths if m]
        if self.media_path and self.media_path not in all_media:
            all_media.insert(0, self.media_path)
        if not self.is_draft:
            has_caption = bool(self.caption and self.caption.strip())
            has_media = bool(all_media)
            has_link = bool(self.link_url and self.link_url.strip())
            if not (has_caption or has_media or has_link):
                raise ValueError("Post must contain a caption, media, or link.")
        return self


class PostUpdate(BaseModel):
    caption: Optional[str] = None
    media_type: Optional[Literal["text", "image", "video", "link"]] = None
    media_path: Optional[str] = None
    media_paths: Optional[List[str]] = None
    link_url: Optional[str] = None
    scheduled_at: Optional[datetime.datetime] = None
    tiktok_consent: Optional[bool] = None
    tiktok_privacy_level: Optional[Literal["SELF_ONLY"]] = None
    tiktok_allow_comment: Optional[bool] = None
    tiktok_allow_duet: Optional[bool] = None
    tiktok_allow_stitch: Optional[bool] = None
    tiktok_disclose_commercial: Optional[bool] = None
    tiktok_brand_content: Optional[bool] = None
    tiktok_brand_organic: Optional[bool] = None
    is_draft: Optional[bool] = None
    target_account_ids: Optional[List[int]] = None

    @field_validator("scheduled_at")
    @classmethod
    def normalize_scheduled_at(cls, v: Optional[datetime.datetime]) -> Optional[datetime.datetime]:
        return _normalize_utc(v)


class PostTargetOut(BaseModel):
    id: int
    social_account_id: int
    fb_page_id: Optional[str] = None
    page_name: Optional[str] = None
    platform: str = "facebook"
    fb_post_id: Optional[str] = None
    status: str
    error_message: Optional[str] = None
    published_at: Optional[datetime.datetime] = None

    class Config:
        from_attributes = True


class PostOut(BaseModel):
    id: int
    caption: Optional[str] = None
    media_type: str
    media_path: Optional[str] = None
    media_paths: List[str] = Field(default_factory=list)
    link_url: Optional[str] = None
    scheduled_at: Optional[datetime.datetime] = None
    tiktok_consent: bool = False
    tiktok_privacy_level: Optional[str] = None
    tiktok_allow_comment: bool = False
    tiktok_allow_duet: bool = False
    tiktok_allow_stitch: bool = False
    tiktok_disclose_commercial: bool = False
    tiktok_brand_content: bool = False
    tiktok_brand_organic: bool = False
    status: str
    created_at: Optional[datetime.datetime] = None
    updated_at: Optional[datetime.datetime] = None
    targets: List[PostTargetOut] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def extract_media_paths(cls, data):
        if isinstance(data, dict):
            return data
        # ORM object conversion
        media_urls = getattr(data, "media_urls", None)
        if media_urls is not None:
            return {
                "id": data.id,
                "caption": data.caption,
                "media_type": data.media_type.value if hasattr(data.media_type, "value") else data.media_type,
                "media_path": data.media_path,
                "media_paths": media_urls,
                "link_url": getattr(data, "link_url", None),
                "scheduled_at": data.scheduled_at,
                "tiktok_consent": getattr(data, "tiktok_consent", False),
                "tiktok_privacy_level": getattr(data, "tiktok_privacy_level", None),
                "tiktok_allow_comment": getattr(data, "tiktok_allow_comment", False),
                "tiktok_allow_duet": getattr(data, "tiktok_allow_duet", False),
                "tiktok_allow_stitch": getattr(data, "tiktok_allow_stitch", False),
                "tiktok_disclose_commercial": getattr(data, "tiktok_disclose_commercial", False),
                "tiktok_brand_content": getattr(data, "tiktok_brand_content", False),
                "tiktok_brand_organic": getattr(data, "tiktok_brand_organic", False),
                "status": data.status.value if hasattr(data.status, "value") else data.status,
                "created_at": data.created_at,
                "updated_at": getattr(data, "updated_at", None),
                "targets": data.targets,
            }
        return data

    class Config:
        from_attributes = True


class PostStatsOut(BaseModel):
    total: int
    draft: int
    scheduled: int
    publishing: int
    published: int
    partial: int
    failed: int
    active_pages: int


class AutoReplyRuleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    social_account_id: Optional[int] = None
    fb_post_id: Optional[str] = None
    trigger_source: Literal["both", "comment", "messenger"] = "both"
    keywords: str = ""
    reply_comment: Optional[str] = None
    private_message: Optional[str] = None
    quick_replies: Optional[str] = None
    is_active: bool = True

    @model_validator(mode="after")
    def validate_reply_action(self):
        has_comment = bool(self.reply_comment and self.reply_comment.strip())
        has_pm = bool(self.private_message and self.private_message.strip())
        if not (has_comment or has_pm):
            raise ValueError("Vui lòng nhập ít nhất nội dung trả lời bình luận hoặc tin nhắn Messenger.")
        return self


class AutoReplyRuleUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    social_account_id: Optional[int] = None
    fb_post_id: Optional[str] = None
    trigger_source: Optional[Literal["both", "comment", "messenger"]] = None
    keywords: Optional[str] = None
    reply_comment: Optional[str] = None
    private_message: Optional[str] = None
    quick_replies: Optional[str] = None
    is_active: Optional[bool] = None


class AutoReplyRuleOut(BaseModel):
    id: int
    name: str
    social_account_id: Optional[int] = None
    page_name: Optional[str] = None
    fb_post_id: Optional[str] = None
    trigger_source: str = "both"
    keywords: str
    reply_comment: Optional[str] = None
    private_message: Optional[str] = None
    quick_replies: Optional[str] = None
    is_active: bool
    created_at: Optional[datetime.datetime] = None

    class Config:
        from_attributes = True


class AutoReplyLogOut(BaseModel):
    id: int
    rule_id: Optional[int] = None
    rule_name: Optional[str] = None
    social_account_id: Optional[int] = None
    page_name: Optional[str] = None
    fb_post_id: Optional[str] = None
    fb_comment_id: Optional[str] = None
    commenter_name: Optional[str] = None
    source: str = "comment"
    comment_text: Optional[str] = None
    comment_reply_sent: Optional[str] = None
    private_message_sent: Optional[str] = None
    quick_replies_sent: Optional[str] = None
    status: str
    error_message: Optional[str] = None
    created_at: Optional[datetime.datetime] = None

    class Config:
        from_attributes = True


class ChatbotSimulateRequest(BaseModel):
    comment_text: str = Field(min_length=1)
    source: Literal["comment", "messenger"] = "messenger"
    social_account_id: Optional[int] = None
    fb_post_id: Optional[str] = None
    commenter_name: str = "Khách hàng thử nghiệm"
    save_log: bool = True


class ChatbotAISettingsUpdate(BaseModel):
    is_enabled: bool = False
    provider: str = "gemini"  # gemini | openai | groq | deepseek | openrouter | ollama | custom
    api_base_url: Optional[str] = None
    model: str = "gemini-2.5-flash"
    api_key: Optional[str] = None
    clear_api_key: bool = False
    system_prompt: Optional[str] = None
    reply_mode: Literal["fallback", "always"] = "fallback"
    default_quick_replies: Optional[str] = None


class ChatbotAISettingsOut(BaseModel):
    is_enabled: bool = False
    provider: str = "gemini"
    api_base_url: Optional[str] = None
    model: str = "gemini-2.5-flash"
    has_api_key: bool = False
    api_key_masked: Optional[str] = None
    system_prompt: Optional[str] = None
    reply_mode: str = "fallback"
    default_quick_replies: Optional[str] = None


class ChatbotAITestRequest(BaseModel):
    message: str = Field(min_length=1)
    source: Literal["comment", "messenger"] = "messenger"
    commenter_name: str = "bạn"
    profile_id: Optional[int] = None


class TikTokAIContentRequest(BaseModel):
    idea: str = Field(min_length=1, max_length=5000)
    mode: Literal["caption", "script", "shorten"] = "caption"
    profile_id: Optional[int] = None


class ChatbotAIProfileCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    provider: str = "gemini"
    api_base_url: Optional[str] = None
    model: str = "gemini-2.5-flash"
    api_key: Optional[str] = None
    priority: int = 1
    is_active: bool = True


class ChatbotAIProfileUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=128)
    provider: Optional[str] = None
    api_base_url: Optional[str] = None
    model: Optional[str] = None
    api_key: Optional[str] = None
    clear_api_key: bool = False
    priority: Optional[int] = None
    is_active: Optional[bool] = None


class ChatbotAIProfileOut(BaseModel):
    id: int
    name: str
    provider: str
    api_base_url: Optional[str] = None
    model: str
    has_api_key: bool = False
    api_key_masked: Optional[str] = None
    priority: int = 1
    is_active: bool = True
    created_at: Optional[datetime.datetime] = None

    class Config:
        from_attributes = True


OrderStatusLiteral = Literal["pending", "confirmed", "shipping", "completed", "cancelled"]


class CustomerOrderCreate(BaseModel):
    social_account_id: Optional[int] = None
    source: Literal["comment", "messenger"] = "comment"
    customer_name: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    product_summary: Optional[str] = None
    quantity: int = Field(default=1, ge=1, le=9999)
    raw_message: Optional[str] = None
    note: Optional[str] = None
    status: OrderStatusLiteral = "pending"


class CustomerOrderUpdate(BaseModel):
    customer_name: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    product_summary: Optional[str] = None
    quantity: Optional[int] = Field(default=None, ge=1, le=9999)
    note: Optional[str] = None
    status: Optional[OrderStatusLiteral] = None


class CustomerOrderOut(BaseModel):
    id: int
    social_account_id: Optional[int] = None
    page_name: Optional[str] = None
    log_id: Optional[int] = None
    fb_post_id: Optional[str] = None
    fb_comment_id: Optional[str] = None
    source: str = "comment"
    customer_id: Optional[str] = None
    customer_name: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    product_summary: Optional[str] = None
    quantity: int = 1
    raw_message: Optional[str] = None
    note: Optional[str] = None
    confidence: str = "high"
    detected_by: str = "ai"
    status: str = "pending"
    created_at: Optional[datetime.datetime] = None
    updated_at: Optional[datetime.datetime] = None

    class Config:
        from_attributes = True
