import os
import hmac
import hashlib
import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, BackgroundTasks
from sqlalchemy.orm import Session, joinedload

from app.database import get_db, SessionLocal
from app import models, schemas, security, facebook_service, ai_service, product_search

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


def _serialize_ai_profile(p: models.ChatbotAIProfile) -> schemas.ChatbotAIProfileOut:
    masked = None
    has_key = bool(p.encrypted_api_key)
    if has_key:
        try:
            masked = _mask_key(security.decrypt_token(p.encrypted_api_key))
        except Exception:
            masked = "***"
    return schemas.ChatbotAIProfileOut(
        id=p.id,
        name=p.name,
        provider=p.provider or "gemini",
        api_base_url=p.api_base_url,
        model=p.model or "gemini-2.5-flash",
        has_api_key=has_key,
        api_key_masked=masked,
        priority=p.priority if p.priority is not None else 1,
        is_active=bool(p.is_active),
        created_at=p.created_at,
    )


def _try_ai_reply(
    db: Session,
    user_id: int,
    user_message: str,
    source: str,
    commenter_name: Optional[str],
    sender_id: Optional[str] = None,
) -> Optional[dict]:
    settings = _get_ai_settings(db, user_id)
    if not settings or not settings.is_enabled:
        return None

    system_prompt = settings.system_prompt
    fallback_qr = _parse_quick_replies(settings.default_quick_replies)

    # Retrieve top matching furniture products from catalog (RAG-lite)
    product_context = None
    chat_history: list[dict] = []
    try:
        recent_logs = []
        exclude_codes: set[str] = set()
        if sender_id:
            recent_logs = (
                db.query(models.AutoReplyLog)
                .filter_by(user_id=user_id, commenter_id=sender_id, source=source)
                .order_by(models.AutoReplyLog.id.desc())
                .limit(6)
                .all()
            )
            for l in reversed(recent_logs):
                chat_history.append({
                    "user": l.comment_text or "",
                    "bot": l.private_message_sent or "",
                })
                if l.product_code_sent:
                    for c in l.product_code_sent.split(","):
                        c_clean = c.strip().upper()
                        if c_clean:
                            exclude_codes.add(c_clean)

        matched_products = product_search.search_products(
            db, user_id, user_message, limit=15, exclude_codes=exclude_codes
        )
        # If customer sent a follow-up like "Xem mẫu khác" / "Không thích",
        # walk backwards from the most recent message to keep the active product topic.
        if not matched_products and recent_logs:
            for l in recent_logs:
                if not l.comment_text:
                    continue
                matched_products = product_search.search_products(
                    db, user_id, f"{user_message} {l.comment_text}", limit=15, exclude_codes=exclude_codes
                )
                if matched_products:
                    break

        if matched_products:
            product_context = product_search.format_products_for_prompt(matched_products)
            if exclude_codes:
                product_context += (
                    "\n\nCác mã ĐÃ GỬI cho khách trước đó (KHÔNG chọn lại trừ khi khách hỏi đích danh): "
                    + ", ".join(sorted(exclude_codes))
                )
        else:
            cat_summary = product_search.format_categories_summary(db, user_id)
            if cat_summary:
                product_context = cat_summary
    except Exception as e:
        logger.warning("Product search failed for user %s: %s", user_id, e)

    # 1. Try active multi-model AI profiles in priority order (automatic fallback on error)
    profiles = (
        db.query(models.ChatbotAIProfile)
        .filter_by(user_id=user_id, is_active=True)
        .order_by(models.ChatbotAIProfile.priority.asc(), models.ChatbotAIProfile.id.asc())
        .all()
    )
    for prof in profiles:
        if prof.provider.lower() != "ollama" and not prof.encrypted_api_key:
            continue
        try:
            api_key = security.decrypt_token(prof.encrypted_api_key) if prof.encrypted_api_key else ""
            res = ai_service.generate_chatbot_reply(
                provider=prof.provider,
                api_key=api_key,
                model=prof.model,
                system_prompt=system_prompt,
                user_message=user_message,
                source=source,
                commenter_name=commenter_name,
                api_base_url=prof.api_base_url,
                fallback_quick_replies=fallback_qr,
                product_context=product_context,
                chat_history=chat_history,
            )
            res["profile_name"] = prof.name
            res["provider"] = prof.provider
            res["model"] = prof.model
            return res
        except Exception as e:
            logger.warning("AI profile '%s' (%s/%s) failed for user %s: %s", prof.name, prof.provider, prof.model, user_id, e)

    # 2. Legacy single-key fallback if no profiles succeeded
    if not settings.encrypted_api_key:
        return None
    try:
        api_key = security.decrypt_token(settings.encrypted_api_key)
        res = ai_service.generate_chatbot_reply(
            provider=settings.provider,
            api_key=api_key,
            model=settings.model,
            system_prompt=system_prompt,
            user_message=user_message,
            source=source,
            commenter_name=commenter_name,
            api_base_url=settings.api_base_url,
            fallback_quick_replies=fallback_qr,
            product_context=product_context,
            chat_history=chat_history,
        )
        res["provider"] = settings.provider
        res["model"] = settings.model
        return res
    except Exception as e:
        logger.warning("AI reply failed for user %s: %s", user_id, e)
        return None


