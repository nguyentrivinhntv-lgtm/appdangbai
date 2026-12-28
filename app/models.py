import enum
import json
import datetime
from sqlalchemy import (
    Column, Integer, String, Text, DateTime, ForeignKey, Enum, Boolean, UniqueConstraint
)
from sqlalchemy.orm import relationship
from app.database import Base


class PostStatus(str, enum.Enum):
    draft = "draft"
    scheduled = "scheduled"
    publishing = "publishing"
    published = "published"
    partial = "partial"
    failed = "failed"


class MediaType(str, enum.Enum):
    text = "text"
    image = "image"
    video = "video"
    link = "link"


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    hashed_password = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    social_accounts = relationship("SocialAccount", back_populates="owner", cascade="all, delete-orphan")
    posts = relationship("Post", back_populates="owner", cascade="all, delete-orphan")


class SocialAccount(Base):
    """One connected social account belonging to a user."""
    __tablename__ = "social_accounts"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    platform = Column(String(20), nullable=False, default="facebook")
    fb_page_id = Column(String(64), nullable=False)
    page_name = Column(String(255))
    # Fernet-encrypted access token (Facebook Page or TikTok user).
    encrypted_page_token = Column(Text, nullable=False)
    encrypted_refresh_token = Column(Text, nullable=True)
    token_expires_at = Column(DateTime, nullable=True)
    refresh_token_expires_at = Column(DateTime, nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    owner = relationship("User", back_populates="social_accounts")
    targets = relationship("PostTarget", back_populates="account", cascade="all, delete-orphan")


class Post(Base):
    __tablename__ = "posts"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    caption = Column(Text, nullable=True)
    media_type = Column(Enum(MediaType, native_enum=False, length=20), default=MediaType.text)
    media_path = Column(String(500), nullable=True)   # primary media URL/path
    media_paths = Column(Text, nullable=True)         # JSON list of media URLs/paths
    link_url = Column(String(1000), nullable=True)    # optional link URL
    scheduled_at = Column(DateTime, nullable=True)    # UTC naive; null = post immediately (unless draft)
    tiktok_consent = Column(Boolean, default=False, nullable=False)
    tiktok_privacy_level = Column(String(32), nullable=True)
    tiktok_allow_comment = Column(Boolean, default=False, nullable=False)
    tiktok_allow_duet = Column(Boolean, default=False, nullable=False)
    tiktok_allow_stitch = Column(Boolean, default=False, nullable=False)
    tiktok_disclose_commercial = Column(Boolean, default=False, nullable=False)
    tiktok_brand_content = Column(Boolean, default=False, nullable=False)
    tiktok_brand_organic = Column(Boolean, default=False, nullable=False)
    status = Column(Enum(PostStatus, native_enum=False, length=20), default=PostStatus.draft)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)

    owner = relationship("User", back_populates="posts")
    targets = relationship("PostTarget", back_populates="post", cascade="all, delete-orphan")

    @property
    def media_urls(self) -> list[str]:
        if self.media_paths:
            try:
                parsed = json.loads(self.media_paths)
                if isinstance(parsed, list):
                    return [str(x) for x in parsed if x]
            except (ValueError, TypeError):
                pass
        return [self.media_path] if self.media_path else []


class PostTarget(Base):
    """Join between a Post and a social account it should be published to."""
    __tablename__ = "post_targets"

    id = Column(Integer, primary_key=True)
    post_id = Column(Integer, ForeignKey("posts.id"), nullable=False)
    social_account_id = Column(Integer, ForeignKey("social_accounts.id"), nullable=False)
    fb_post_id = Column(String(128), nullable=True)
    status = Column(Enum(PostStatus, native_enum=False, length=20), default=PostStatus.scheduled)
    error_message = Column(Text, nullable=True)
    published_at = Column(DateTime, nullable=True)

    post = relationship("Post", back_populates="targets")
    account = relationship("SocialAccount", back_populates="targets")

    @property
    def fb_page_id(self) -> str | None:
        return self.account.fb_page_id if self.account else None

    @property
    def page_name(self) -> str | None:
        return self.account.page_name if self.account else None

    @property
    def platform(self) -> str:
        return self.account.platform if self.account else "facebook"


class AutoReplyRule(Base):
    """Keyword-based auto-reply rule for Facebook Page post comments."""
    __tablename__ = "auto_reply_rules"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    social_account_id = Column(Integer, ForeignKey("social_accounts.id"), nullable=True)  # null = all Pages
    fb_post_id = Column(String(128), nullable=True)  # null = all posts
    name = Column(String(255), nullable=False)
    trigger_source = Column(String(20), default="both")  # both | comment | messenger
    keywords = Column(Text, default="")  # comma-separated; empty or '*' matches any comment/message
    reply_comment = Column(Text, nullable=True)
    private_message = Column(Text, nullable=True)
    quick_replies = Column(Text, nullable=True)  # comma-separated suggested questions (max 20 chars each)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    account = relationship("SocialAccount")

    @property
    def page_name(self) -> str | None:
        return self.account.page_name if self.account else None


