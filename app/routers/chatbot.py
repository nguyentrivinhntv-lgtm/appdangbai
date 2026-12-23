import os
import hmac
import hashlib
import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, BackgroundTasks
from sqlalchemy.orm import Session, joinedload

from app.database import get_db, SessionLocal
from app import models, schemas, security, facebook_service, ai_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chatbot", tags=["chatbot"])
webhook_router = APIRouter(prefix="/webhooks", tags=["webhooks"])

FB_WEBHOOK_VERIFY_TOKEN = os.getenv("FB_WEBHOOK_VERIFY_TOKEN", "fb_autopost_verify_token")
FB_APP_SECRET = os.getenv("FB_APP_SECRET", "")


def _mask_key(raw_key: Optional[str]) -> Optional[str]:
    if not raw_key:
        return None
    if len(raw_key) <= 8:
        return "*" * len(raw_key)
    return f"{raw_key[:4]}...{raw_key[-4:]}"


def _get_ai_settings(db: Session, user_id: int) -> Optional[models.ChatbotAISettings]:
    return db.query(models.ChatbotAISettings).filter_by(user_id=user_id).first()


def _try_ai_reply(
    db: Session,
    user_id: int,
    user_message: str,
    source: str,
    commenter_name: Optional[str],
) -> Optional[dict]:
    settings = _get_ai_settings(db, user_id)
    if not settings or not settings.is_enabled or not settings.encrypted_api_key:
        return None
    try:
        api_key = security.decrypt_token(settings.encrypted_api_key)
        return ai_service.generate_chatbot_reply(
            provider=settings.provider,
            api_key=api_key,
            model=settings.model,
            system_prompt=settings.system_prompt,
            user_message=user_message,
            source=source,
            commenter_name=commenter_name,
            api_base_url=settings.api_base_url,
            fallback_quick_replies=_parse_quick_replies(settings.default_quick_replies),
        )
    except Exception as e:
        logger.warning("AI reply failed for user %s: %s", user_id, e)
        return None


def _render_template(template: Optional[str], commenter_name: Optional[str]) -> Optional[str]:
    if not template or not template.strip():
        return None
    name = (commenter_name or "bạn").strip()
    return template.replace("{name}", name)


def _parse_quick_replies(raw: Optional[str]) -> list[str]:
    if not raw:
        return []
    return [q.strip() for q in raw.split(",") if q.strip()][:13]


def _match_rule(
    rules: list[models.AutoReplyRule],
    comment_text: str,
    social_account_id: Optional[int] = None,
    fb_post_id: Optional[str] = None,
    source: str = "comment",
) -> Optional[models.AutoReplyRule]:
    """Return the first active rule matching source, Page, Post, and keyword criteria."""
    text_lower = (comment_text or "").lower().strip()
    for rule in rules:
        if not rule.is_active:
            continue
        rule_source = (rule.trigger_source or "both").lower()
        if rule_source != "both" and rule_source != source:
            continue
        if rule.social_account_id is not None and rule.social_account_id != social_account_id:
            continue
        if source == "comment" and rule.fb_post_id and rule.fb_post_id.strip():
            if not fb_post_id or rule.fb_post_id.strip() != fb_post_id.strip():
                continue

        raw_kw = (rule.keywords or "").strip()
        if not raw_kw or raw_kw == "*":
            return rule

        keywords = [k.strip().lower() for k in raw_kw.split(",") if k.strip()]
        if any(kw in text_lower for kw in keywords):
            return rule
    return None


def _verify_hub_signature(raw_body: bytes, signature_header: Optional[str]) -> bool:
    if not FB_APP_SECRET or not signature_header:
        return True  # Skip signature check if app secret or header is absent (e.g. local test)
    if not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(
        FB_APP_SECRET.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature_header)


