import os
import datetime
import logging
import threading
from typing import Optional
from celery import Celery
from celery.schedules import crontab
from fastapi import BackgroundTasks
from sqlalchemy.orm import joinedload

from app.database import SessionLocal
from app import models, security, facebook_service

logger = logging.getLogger(__name__)

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
USE_CELERY = os.getenv("USE_CELERY", "auto").lower()  # "true" | "false" | "auto"

celery_app = Celery("fb_autopost", broker=REDIS_URL, backend=REDIS_URL)

celery_app.conf.beat_schedule = {
    "sweep-due-posts-every-minute": {
        "task": "app.tasks.sweep_due_posts",
        "schedule": crontab(minute="*"),
    },
}


def _is_redis_available() -> bool:
    if USE_CELERY == "false":
        return False
    if USE_CELERY == "true":
        return True
    try:
        import redis
        client = redis.from_url(REDIS_URL, socket_connect_timeout=0.4, socket_timeout=0.4)
        return bool(client.ping())
    except Exception:
        return False


def publish_post_sync(post_id: int) -> None:
    """Core synchronous publish logic shared by Celery worker and local background fallback."""
    db = SessionLocal()
    try:
        post = (
            db.query(models.Post)
            .options(joinedload(models.Post.targets).joinedload(models.PostTarget.account))
            .filter(models.Post.id == post_id)
            .first()
        )
        if not post:
            return

        post.status = models.PostStatus.publishing
        post.updated_at = datetime.datetime.utcnow()
        db.commit()

        for target in post.targets:
            current_target_status = (
                target.status.value if hasattr(target.status, "value") else target.status
            )
            if current_target_status == models.PostStatus.published.value:
                continue

            account = target.account
            if not account or not account.is_active:
                target.status = models.PostStatus.failed
                target.error_message = "Page is inactive or disconnected."
                db.commit()
                continue

            try:
                page_token = security.decrypt_token(account.encrypted_page_token)
                media_type = (
                    post.media_type.value if hasattr(post.media_type, "value") else post.media_type
                )
                fb_post_id = facebook_service.publish_post_to_page(
                    page_id=account.fb_page_id,
                    page_token=page_token,
                    media_type=media_type,
                    media_url=post.media_path,
                    media_urls=post.media_urls,
                    link_url=post.link_url,
                    caption=post.caption or "",
                )
                target.fb_post_id = fb_post_id
                target.status = models.PostStatus.published
                target.error_message = None
                target.published_at = datetime.datetime.utcnow()
            except facebook_service.FacebookAPIError as e:
                target.status = models.PostStatus.failed
                target.error_message = str(e)
            except Exception as e:
                logger.exception("Unexpected error publishing post %s to target %s", post.id, target.id)
                target.status = models.PostStatus.failed
                target.error_message = f"Unexpected error: {e}"
            db.commit()

        statuses = [
            (t.status.value if hasattr(t.status, "value") else t.status)
            for t in post.targets
        ]
        if statuses and all(s == models.PostStatus.published.value for s in statuses):
            post.status = models.PostStatus.published
        elif any(s == models.PostStatus.published.value for s in statuses):
            post.status = models.PostStatus.partial
        else:
            post.status = models.PostStatus.failed

        post.updated_at = datetime.datetime.utcnow()
        db.commit()
    finally:
        db.close()


def claim_due_posts() -> list[int]:
    """
    Atomically find due scheduled posts and transition them to 'publishing'
    before dispatching, preventing duplicate sends across beat ticks.
    """
    db = SessionLocal()
    try:
        now = datetime.datetime.utcnow()
        due = (
            db.query(models.Post)
            .filter(
                models.Post.status == models.PostStatus.scheduled,
                models.Post.scheduled_at <= now,
            )
            .all()
        )
        post_ids = []
        for post in due:
            post.status = models.PostStatus.publishing
            post.updated_at = now
            for t in post.targets:
                t.status = models.PostStatus.publishing
            post_ids.append(post.id)
        if post_ids:
            db.commit()
        return post_ids
    finally:
        db.close()


def dispatch_post_publish(post_id: int, background_tasks: Optional[BackgroundTasks] = None) -> None:
    """Send post to Celery if Redis is reachable, otherwise run in local background."""
    if _is_redis_available():
        try:
            publish_post_task.delay(post_id)
            return
        except Exception as e:
            logger.warning("Celery dispatch failed, falling back to local background: %s", e)

    if background_tasks is not None:
        background_tasks.add_task(publish_post_sync, post_id)
    else:
        threading.Thread(target=publish_post_sync, args=(post_id,), daemon=True).start()


@celery_app.task
def sweep_due_posts():
    """Runs every minute via Celery beat; claims due scheduled posts and dispatches them."""
    for post_id in claim_due_posts():
        publish_post_task.delay(post_id)


@celery_app.task(bind=True, max_retries=3, default_retry_delay=60)
def publish_post_task(self, post_id: int):
    publish_post_sync(post_id)
