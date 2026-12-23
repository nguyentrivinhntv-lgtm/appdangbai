import os
import json
import uuid
import datetime
from typing import Optional
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, UploadFile, File
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app import models, schemas, security, facebook_service
from app.tasks import dispatch_post_publish, publish_post_sync

router = APIRouter(prefix="/posts", tags=["posts"])

MEDIA_DIR = os.getenv("MEDIA_DIR", "media")
MEDIA_BASE_URL = os.getenv("MEDIA_BASE_URL", "http://localhost:8000/media")
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(50 * 1024 * 1024)))  # 50 MB default
ALLOWED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
ALLOWED_VIDEO_EXTS = {".mp4", ".mov", ".avi", ".mkv", ".webm"}
ALLOWED_EXTS = ALLOWED_IMAGE_EXTS | ALLOWED_VIDEO_EXTS

os.makedirs(MEDIA_DIR, exist_ok=True)


def _post_query(db: Session):
    return db.query(models.Post).options(
        joinedload(models.Post.targets).joinedload(models.PostTarget.account)
    )


def _resolve_media_fields(media_path: Optional[str], media_paths: list[str]) -> tuple[Optional[str], Optional[str]]:
    merged = [m for m in media_paths if m]
    if media_path and media_path not in merged:
        merged.insert(0, media_path)
    primary = merged[0] if merged else None
    serialized = json.dumps(merged) if merged else None
    return primary, serialized


@router.post("/upload-media")
def upload_media(
    file: UploadFile = File(...),
    current_user: models.User = Depends(security.get_current_user),
):
    """
    Upload image/video to local MEDIA_DIR.
    Facebook service automatically uploads local files via binary multipart when MEDIA_BASE_URL is localhost,
    or passes the public URL when deployed with a public domain.
    """
    orig_name = file.filename or "upload.bin"
    ext = os.path.splitext(orig_name)[1].lower()
    if ext not in ALLOWED_EXTS:
        raise HTTPException(
            400,
            f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(ALLOWED_EXTS))}",
        )

    filename = f"{uuid.uuid4().hex}{ext}"
    path = os.path.join(MEDIA_DIR, filename)

    total_bytes = 0
    try:
        with open(path, "wb") as out:
            while True:
                chunk = file.file.read(1024 * 1024)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > MAX_UPLOAD_BYTES:
                    raise HTTPException(
                        413,
                        f"File too large. Max size is {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.",
                    )
                out.write(chunk)
    except HTTPException:
        if os.path.exists(path):
            os.remove(path)
        raise

    detected_type = "video" if ext in ALLOWED_VIDEO_EXTS else "image"
    return {
        "media_url": f"{MEDIA_BASE_URL.rstrip('/')}/{filename}",
        "filename": filename,
        "media_type": detected_type,
        "size_bytes": total_bytes,
    }