def process_comment_event(
    fb_page_id: str,
    fb_post_id: Optional[str],
    fb_comment_id: str,
    commenter_id: Optional[str],
    commenter_name: Optional[str],
    comment_text: str,
) -> None:
    """Process a single incoming Facebook comment event against matching Page rules."""
    db = SessionLocal()
    try:
        # Ignore comments posted by the Page itself
        if commenter_id and commenter_id == fb_page_id:
            return

        # Deduplicate: never reply twice to the same comment
        if fb_comment_id:
            existing = db.query(models.AutoReplyLog).filter_by(fb_comment_id=fb_comment_id).first()
            if existing:
                return

        accounts = (
            db.query(models.SocialAccount)
            .filter_by(fb_page_id=fb_page_id, is_active=True)
            .all()
        )
        if not accounts:
            return

        for account in accounts:
            ai_cfg = _get_ai_settings(db, account.user_id)
            use_ai_first = bool(ai_cfg and ai_cfg.is_enabled and ai_cfg.encrypted_api_key and ai_cfg.reply_mode == "always")

            rules = (
                db.query(models.AutoReplyRule)
                .filter_by(user_id=account.user_id, is_active=True)
                .order_by(models.AutoReplyRule.created_at.asc())
                .all()
            )
            matched = _match_rule(
                rules=rules,
                comment_text=comment_text,
                social_account_id=account.id,
                fb_post_id=fb_post_id,
                source="comment",
            )

            ai_result = None
            if use_ai_first or not matched:
                ai_result = _try_ai_reply(
                    db=db,
                    user_id=account.user_id,
                    user_message=comment_text,
                    source="comment",
                    commenter_name=commenter_name,
                )

            if ai_result:
                reply_msg = ai_result["reply"]
                private_msg = ai_result["reply"]
                quick_replies = ai_result.get("quick_replies") or []
                matched_id = None
            elif matched:
                reply_msg = _render_template(matched.reply_comment, commenter_name)
                private_msg = _render_template(matched.private_message, commenter_name)
                quick_replies = _parse_quick_replies(matched.quick_replies)
                matched_id = matched.id
            else:
                continue

            sent_comment_reply = None
            sent_private_reply = None
            errors = []

            try:
                page_token = security.decrypt_token(account.encrypted_page_token)
                if reply_msg:
                    try:
                        facebook_service.reply_to_comment(fb_comment_id, page_token, reply_msg)
                        sent_comment_reply = reply_msg
                    except facebook_service.FacebookAPIError as e:
                        errors.append(f"Comment reply error: {e}")
                if private_msg and (matched_id is not None or (ai_result and os.getenv("AI_SEND_PRIVATE_REPLY_ON_COMMENT", "false").lower() == "true")):
                    try:
                        facebook_service.send_private_reply(
                            fb_page_id,
                            fb_comment_id,
                            page_token,
                            private_msg,
                            quick_replies=quick_replies,
                        )
                        sent_private_reply = private_msg
                    except facebook_service.FacebookAPIError as e:
                        errors.append(f"Private reply error: {e}")
            except Exception as e:
                errors.append(f"Unexpected error: {e}")

            status = "replied" if (sent_comment_reply or sent_private_reply) else "failed"
            if errors and (sent_comment_reply or sent_private_reply):
                status = "partial"

            log = models.AutoReplyLog(
                user_id=account.user_id,
                rule_id=matched_id,
                social_account_id=account.id,
                fb_post_id=fb_post_id,
                fb_comment_id=fb_comment_id,
                commenter_id=commenter_id,
                commenter_name=commenter_name,
                source="comment",
                comment_text=comment_text,
                comment_reply_sent=sent_comment_reply,
                private_message_sent=sent_private_reply,
                quick_replies_sent=", ".join(quick_replies) if (sent_private_reply and quick_replies) else None,
                status=status,
                error_message="; ".join(errors) if errors else None,
            )
            db.add(log)
            db.commit()
    except Exception:
        logger.exception("Error processing Facebook comment webhook")
    finally:
        db.close()