class AutoReplyLog(Base):
    """Audit log of incoming comments handled (or simulated) by the auto-reply chatbot."""
    __tablename__ = "auto_reply_logs"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    rule_id = Column(Integer, ForeignKey("auto_reply_rules.id"), nullable=True)
    social_account_id = Column(Integer, ForeignKey("social_accounts.id"), nullable=True)
    fb_post_id = Column(String(128), nullable=True)
    fb_comment_id = Column(String(128), nullable=True, index=True)
    commenter_id = Column(String(64), nullable=True)
    commenter_name = Column(String(255), nullable=True)
    source = Column(String(20), default="comment")  # comment | messenger
    comment_text = Column(Text, nullable=True)
    comment_reply_sent = Column(Text, nullable=True)
    private_message_sent = Column(Text, nullable=True)
    quick_replies_sent = Column(Text, nullable=True)
    product_code_sent = Column(String(32), nullable=True)
    status = Column(String(32), default="replied")  # replied | simulated | skipped | failed
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    account = relationship("SocialAccount")
    rule = relationship("AutoReplyRule")

    @property
    def page_name(self) -> str | None:
        return self.account.page_name if self.account else None

    @property
    def rule_name(self) -> str | None:
        return self.rule.name if self.rule else None


class ChatbotAISettings(Base):
    """Per-user AI provider configuration for automatic comment & Messenger replies."""
    __tablename__ = "chatbot_ai_settings"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True, nullable=False)
    is_enabled = Column(Boolean, default=False)
    provider = Column(String(32), default="gemini")  # gemini | openai | custom
    api_base_url = Column(String(500), nullable=True)
    model = Column(String(128), default="gemini-2.5-flash")
    encrypted_api_key = Column(Text, nullable=True)
    system_prompt = Column(Text, nullable=True)
    reply_mode = Column(String(32), default="fallback")  # fallback | always
    default_quick_replies = Column(Text, nullable=True)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)


class ChatbotAIProfile(Base):
    """One saved AI provider key & model profile; chatbot tries active profiles in priority order."""
    __tablename__ = "chatbot_ai_profiles"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    name = Column(String(128), nullable=False)
    provider = Column(String(32), default="gemini")  # gemini | openai | groq | deepseek | openrouter | ollama | custom
    api_base_url = Column(String(500), nullable=True)
    model = Column(String(128), default="gemini-2.5-flash")
    encrypted_api_key = Column(Text, nullable=True)
    priority = Column(Integer, default=1)  # lower number = higher priority
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


class CustomerOrder(Base):
    """Purchase confirmation / order lead extracted by AI from comments or Messenger."""
    __tablename__ = "customer_orders"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    social_account_id = Column(Integer, ForeignKey("social_accounts.id"), nullable=True)
    log_id = Column(Integer, ForeignKey("auto_reply_logs.id"), nullable=True)
    fb_post_id = Column(String(128), nullable=True)
    fb_comment_id = Column(String(128), nullable=True, index=True)
    source = Column(String(20), default="comment")  # comment | messenger
    customer_id = Column(String(64), nullable=True)
    customer_name = Column(String(255), nullable=True)
    phone = Column(String(32), nullable=True)
    address = Column(Text, nullable=True)
    product_summary = Column(Text, nullable=True)
    quantity = Column(Integer, default=1)
    raw_message = Column(Text, nullable=True)
    note = Column(Text, nullable=True)
    confidence = Column(String(16), default="high")  # high | medium | low
    detected_by = Column(String(16), default="ai")  # ai | keyword | manual
    status = Column(String(24), default="pending")  # pending | confirmed | shipping | completed | cancelled
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)

    account = relationship("SocialAccount")

    @property
    def page_name(self) -> str | None:
        return self.account.page_name if self.account else None


class Product(Base):
    """Furniture product catalog entry imported from CHON_ANH_NOI_THAT.xlsx."""
    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("user_id", "code", name="uq_products_user_code"),
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    code = Column(String(32), nullable=False, index=True)
    category_code = Column(String(16), nullable=True, index=True)
    category = Column(String(128), nullable=True)
    line_name = Column(String(255), nullable=True)
    sample_name = Column(Text, nullable=True)
    image_filename = Column(String(255), nullable=True)
    image_url = Column(String(1000), nullable=True)
    note = Column(Text, nullable=True)
    is_selected = Column(Boolean, default=True, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    search_text = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)

    variants = relationship(
        "ProductVariant",
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="ProductVariant.sort_order.asc()",
    )


class ProductVariant(Base):
    """One size/price option for a product."""
    __tablename__ = "product_variants"

    id = Column(Integer, primary_key=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False, index=True)
    size = Column(String(128), nullable=True)
    price = Column(Integer, nullable=True)  # VND integer
    sort_order = Column(Integer, default=0, nullable=False)

    product = relationship("Product", back_populates="variants")