@router.get("/stats", response_model=schemas.PostStatsOut)
def post_stats(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    posts = db.query(models.Post.status).filter_by(user_id=current_user.id).all()
    counts = {s.value: 0 for s in models.PostStatus}
    for (st,) in posts:
        key = st.value if hasattr(st, "value") else st
        counts[key] = counts.get(key, 0) + 1

    active_pages = (
        db.query(models.SocialAccount)
        .filter_by(user_id=current_user.id, is_active=True)
        .count()
    )
    return schemas.PostStatsOut(
        total=len(posts),
        draft=counts["draft"],
        scheduled=counts["scheduled"],
        publishing=counts["publishing"],
        published=counts["published"],
        partial=counts["partial"],
        failed=counts["failed"],
        active_pages=active_pages,
    )


@router.post("", response_model=schemas.PostOut)
def create_post(
    payload: schemas.PostCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    unique_ids = list(dict.fromkeys(payload.target_account_ids))
    accounts = []
    if unique_ids:
        accounts = (
            db.query(models.SocialAccount)
            .filter(
                models.SocialAccount.id.in_(unique_ids),
                models.SocialAccount.user_id == current_user.id,
            )
            .all()
        )
        if len(accounts) != len(unique_ids):
            raise HTTPException(400, "One or more target accounts are invalid")

    if payload.is_draft:
        status_value = models.PostStatus.draft
        target_status = models.PostStatus.draft
    elif payload.scheduled_at:
        status_value = models.PostStatus.scheduled
        target_status = models.PostStatus.scheduled
    else:
        status_value = models.PostStatus.publishing
        target_status = models.PostStatus.publishing

    primary_media, serialized_media = _resolve_media_fields(payload.media_path, payload.media_paths)
    post = models.Post(
        user_id=current_user.id,
        caption=payload.caption,
        media_type=payload.media_type,
        media_path=primary_media,
        media_paths=serialized_media,
        link_url=payload.link_url,
        scheduled_at=None if payload.is_draft else payload.scheduled_at,
        status=status_value,
    )
    db.add(post)
    db.flush()

    for acc in accounts:
        db.add(models.PostTarget(post_id=post.id, social_account_id=acc.id, status=target_status))

    db.commit()

    if not payload.is_draft and not payload.scheduled_at:
        dispatch_post_publish(post.id, background_tasks)

    return _post_query(db).filter(models.Post.id == post.id).first()


@router.get("", response_model=list[schemas.PostOut])
def list_posts(
    status: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    account_id: Optional[int] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    q = _post_query(db).filter(models.Post.user_id == current_user.id)
    if status and status != "all":
        q = q.filter(models.Post.status == status)
    if search and search.strip():
        q = q.filter(models.Post.caption.ilike(f"%{search.strip()}%"))
    if account_id is not None:
        q = q.filter(models.Post.targets.any(models.PostTarget.social_account_id == account_id))

    return (
        q.order_by(models.Post.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )


@router.get("/{post_id}", response_model=schemas.PostOut)
def get_post(
    post_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    post = _post_query(db).filter(models.Post.id == post_id, models.Post.user_id == current_user.id).first()
    if not post:
        raise HTTPException(404, "Post not found")
    return post


@router.patch("/{post_id}", response_model=schemas.PostOut)
def update_post(
    post_id: int,
    payload: schemas.PostUpdate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    post = _post_query(db).filter(models.Post.id == post_id, models.Post.user_id == current_user.id).first()
    if not post:
        raise HTTPException(404, "Post not found")

    current_status = post.status.value if hasattr(post.status, "value") else post.status
    if current_status not in ("draft", "scheduled", "failed"):
        raise HTTPException(400, f"Cannot edit a post with status '{current_status}'")

    if payload.caption is not None:
        post.caption = payload.caption
    if payload.media_type is not None:
        post.media_type = payload.media_type
    if payload.link_url is not None:
        post.link_url = payload.link_url
    if payload.media_path is not None or payload.media_paths is not None:
        primary, serialized = _resolve_media_fields(
            payload.media_path,
            payload.media_paths if payload.media_paths is not None else [],
        )
        post.media_path = primary
        post.media_paths = serialized

    if payload.target_account_ids is not None:
        unique_ids = list(dict.fromkeys(payload.target_account_ids))
        accounts = (
            db.query(models.SocialAccount)
            .filter(
                models.SocialAccount.id.in_(unique_ids),
                models.SocialAccount.user_id == current_user.id,
            )
            .all()
        )
        if len(accounts) != len(unique_ids):
            raise HTTPException(400, "One or more target accounts are invalid")
        post.targets.clear()
        db.flush()
        for acc in accounts:
            post.targets.append(
                models.PostTarget(social_account_id=acc.id, status=models.PostStatus.draft)
            )
        db.flush()

    if payload.is_draft is True:
        post.status = models.PostStatus.draft
        post.scheduled_at = None
        for t in post.targets:
            t.status = models.PostStatus.draft
    elif payload.scheduled_at is not None:
        if not post.targets:
            raise HTTPException(400, "Select at least one target Page before scheduling")
        post.scheduled_at = payload.scheduled_at
        post.status = models.PostStatus.scheduled
        for t in post.targets:
            t.status = models.PostStatus.scheduled
            t.error_message = None
    elif payload.is_draft is False:
        if not post.targets:
            raise HTTPException(400, "Select at least one target Page before publishing")
        post.scheduled_at = None
        post.status = models.PostStatus.publishing
        for t in post.targets:
            t.status = models.PostStatus.publishing
            t.error_message = None
        db.commit()
        dispatch_post_publish(post.id, background_tasks)
        return _post_query(db).filter(models.Post.id == post.id).first()

    post.updated_at = datetime.datetime.utcnow()
    db.commit()
    return _post_query(db).filter(models.Post.id == post.id).first()


@router.post("/{post_id}/publish-now", response_model=schemas.PostOut)
def publish_now(
    post_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    post = _post_query(db).filter(models.Post.id == post_id, models.Post.user_id == current_user.id).first()
    if not post:
        raise HTTPException(404, "Post not found")
    if not post.targets:
        raise HTTPException(400, "Post has no target Pages")

    post.scheduled_at = None
    post.status = models.PostStatus.publishing
    for t in post.targets:
        if (t.status.value if hasattr(t.status, "value") else t.status) != "published":
            t.status = models.PostStatus.publishing
            t.error_message = None
    db.commit()

    dispatch_post_publish(post.id, background_tasks)
    return _post_query(db).filter(models.Post.id == post.id).first()


@router.post("/{post_id}/retry", response_model=schemas.PostOut)
def retry_post(
    post_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    """Retry only failed targets of a failed or partial post."""
    post = _post_query(db).filter(models.Post.id == post_id, models.Post.user_id == current_user.id).first()
    if not post:
        raise HTTPException(404, "Post not found")

    failed_targets = [
        t for t in post.targets
        if (t.status.value if hasattr(t.status, "value") else t.status) == "failed"
    ]
    if not failed_targets:
        raise HTTPException(400, "No failed targets to retry")

    post.status = models.PostStatus.publishing
    for t in failed_targets:
        t.status = models.PostStatus.publishing
        t.error_message = None
    db.commit()

    dispatch_post_publish(post.id, background_tasks)
    return _post_query(db).filter(models.Post.id == post.id).first()


@router.post("/{post_id}/duplicate", response_model=schemas.PostOut)
def duplicate_post(
    post_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    orig = _post_query(db).filter(models.Post.id == post_id, models.Post.user_id == current_user.id).first()
    if not orig:
        raise HTTPException(404, "Post not found")

    clone = models.Post(
        user_id=current_user.id,
        caption=orig.caption,
        media_type=orig.media_type,
        media_path=orig.media_path,
        media_paths=orig.media_paths,
        link_url=orig.link_url,
        scheduled_at=None,
        status=models.PostStatus.draft,
    )
    db.add(clone)
    db.flush()

    for t in orig.targets:
        db.add(models.PostTarget(
            post_id=clone.id,
            social_account_id=t.social_account_id,
            status=models.PostStatus.draft,
        ))
    db.commit()
    return _post_query(db).filter(models.Post.id == clone.id).first()


@router.get("/{post_id}/engagement")
def get_post_engagement(
    post_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    post = _post_query(db).filter(models.Post.id == post_id, models.Post.user_id == current_user.id).first()
    if not post:
        raise HTTPException(404, "Post not found")

    results = []
    for t in post.targets:
        if not t.fb_post_id or not t.account:
            continue
        try:
            token = security.decrypt_token(t.account.encrypted_page_token)
            metrics = facebook_service.get_post_engagement(t.fb_post_id, token)
            results.append({
                "social_account_id": t.social_account_id,
                "page_name": t.account.page_name,
                **metrics,
            })
        except facebook_service.FacebookAPIError as e:
            results.append({
                "social_account_id": t.social_account_id,
                "page_name": t.account.page_name,
                "fb_post_id": t.fb_post_id,
                "error": str(e),
            })
    return {"post_id": post.id, "targets": results}


@router.delete("/{post_id}")
def delete_post(
    post_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    post = db.query(models.Post).filter_by(id=post_id, user_id=current_user.id).first()
    if not post:
        raise HTTPException(404, "Post not found")
    db.delete(post)
    db.commit()
    return {"deleted": True, "id": post_id}