def process_messenger_event(
    fb_page_id: str,
    sender_psid: str,
    message_id: str,
    message_text: str,
) -> None:
    """Process an incoming Messenger message / Quick Reply tap and reply with Quick Replies."""
    db = SessionLocal()
    try:
        if not sender_psid or sender_psid == fb_page_id:
            return

        if message_id:
            existing = db.query(models.AutoReplyLog).filter_by(fb_comment_id=message_id).first()
            if existing:
                return

        accounts = (
            db.query(models.SocialAccount)
            .filter_by(fb_page_id=fb_page_id, is_active=True)
            .all()
        )
        if not accounts:
            return

        for account in accounts:
            ai_cfg = _get_ai_settings(db, account.user_id)
            use_ai_first = bool(ai_cfg and ai_cfg.is_enabled and ai_cfg.encrypted_api_key and ai_cfg.reply_mode == "always")

            rules = (
                db.query(models.AutoReplyRule)
                .filter_by(user_id=account.user_id, is_active=True)
                .order_by(models.AutoReplyRule.created_at.asc())
                .all()
            )
            matched = _match_rule(
                rules=rules,
                comment_text=message_text,
                social_account_id=account.id,
                source="messenger",
            )

            ai_result = None
            if use_ai_first or not matched:
                ai_result = _try_ai_reply(
                    db=db,
                    user_id=account.user_id,
                    user_message=message_text,
                    source="messenger",
                    commenter_name=None,
                )

            if ai_result:
                reply_text = ai_result["reply"]
                quick_replies = ai_result.get("quick_replies") or []
                matched_id = None
            elif matched:
                reply_text = _render_template(matched.private_message or matched.reply_comment, None)
                quick_replies = _parse_quick_replies(matched.quick_replies)
                matched_id = matched.id
            else:
                continue

            if not reply_text:
                continue

            sent_msg = None
            err_msg = None
            try:
                page_token = security.decrypt_token(account.encrypted_page_token)
                facebook_service.send_messenger_message(
                    page_id=fb_page_id,
                    recipient_psid=sender_psid,
                    page_token=page_token,
                    message=reply_text,
                    quick_replies=quick_replies,
                )
                sent_msg = reply_text
            except facebook_service.FacebookAPIError as e:
                err_msg = f"Messenger reply error: {e}"
            except Exception as e:
                err_msg = f"Unexpected error: {e}"

            log = models.AutoReplyLog(
                user_id=account.user_id,
                rule_id=matched_id,
                social_account_id=account.id,
                fb_post_id=None,
                fb_comment_id=message_id,
                commenter_id=sender_psid,
                commenter_name=f"Messenger ({sender_psid[-6:]})",
                source="messenger",
                comment_text=message_text,
                comment_reply_sent=None,
                private_message_sent=sent_msg,
                quick_replies_sent=", ".join(quick_replies) if (sent_msg and quick_replies) else None,
                status="replied" if sent_msg else "failed",
                error_message=err_msg,
            )
            db.add(log)
            db.commit()
    except Exception:
        logger.exception("Error processing Facebook Messenger webhook")
    finally:
        db.close()


def poll_recent_comments(user_id: Optional[int] = None) -> dict:
    """
    Poll recent posts' comments for active Pages that have active auto-reply rules.
    Works even without Meta Webhooks / pages_manage_metadata, and deduplicates via fb_comment_id.
    """
    db = SessionLocal()
    checked_pages = 0
    replied_count = 0
    errors = []
    try:
        q = db.query(models.SocialAccount).filter_by(is_active=True)
        if user_id is not None:
            q = q.filter_by(user_id=user_id)
        accounts = q.all()

        for acc in accounts:
            has_rules = (
                db.query(models.AutoReplyRule)
                .filter_by(user_id=acc.user_id, is_active=True)
                .first()
            )
            if not has_rules:
                continue

            checked_pages += 1
            try:
                page_token = security.decrypt_token(acc.encrypted_page_token)
                comments = facebook_service.get_page_recent_comments(acc.fb_page_id, page_token)
            except Exception as e:
                errors.append(f"{acc.page_name}: {e}")
                continue

            for c in comments:
                cid = c["fb_comment_id"]
                if not cid or c["already_replied_by_page"]:
                    continue
                if c["commenter_id"] and c["commenter_id"] == acc.fb_page_id:
                    continue
                if db.query(models.AutoReplyLog).filter_by(fb_comment_id=cid).first():
                    continue

                process_comment_event(
                    fb_page_id=acc.fb_page_id,
                    fb_post_id=c["fb_post_id"],
                    fb_comment_id=cid,
                    commenter_id=c["commenter_id"],
                    commenter_name=c["commenter_name"],
                    comment_text=c["comment_text"],
                )
                replied_count += 1
    finally:
        db.close()

    return {
        "checked_pages": checked_pages,
        "processed_comments": replied_count,
        "errors": errors,
    }