def _detect_order_with_ai_or_fallback(
    db: Session,
    user_id: int,
    message: str,
    source: str = "comment",
    commenter_name: Optional[str] = None,
) -> dict:
    """Detect purchase confirmation using active AI profiles, legacy key, or heuristic fallback."""
    if not message or not message.strip():
        return {"is_order": False}

    # Try active multi-model AI profiles in priority order
    profiles = (
        db.query(models.ChatbotAIProfile)
        .filter_by(user_id=user_id, is_active=True)
        .order_by(models.ChatbotAIProfile.priority.asc(), models.ChatbotAIProfile.id.asc())
        .all()
    )
    for prof in profiles:
        if prof.provider.lower() != "ollama" and not prof.encrypted_api_key:
            continue
        try:
            api_key = security.decrypt_token(prof.encrypted_api_key) if prof.encrypted_api_key else ""
            return ai_service.detect_order_intent_ai(
                provider=prof.provider,
                api_key=api_key,
                model=prof.model,
                user_message=message,
                source=source,
                commenter_name=commenter_name,
                api_base_url=prof.api_base_url,
            )
        except Exception as e:
            logger.warning("Order AI detect failed on profile '%s': %s", prof.name, e)

    # Try legacy single-key settings
    settings = _get_ai_settings(db, user_id)
    if settings and settings.encrypted_api_key:
        try:
            api_key = security.decrypt_token(settings.encrypted_api_key)
            return ai_service.detect_order_intent_ai(
                provider=settings.provider,
                api_key=api_key,
                model=settings.model,
                user_message=message,
                source=source,
                commenter_name=commenter_name,
                api_base_url=settings.api_base_url,
            )
        except Exception as e:
            logger.warning("Order AI detect failed on legacy key for user %s: %s", user_id, e)

    return ai_service.detect_order_intent_heuristic(message)


