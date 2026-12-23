import os
from typing import Optional
from urllib.parse import urlencode
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.database import get_db
from app import models, schemas, security, facebook_service

router = APIRouter(prefix="/auth", tags=["auth"])

FB_APP_ID = os.getenv("FB_APP_ID")
FB_REDIRECT_URI = os.getenv("FB_REDIRECT_URI")
FB_SCOPES = os.getenv("FB_SCOPES", "pages_show_list,pages_read_engagement,pages_manage_posts")


@router.post("/register", response_model=schemas.UserOut)
def register(payload: schemas.UserCreate, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    if db.query(models.User).filter(models.User.email == email).first():
        raise HTTPException(400, "Email already registered")
    user = models.User(email=email, hashed_password=security.hash_password(payload.password))
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.post("/login", response_model=schemas.Token)
def login(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    email = form_data.username.strip().lower()
    user = db.query(models.User).filter(models.User.email == email).first()
    if not user or not security.verify_password(form_data.password, user.hashed_password):
        raise HTTPException(401, "Incorrect email or password")
    return {"access_token": security.create_access_token(user.id)}


@router.get("/me", response_model=schemas.UserOut)
def get_me(current_user: models.User = Depends(security.get_current_user)):
    return current_user


@router.get("/facebook/login-url")
def facebook_login_url(
    redirect_uri: Optional[str] = Query(default=None),
    current_user: models.User = Depends(security.get_current_user),
):
    """Frontend opens this URL (popup/webview/browser) to start the Facebook OAuth dance."""
    if not FB_APP_ID:
        raise HTTPException(500, "FB_APP_ID is not configured on the server")
    effective_redirect = redirect_uri or FB_REDIRECT_URI
    if not effective_redirect:
        raise HTTPException(500, "FB_REDIRECT_URI is not configured on the server")

    state = security.create_oauth_state(current_user.id)
    params = urlencode({
        "client_id": FB_APP_ID,
        "redirect_uri": effective_redirect,
        "scope": FB_SCOPES,
        "response_type": "code",
        "auth_type": "rerequest",
        "state": state,
    })
    return {
        "url": f"https://www.facebook.com/{facebook_service.GRAPH_VERSION}/dialog/oauth?{params}",
        "state": state,
        "redirect_uri": effective_redirect,
    }


@router.get("/facebook/callback")
def facebook_callback(
    code: str,
    state: Optional[str] = None,
    redirect_uri: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    """
    Exchange OAuth authorization code for a long-lived user token and sync managed Facebook Pages.
    """
    if state and not security.verify_oauth_state(state):
        raise HTTPException(
            400,
            "Phiên xác thực Facebook đã hết hạn hoặc không hợp lệ. Vui lòng đóng tab này và bấm 'Kết nối / Đồng bộ Trang Facebook' lại.",
        )

    try:
        short_token = facebook_service.exchange_code_for_user_token(code, redirect_uri=redirect_uri)
        long_token = facebook_service.get_long_lived_user_token(short_token)
        pages = facebook_service.get_user_pages(long_token)
    except facebook_service.FacebookAPIError as e:
        raise HTTPException(400, f"Facebook OAuth error: {e}")

    connected = []
    webhook_errors = []
    for page in pages:
        existing = (
            db.query(models.SocialAccount)
            .filter_by(user_id=current_user.id, fb_page_id=page["id"])
            .first()
        )
        encrypted = security.encrypt_token(page["access_token"])
        if existing:
            existing.encrypted_page_token = encrypted
            existing.page_name = page.get("name")
            existing.is_active = True
        else:
            existing = models.SocialAccount(
                user_id=current_user.id,
                fb_page_id=page["id"],
                page_name=page.get("name"),
                encrypted_page_token=encrypted,
            )
            db.add(existing)

        # Automatically subscribe this Page to 'feed,messages' webhooks
        subscribed = False
        try:
            facebook_service.subscribe_page_webhooks(page["id"], page["access_token"], fields="feed,messages")
            subscribed = True
        except facebook_service.FacebookAPIError:
            try:
                facebook_service.subscribe_page_webhooks(page["id"], page["access_token"], fields="feed")
                subscribed = True
            except facebook_service.FacebookAPIError as e:
                webhook_errors.append(f"{page.get('name')}: {e}")

        connected.append({
            "fb_page_id": page["id"],
            "page_name": page.get("name"),
            "webhook_subscribed": subscribed,
        })

    db.commit()
    return {
        "connected_pages": connected,
        "count": len(connected),
        "webhook_errors": webhook_errors,
    }


@router.get("/facebook/pages", response_model=list[schemas.SocialAccountOut])
def list_pages(
    include_inactive: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    q = db.query(models.SocialAccount).filter_by(user_id=current_user.id)
    if not include_inactive:
        q = q.filter_by(is_active=True)
    return q.order_by(models.SocialAccount.created_at.desc()).all()


@router.patch("/facebook/pages/{account_id}", response_model=schemas.SocialAccountOut)
def update_page(
    account_id: int,
    payload: schemas.SocialAccountUpdate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    acc = db.query(models.SocialAccount).filter_by(id=account_id, user_id=current_user.id).first()
    if not acc:
        raise HTTPException(404, "Page not found")
    acc.is_active = payload.is_active
    db.commit()
    db.refresh(acc)
    return acc


@router.post("/facebook/pages/{account_id}/verify")
def verify_page(
    account_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    acc = db.query(models.SocialAccount).filter_by(id=account_id, user_id=current_user.id).first()
    if not acc:
        raise HTTPException(404, "Page not found")
    try:
        token = security.decrypt_token(acc.encrypted_page_token)
        info = facebook_service.verify_page_token(acc.fb_page_id, token)
        if info.get("name") and info["name"] != acc.page_name:
            acc.page_name = info["name"]
            db.commit()
        return {"valid": True, "page": info}
    except facebook_service.FacebookAPIError as e:
        return {"valid": False, "error": str(e)}


@router.delete("/facebook/pages/{account_id}")
def disconnect_page(
    account_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    acc = db.query(models.SocialAccount).filter_by(id=account_id, user_id=current_user.id).first()
    if not acc:
        raise HTTPException(404, "Page not found")
    db.delete(acc)
    db.commit()
    return {"deleted": True, "id": account_id}