# --- Authenticated Rule & Log APIs ---

@router.get("/ai-settings", response_model=schemas.ChatbotAISettingsOut)
def get_ai_settings(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    settings = _get_ai_settings(db, current_user.id)
    if not settings:
        return schemas.ChatbotAISettingsOut()

    masked = None
    has_key = bool(settings.encrypted_api_key)
    if has_key:
        try:
            masked = _mask_key(security.decrypt_token(settings.encrypted_api_key))
        except Exception:
            masked = "***"

    return schemas.ChatbotAISettingsOut(
        is_enabled=settings.is_enabled,
        provider=settings.provider or "gemini",
        api_base_url=settings.api_base_url,
        model=settings.model or "gemini-2.5-flash",
        has_api_key=has_key,
        api_key_masked=masked,
        system_prompt=settings.system_prompt,
        reply_mode=settings.reply_mode or "fallback",
        default_quick_replies=settings.default_quick_replies,
    )


@router.put("/ai-settings", response_model=schemas.ChatbotAISettingsOut)
def update_ai_settings(
    payload: schemas.ChatbotAISettingsUpdate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    settings = _get_ai_settings(db, current_user.id)
    if not settings:
        settings = models.ChatbotAISettings(user_id=current_user.id)
        db.add(settings)

    settings.is_enabled = payload.is_enabled
    settings.provider = payload.provider
    settings.api_base_url = payload.api_base_url.strip() if payload.api_base_url else None
    settings.model = payload.model.strip() or (
        "gemini-2.5-flash" if payload.provider == "gemini" else "gpt-4o-mini"
    )
    settings.system_prompt = payload.system_prompt.strip() if payload.system_prompt else None
    settings.reply_mode = payload.reply_mode
    settings.default_quick_replies = (
        payload.default_quick_replies.strip() if payload.default_quick_replies else None
    )

    if payload.clear_api_key:
        settings.encrypted_api_key = None
    elif payload.api_key and payload.api_key.strip():
        settings.encrypted_api_key = security.encrypt_token(payload.api_key.strip())

    db.commit()
    return get_ai_settings(db=db, current_user=current_user)


@router.post("/ai-test")
def test_ai_reply(
    payload: schemas.ChatbotAITestRequest,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    settings = _get_ai_settings(db, current_user.id)
    if not settings or not settings.encrypted_api_key:
        raise HTTPException(400, "Bạn chưa nhập và lưu API Key AI.")

    try:
        api_key = security.decrypt_token(settings.encrypted_api_key)
        res = ai_service.generate_chatbot_reply(
            provider=settings.provider,
            api_key=api_key,
            model=settings.model,
            system_prompt=settings.system_prompt,
            user_message=payload.message,
            source=payload.source,
            commenter_name=payload.commenter_name,
            api_base_url=settings.api_base_url,
            fallback_quick_replies=_parse_quick_replies(settings.default_quick_replies),
        )
        return {"ok": True, **res}
    except ai_service.AIServiceError as e:
        raise HTTPException(400, str(e))


@router.get("/webhook-info")
def webhook_info(current_user: models.User = Depends(security.get_current_user)):
    return {
        "callback_path": "/webhooks/facebook",
        "verify_token": FB_WEBHOOK_VERIFY_TOKEN,
        "required_permissions": [
            "pages_show_list",
            "pages_read_engagement",
            "pages_manage_posts",
            "pages_manage_engagement",
            "pages_messaging",
        ],
    }


@router.get("/rules", response_model=list[schemas.AutoReplyRuleOut])
def list_rules(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    return (
        db.query(models.AutoReplyRule)
        .options(joinedload(models.AutoReplyRule.account))
        .filter_by(user_id=current_user.id)
        .order_by(models.AutoReplyRule.created_at.desc())
        .all()
    )


@router.post("/rules", response_model=schemas.AutoReplyRuleOut)
def create_rule(
    payload: schemas.AutoReplyRuleCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    if payload.social_account_id is not None:
        acc = (
            db.query(models.SocialAccount)
            .filter_by(id=payload.social_account_id, user_id=current_user.id)
            .first()
        )
        if not acc:
            raise HTTPException(400, "Trang được chọn không hợp lệ")

    rule = models.AutoReplyRule(
        user_id=current_user.id,
        social_account_id=payload.social_account_id,
        fb_post_id=payload.fb_post_id.strip() if payload.fb_post_id else None,
        name=payload.name.strip(),
        trigger_source=payload.trigger_source,
        keywords=payload.keywords.strip(),
        reply_comment=payload.reply_comment.strip() if payload.reply_comment else None,
        private_message=payload.private_message.strip() if payload.private_message else None,
        quick_replies=payload.quick_replies.strip() if payload.quick_replies else None,
        is_active=payload.is_active,
    )
    db.add(rule)
    db.commit()
    return (
        db.query(models.AutoReplyRule)
        .options(joinedload(models.AutoReplyRule.account))
        .filter_by(id=rule.id)
        .first()
    )


@router.patch("/rules/{rule_id}", response_model=schemas.AutoReplyRuleOut)
def update_rule(
    rule_id: int,
    payload: schemas.AutoReplyRuleUpdate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    rule = (
        db.query(models.AutoReplyRule)
        .filter_by(id=rule_id, user_id=current_user.id)
        .first()
    )
    if not rule:
        raise HTTPException(404, "Không tìm thấy quy tắc")

    if payload.name is not None:
        rule.name = payload.name.strip()
    if payload.social_account_id is not None:
        acc = (
            db.query(models.SocialAccount)
            .filter_by(id=payload.social_account_id, user_id=current_user.id)
            .first()
        )
        if not acc:
            raise HTTPException(400, "Trang được chọn không hợp lệ")
        rule.social_account_id = payload.social_account_id
    if payload.fb_post_id is not None:
        rule.fb_post_id = payload.fb_post_id.strip() or None
    if payload.trigger_source is not None:
        rule.trigger_source = payload.trigger_source
    if payload.keywords is not None:
        rule.keywords = payload.keywords.strip()
    if payload.reply_comment is not None:
        rule.reply_comment = payload.reply_comment.strip() or None
    if payload.private_message is not None:
        rule.private_message = payload.private_message.strip() or None
    if payload.quick_replies is not None:
        rule.quick_replies = payload.quick_replies.strip() or None
    if payload.is_active is not None:
        rule.is_active = payload.is_active

    db.commit()
    return (
        db.query(models.AutoReplyRule)
        .options(joinedload(models.AutoReplyRule.account))
        .filter_by(id=rule.id)
        .first()
    )


@router.delete("/rules/{rule_id}")
def delete_rule(
    rule_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    rule = (
        db.query(models.AutoReplyRule)
        .filter_by(id=rule_id, user_id=current_user.id)
        .first()
    )
    if not rule:
        raise HTTPException(404, "Không tìm thấy quy tắc")
    db.delete(rule)
    db.commit()
    return {"deleted": True, "id": rule_id}


@router.get("/logs", response_model=list[schemas.AutoReplyLogOut])
def list_logs(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    return (
        db.query(models.AutoReplyLog)
        .options(joinedload(models.AutoReplyLog.account), joinedload(models.AutoReplyLog.rule))
        .filter_by(user_id=current_user.id)
        .order_by(models.AutoReplyLog.created_at.desc())
        .limit(limit)
        .all()
    )


@router.post("/simulate")
def simulate_comment(
    payload: schemas.ChatbotSimulateRequest,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    """Test which active rule matches a sample comment without calling Facebook Graph API."""
    rules = (
        db.query(models.AutoReplyRule)
        .filter_by(user_id=current_user.id, is_active=True)
        .order_by(models.AutoReplyRule.created_at.asc())
        .all()
    )
    matched = _match_rule(
        rules=rules,
        comment_text=payload.comment_text,
        social_account_id=payload.social_account_id,
        fb_post_id=payload.fb_post_id,
        source=payload.source,
    )

    if not matched:
        return {
            "matched": False,
            "message": "Không có quy tắc đang bật nào khớp với nội dung này.",
        }

    reply_msg = _render_template(matched.reply_comment, payload.commenter_name) if payload.source == "comment" else None
    private_msg = _render_template(matched.private_message or (matched.reply_comment if payload.source == "messenger" else None), payload.commenter_name)
    quick_replies = _parse_quick_replies(matched.quick_replies)

    if payload.save_log:
        log = models.AutoReplyLog(
            user_id=current_user.id,
            rule_id=matched.id,
            social_account_id=payload.social_account_id,
            fb_post_id=payload.fb_post_id,
            fb_comment_id=None,
            commenter_name=payload.commenter_name,
            source=payload.source,
            comment_text=payload.comment_text,
            comment_reply_sent=reply_msg,
            private_message_sent=private_msg,
            quick_replies_sent=", ".join(quick_replies) if quick_replies else None,
            status="simulated",
        )
        db.add(log)
        db.commit()

    return {
        "matched": True,
        "rule_id": matched.id,
        "rule_name": matched.name,
        "source": payload.source,
        "reply_comment": reply_msg,
        "private_message": private_msg,
        "quick_replies": quick_replies,
    }


@router.post("/poll-now")
def poll_now(current_user: models.User = Depends(security.get_current_user)):
    """Immediately scan recent comments on connected Pages and reply to matching ones."""
    return poll_recent_comments(user_id=current_user.id)


# --- Public Facebook Webhook Endpoints ---

@webhook_router.get("/facebook")
def verify_facebook_webhook(
    hub_mode: Optional[str] = Query(default=None, alias="hub.mode"),
    hub_verify_token: Optional[str] = Query(default=None, alias="hub.verify_token"),
    hub_challenge: Optional[str] = Query(default=None, alias="hub.challenge"),
):
    if hub_mode == "subscribe" and hub_verify_token == FB_WEBHOOK_VERIFY_TOKEN:
        return Response(content=hub_challenge or "", media_type="text/plain")
    raise HTTPException(403, "Invalid webhook verify token")


@webhook_router.post("/facebook")
async def receive_facebook_webhook(request: Request, background_tasks: BackgroundTasks):
    raw_body = await request.body()
    sig = request.headers.get("X-Hub-Signature-256")
    if os.getenv("VERIFY_FB_WEBHOOK_SIGNATURE", "false").lower() == "true":
        if not _verify_hub_signature(raw_body, sig):
            raise HTTPException(403, "Invalid webhook signature")

    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(400, "Invalid JSON payload")

    if payload.get("object") != "page":
        return {"status": "ignored"}

    queued_comments = 0
    queued_messages = 0
    for entry in payload.get("entry", []):
        fb_page_id = str(entry.get("id", ""))

        # 1. Feed comment events
        for change in entry.get("changes", []):
            if change.get("field") != "feed":
                continue
            val = change.get("value") or {}
            if val.get("item") != "comment" or val.get("verb") != "add":
                continue
            comment_id = val.get("comment_id")
            if not comment_id:
                continue
            sender = val.get("from") or {}
            background_tasks.add_task(
                process_comment_event,
                fb_page_id=fb_page_id,
                fb_post_id=val.get("post_id"),
                fb_comment_id=str(comment_id),
                commenter_id=str(sender.get("id")) if sender.get("id") else None,
                commenter_name=sender.get("name"),
                comment_text=val.get("message") or "",
            )
            queued_comments += 1

        # 2. Messenger DM & Quick Reply events
        for event in entry.get("messaging", []):
            sender_id = str((event.get("sender") or {}).get("id", ""))
            recipient_id = str((event.get("recipient") or {}).get("id", "")) or fb_page_id
            msg = event.get("message") or {}
            postback = event.get("postback") or {}

            if msg.get("is_echo"):
                continue

            msg_text = (
                (msg.get("quick_reply") or {}).get("payload")
                or msg.get("text")
                or postback.get("payload")
                or postback.get("title")
                or ""
            ).strip()
            if not msg_text or not sender_id:
                continue

            msg_id = str(msg.get("mid") or f"pb_{sender_id}_{event.get('timestamp', '')}")
            background_tasks.add_task(
                process_messenger_event,
                fb_page_id=recipient_id,
                sender_psid=sender_id,
                message_id=msg_id,
                message_text=msg_text,
            )
            queued_messages += 1

    return {
        "status": "ok",
        "queued_comments": queued_comments,
        "queued_messages": queued_messages,
    }