def _record_order_if_purchase(
    db: Session,
    user_id: int,
    social_account_id: Optional[int],
    source: str,
    message: str,
    fb_post_id: Optional[str] = None,
    fb_comment_id: Optional[str] = None,
    customer_id: Optional[str] = None,
    customer_name: Optional[str] = None,
    log_id: Optional[int] = None,
) -> Optional[models.CustomerOrder]:
    """Classify a customer comment/message and insert into customer_orders if it is an order."""
    if not message or not message.strip():
        return None
    if fb_comment_id:
        dup = (
            db.query(models.CustomerOrder)
            .filter_by(user_id=user_id, fb_comment_id=fb_comment_id)
            .first()
        )
        if dup:
            return None
    if log_id is not None:
        dup_log = (
            db.query(models.CustomerOrder)
            .filter_by(user_id=user_id, log_id=log_id)
            .first()
        )
        if dup_log:
            return None

    result = _detect_order_with_ai_or_fallback(
        db=db,
        user_id=user_id,
        message=message,
        source=source,
        commenter_name=customer_name,
    )
    if not result.get("is_order"):
        return None

    order = models.CustomerOrder(
        user_id=user_id,
        social_account_id=social_account_id,
        log_id=log_id,
        fb_post_id=fb_post_id,
        fb_comment_id=fb_comment_id,
        source=source,
        customer_id=customer_id,
        customer_name=customer_name or "Khách hàng",
        phone=result.get("phone"),
        address=result.get("address"),
        product_summary=result.get("product_summary") or message.strip()[:200],
        quantity=result.get("quantity") or 1,
        raw_message=message.strip(),
        confidence=result.get("confidence") or "medium",
        detected_by=result.get("detected_by") or "ai",
        status="pending",
    )
    db.add(order)
    db.commit()
    db.refresh(order)
    return order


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
            .filter_by(platform="facebook", fb_page_id=fb_page_id, is_active=True)
            .all()
        )
        if not accounts:
            return

        for account in accounts:
            # Comments always use standard keyword rules (notify / invite to Messenger), never AI.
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
            if not matched:
                # Even without a keyword reply rule, still check if the comment is an order confirmation.
                try:
                    _record_order_if_purchase(
                        db=db,
                        user_id=account.user_id,
                        social_account_id=account.id,
                        source="comment",
                        message=comment_text,
                        fb_post_id=fb_post_id,
                        fb_comment_id=fb_comment_id,
                        customer_id=commenter_id,
                        customer_name=commenter_name,
                    )
                except Exception:
                    logger.exception("Order detection failed for unmatched comment %s", fb_comment_id)
                continue

            reply_msg = _render_template(matched.reply_comment, commenter_name)
            private_msg = _render_template(matched.private_message, commenter_name)
            quick_replies = _parse_quick_replies(matched.quick_replies)
            matched_id = matched.id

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
                if private_msg:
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
            try:
                _record_order_if_purchase(
                    db=db,
                    user_id=account.user_id,
                    social_account_id=account.id,
                    source="comment",
                    message=comment_text,
                    fb_post_id=fb_post_id,
                    fb_comment_id=fb_comment_id,
                    customer_id=commenter_id,
                    customer_name=commenter_name,
                    log_id=log.id,
                )
            except Exception:
                logger.exception("Order detection failed for comment %s", fb_comment_id)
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
            .filter_by(platform="facebook", fb_page_id=fb_page_id, is_active=True)
            .all()
        )
        if not accounts:
            return

        for account in accounts:
            ai_cfg = _get_ai_settings(db, account.user_id)
            use_ai_first = bool(ai_cfg and ai_cfg.is_enabled and ai_cfg.reply_mode == "always")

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
                    sender_id=sender_psid,
                )

            if ai_result:
                reply_text = ai_result["reply"]
                quick_replies = ai_result.get("quick_replies") or []
                send_product_codes = ai_result.get("send_product_codes") or []
                matched_id = None
            elif matched:
                reply_text = _render_template(matched.private_message or matched.reply_comment, None)
                quick_replies = _parse_quick_replies(matched.quick_replies)
                send_product_codes = []
                matched_id = matched.id
            else:
                continue

            if not reply_text:
                continue

            # Resolve image_urls ONLY from DB (anti-hallucination: never trust an AI-generated URL)
            product_images_to_send: list[tuple[str, str]] = []
            if send_product_codes:
                prods = (
                    db.query(models.Product)
                    .filter(
                        models.Product.user_id == account.user_id,
                        models.Product.code.in_(send_product_codes[:3]),
                        models.Product.is_active == True,
                    )
                    .all()
                )
                by_code = {p.code.upper(): p for p in prods}
                for code in send_product_codes[:3]:
                    prod = by_code.get(code.upper())
                    if prod and prod.image_url and prod.image_url.startswith("http"):
                        product_images_to_send.append((prod.code, prod.image_url))

            sent_msg = None
            sent_codes: list[str] = []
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
                for pcode, img_url in product_images_to_send:
                    try:
                        facebook_service.send_messenger_image(
                            page_id=fb_page_id,
                            recipient_psid=sender_psid,
                            page_token=page_token,
                            image_url=img_url,
                        )
                        sent_codes.append(pcode)
                    except facebook_service.FacebookAPIError as img_err:
                        logger.warning("Messenger image send failed for %s (%s): %s", pcode, img_url, img_err)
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
                product_code_sent=",".join(sent_codes)[:32] if sent_codes else None,
                status="replied" if sent_msg else "failed",
                error_message=err_msg,
            )
            db.add(log)
            db.commit()
            try:
                _record_order_if_purchase(
                    db=db,
                    user_id=account.user_id,
                    social_account_id=account.id,
                    source="messenger",
                    message=message_text,
                    fb_comment_id=message_id,
                    customer_id=sender_psid,
                    customer_name=f"Messenger ({sender_psid[-6:]})",
                    log_id=log.id,
                )
            except Exception:
                logger.exception("Order detection failed for messenger %s", message_id)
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
        q = db.query(models.SocialAccount).filter_by(platform="facebook", is_active=True)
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
    system_prompt = settings.system_prompt if settings else None
    fallback_qr = _parse_quick_replies(settings.default_quick_replies if settings else None)

    if payload.profile_id is not None:
        prof = (
            db.query(models.ChatbotAIProfile)
            .filter_by(id=payload.profile_id, user_id=current_user.id)
            .first()
        )
        if not prof:
            raise HTTPException(404, "Không tìm thấy cấu hình AI model.")
        if prof.provider.lower() != "ollama" and not prof.encrypted_api_key:
            raise HTTPException(400, "Model này chưa có API Key.")
        try:
            api_key = security.decrypt_token(prof.encrypted_api_key) if prof.encrypted_api_key else ""
            res = ai_service.generate_chatbot_reply(
                provider=prof.provider,
                api_key=api_key,
                model=prof.model,
                system_prompt=system_prompt,
                user_message=payload.message,
                source=payload.source,
                commenter_name=payload.commenter_name,
                api_base_url=prof.api_base_url,
                fallback_quick_replies=fallback_qr,
            )
            return {"ok": True, "profile_name": prof.name, "provider": prof.provider, "model": prof.model, **res}
        except ai_service.AIServiceError as e:
            raise HTTPException(400, str(e))

    # Auto-try active profiles in priority order, then legacy single key
    profiles = (
        db.query(models.ChatbotAIProfile)
        .filter_by(user_id=current_user.id, is_active=True)
        .order_by(models.ChatbotAIProfile.priority.asc(), models.ChatbotAIProfile.id.asc())
        .all()
    )
    errors = []
    for prof in profiles:
        if prof.provider.lower() != "ollama" and not prof.encrypted_api_key:
            continue
        try:
            api_key = security.decrypt_token(prof.encrypted_api_key) if prof.encrypted_api_key else ""
            res = ai_service.generate_chatbot_reply(
                provider=prof.provider,
                api_key=api_key,
                model=prof.model,
                system_prompt=system_prompt,
                user_message=payload.message,
                source=payload.source,
                commenter_name=payload.commenter_name,
                api_base_url=prof.api_base_url,
                fallback_quick_replies=fallback_qr,
            )
            return {"ok": True, "profile_name": prof.name, "provider": prof.provider, "model": prof.model, **res}
        except ai_service.AIServiceError as e:
            errors.append(f"{prof.name}: {e}")

    if settings and settings.encrypted_api_key:
        try:
            api_key = security.decrypt_token(settings.encrypted_api_key)
            res = ai_service.generate_chatbot_reply(
                provider=settings.provider,
                api_key=api_key,
                model=settings.model,
                system_prompt=system_prompt,
                user_message=payload.message,
                source=payload.source,
                commenter_name=payload.commenter_name,
                api_base_url=settings.api_base_url,
                fallback_quick_replies=fallback_qr,
            )
            return {"ok": True, "provider": settings.provider, "model": settings.model, **res}
        except ai_service.AIServiceError as e:
            errors.append(str(e))

    if errors:
        raise HTTPException(400, "; ".join(errors))
    raise HTTPException(400, "Bạn chưa thêm AI Key / Model nào đang bật.")


@router.post("/tiktok-ai-content")
def generate_tiktok_ai_content(
    payload: schemas.TikTokAIContentRequest,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    system_prompt = (
        "Bạn là chuyên gia content TikTok Việt Nam. Viết bằng tiếng Việt tự nhiên, "
        "ngắn gọn, đúng trend nhưng không bịa đặt thông tin. "
        "Tuyệt đối không dùng từ ngữ gây hiểu lầm thương mại hoặc tuyên bố chưa được xác nhận."
    )
    if payload.mode == "caption":
        task_prompt = (
            "Dựa trên ý tưởng sau, viết một caption TikTok:\n"
            "- Có hook mạnh ở câu đầu\n"
            "- Nội dung dễ đọc, tự nhiên\n"
            "- Kết thúc bằng CTA ngắn\n"
            "- Thêm 3-8 hashtag phù hợp\n"
            "- Giữ dưới 2200 ký tự\n\n"
            f"Ý tưởng: {payload.idea.strip()}"
        )
    elif payload.mode == "script":
        task_prompt = (
            "Viết kịch bản video TikTok 15-60 giây cho ý tưởng sau:\n"
            "1) Hook 3 giây đầu\n"
            "2) Nội dung chính tách rõ từng cảnh\n"
            "3) CTA cuối\n"
            "Ghi thời lượng gợi ý và hướng quay/gợi ý hình ảnh cho từng phần.\n\n"
            f"Ý tưởng: {payload.idea.strip()}"
        )
    else:
        task_prompt = (
            "Rút gọn nội dung Facebook sau thành một caption TikTok ngắn gọn:\n"
            "- Giữ ý chính\n"
            "- Hook câu đầu\n"
            "- CTA ngắn\n"
            "- Thêm 3-8 hashtag phù hợp\n\n"
            f"Nội dung gốc: {payload.idea.strip()}"
        )

    if payload.profile_id is not None:
        prof = (
            db.query(models.ChatbotAIProfile)
            .filter_by(id=payload.profile_id, user_id=current_user.id)
            .first()
        )
        if not prof:
            raise HTTPException(404, "Không tìm thấy cấu hình AI model.")
        if prof.provider.lower() != "ollama" and not prof.encrypted_api_key:
            raise HTTPException(400, "Model này chưa có API Key.")
        try:
            api_key = security.decrypt_token(prof.encrypted_api_key) if prof.encrypted_api_key else ""
            text = ai_service.generate_text(
                provider=prof.provider,
                api_key=api_key,
                model=prof.model,
                system_prompt=system_prompt,
                user_prompt=task_prompt,
                api_base_url=prof.api_base_url,
            )
            return {
                "ok": True,
                "content": text,
                "profile_name": prof.name,
                "provider": prof.provider,
                "model": prof.model,
            }
        except ai_service.AIServiceError as exc:
            raise HTTPException(400, str(exc))

    profiles = (
        db.query(models.ChatbotAIProfile)
        .filter_by(user_id=current_user.id, is_active=True)
        .order_by(models.ChatbotAIProfile.priority.asc(), models.ChatbotAIProfile.id.asc())
        .all()
    )
    errors = []
    for prof in profiles:
        if prof.provider.lower() != "ollama" and not prof.encrypted_api_key:
            continue
        try:
            api_key = security.decrypt_token(prof.encrypted_api_key) if prof.encrypted_api_key else ""
            text = ai_service.generate_text(
                provider=prof.provider,
                api_key=api_key,
                model=prof.model,
                system_prompt=system_prompt,
                user_prompt=task_prompt,
                api_base_url=prof.api_base_url,
            )
            return {
                "ok": True,
                "content": text,
                "profile_name": prof.name,
                "provider": prof.provider,
                "model": prof.model,
            }
        except ai_service.AIServiceError as exc:
            errors.append(f"{prof.name}: {exc}")

    settings = _get_ai_settings(db, current_user.id)
    if settings and settings.encrypted_api_key:
        try:
            api_key = security.decrypt_token(settings.encrypted_api_key)
            text = ai_service.generate_text(
                provider=settings.provider,
                api_key=api_key,
                model=settings.model,
                system_prompt=system_prompt,
                user_prompt=task_prompt,
                api_base_url=settings.api_base_url,
            )
            return {
                "ok": True,
                "content": text,
                "provider": settings.provider,
                "model": settings.model,
            }
        except ai_service.AIServiceError as exc:
            errors.append(str(exc))

    if errors:
        raise HTTPException(400, "; ".join(errors))
    raise HTTPException(400, "Bạn chưa thêm AI Key / Model nào đang bật.")


@router.get("/ai-profiles", response_model=list[schemas.ChatbotAIProfileOut])
def list_ai_profiles(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    rows = (
        db.query(models.ChatbotAIProfile)
        .filter_by(user_id=current_user.id)
        .order_by(models.ChatbotAIProfile.priority.asc(), models.ChatbotAIProfile.id.asc())
        .all()
    )
    return [_serialize_ai_profile(r) for r in rows]


@router.post("/ai-profiles", response_model=schemas.ChatbotAIProfileOut)
def create_ai_profile(
    payload: schemas.ChatbotAIProfileCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    provider = payload.provider.strip().lower()
    if provider != "ollama" and not (payload.api_key and payload.api_key.strip()):
        raise HTTPException(400, "Vui lòng nhập API Key cho nhà cung cấp này.")

    encrypted = (
        security.encrypt_token(payload.api_key.strip())
        if (payload.api_key and payload.api_key.strip())
        else None
    )
    prof = models.ChatbotAIProfile(
        user_id=current_user.id,
        name=payload.name.strip(),
        provider=provider,
        api_base_url=payload.api_base_url.strip() if payload.api_base_url else None,
        model=payload.model.strip() or ("gemini-2.5-flash" if provider == "gemini" else "gpt-4o-mini"),
        encrypted_api_key=encrypted,
        priority=payload.priority,
        is_active=payload.is_active,
    )
    db.add(prof)
    db.commit()
    db.refresh(prof)
    return _serialize_ai_profile(prof)


@router.patch("/ai-profiles/{profile_id}", response_model=schemas.ChatbotAIProfileOut)
def update_ai_profile(
    profile_id: int,
    payload: schemas.ChatbotAIProfileUpdate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    prof = (
        db.query(models.ChatbotAIProfile)
        .filter_by(id=profile_id, user_id=current_user.id)
        .first()
    )
    if not prof:
        raise HTTPException(404, "Không tìm thấy cấu hình AI model.")

    if payload.name is not None:
        prof.name = payload.name.strip()
    if payload.provider is not None:
        prof.provider = payload.provider.strip().lower()
    if payload.api_base_url is not None:
        prof.api_base_url = payload.api_base_url.strip() or None
    if payload.model is not None:
        prof.model = payload.model.strip()
    if payload.priority is not None:
        prof.priority = payload.priority
    if payload.is_active is not None:
        prof.is_active = payload.is_active
    if payload.clear_api_key:
        prof.encrypted_api_key = None
    elif payload.api_key and payload.api_key.strip():
        prof.encrypted_api_key = security.encrypt_token(payload.api_key.strip())

    db.commit()
    db.refresh(prof)
    return _serialize_ai_profile(prof)


@router.delete("/ai-profiles/{profile_id}")
def delete_ai_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    prof = (
        db.query(models.ChatbotAIProfile)
        .filter_by(id=profile_id, user_id=current_user.id)
        .first()
    )
    if not prof:
        raise HTTPException(404, "Không tìm thấy cấu hình AI model.")
    db.delete(prof)
    db.commit()
    return {"deleted": True, "id": profile_id}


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
            .filter_by(
                id=payload.social_account_id,
                user_id=current_user.id,
                platform="facebook",
            )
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
            .filter_by(
                id=payload.social_account_id,
                user_id=current_user.id,
                platform="facebook",
            )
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


# --- AI Customer Orders (Bảng chốt đơn hàng) ---

@router.get("/orders", response_model=list[schemas.CustomerOrderOut])
def list_orders(
    status: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    q = (
        db.query(models.CustomerOrder)
        .options(joinedload(models.CustomerOrder.account))
        .filter_by(user_id=current_user.id)
    )
    if status and status != "all":
        q = q.filter_by(status=status)
    rows = q.order_by(models.CustomerOrder.created_at.desc()).limit(limit).all()
    if search and search.strip():
        needle = search.strip().lower()
        rows = [
            r for r in rows
            if needle in (r.customer_name or "").lower()
            or needle in (r.phone or "").lower()
            or needle in (r.product_summary or "").lower()
            or needle in (r.address or "").lower()
            or needle in (r.raw_message or "").lower()
        ]
    return rows


@router.post("/orders", response_model=schemas.CustomerOrderOut)
def create_order(
    payload: schemas.CustomerOrderCreate,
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

    order = models.CustomerOrder(
        user_id=current_user.id,
        social_account_id=payload.social_account_id,
        source=payload.source,
        customer_name=(payload.customer_name or "Khách hàng").strip(),
        phone=payload.phone.strip() if payload.phone else None,
        address=payload.address.strip() if payload.address else None,
        product_summary=payload.product_summary.strip() if payload.product_summary else None,
        quantity=payload.quantity,
        raw_message=payload.raw_message.strip() if payload.raw_message else None,
        note=payload.note.strip() if payload.note else None,
        confidence="high",
        detected_by="manual",
        status=payload.status,
    )
    db.add(order)
    db.commit()
    return (
        db.query(models.CustomerOrder)
        .options(joinedload(models.CustomerOrder.account))
        .filter_by(id=order.id)
        .first()
    )


@router.patch("/orders/{order_id}", response_model=schemas.CustomerOrderOut)
def update_order(
    order_id: int,
    payload: schemas.CustomerOrderUpdate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    order = (
        db.query(models.CustomerOrder)
        .filter_by(id=order_id, user_id=current_user.id)
        .first()
    )
    if not order:
        raise HTTPException(404, "Không tìm thấy đơn hàng")

    if payload.customer_name is not None:
        order.customer_name = payload.customer_name.strip()
    if payload.phone is not None:
        order.phone = payload.phone.strip() or None
    if payload.address is not None:
        order.address = payload.address.strip() or None
    if payload.product_summary is not None:
        order.product_summary = payload.product_summary.strip() or None
    if payload.quantity is not None:
        order.quantity = payload.quantity
    if payload.note is not None:
        order.note = payload.note.strip() or None
    if payload.status is not None:
        order.status = payload.status

    db.commit()
    return (
        db.query(models.CustomerOrder)
        .options(joinedload(models.CustomerOrder.account))
        .filter_by(id=order.id)
        .first()
    )


@router.delete("/orders/{order_id}")
def delete_order(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    order = (
        db.query(models.CustomerOrder)
        .filter_by(id=order_id, user_id=current_user.id)
        .first()
    )
    if not order:
        raise HTTPException(404, "Không tìm thấy đơn hàng")
    db.delete(order)
    db.commit()
    return {"deleted": True, "id": order_id}


@router.post("/orders/scan-logs")
def scan_logs_for_orders(
    limit: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    """Scan recent auto-reply logs with AI and extract any confirmed purchase comments/DMs into customer_orders."""
    logs = (
        db.query(models.AutoReplyLog)
        .filter_by(user_id=current_user.id)
        .order_by(models.AutoReplyLog.created_at.desc())
        .limit(limit)
        .all()
    )
    scanned = 0
    created_orders = []
    for log in logs:
        msg = (log.comment_text or "").strip()
        if not msg:
            continue
        scanned += 1
        order = _record_order_if_purchase(
            db=db,
            user_id=current_user.id,
            social_account_id=log.social_account_id,
            source=log.source or "comment",
            message=msg,
            fb_post_id=log.fb_post_id,
            fb_comment_id=log.fb_comment_id,
            customer_id=log.commenter_id,
            customer_name=log.commenter_name,
            log_id=log.id,
        )
        if order is not None:
            created_orders.append(order.id)
    return {
        "scanned": scanned,
        "created_count": len(created_orders),
        "created_order_ids": created_orders,
    }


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
