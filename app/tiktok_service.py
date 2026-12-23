import datetime
import math
import mimetypes
import os
import struct
from typing import Optional

import httpx
from sqlalchemy.orm import Session

from app import facebook_service, models, security

API_BASE_URL = "https://open.tiktokapis.com"
OAUTH_TOKEN_URL = f"{API_BASE_URL}/v2/oauth/token/"
CLIENT_KEY = os.getenv("TIKTOK_CLIENT_KEY")
CLIENT_SECRET = os.getenv("TIKTOK_CLIENT_SECRET")
MAX_CHUNK_BYTES = 64 * 1024 * 1024
CHUNK_BYTES = 10 * 1024 * 1024


class TikTokAPIError(Exception):
    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


def _parse_api_response(response: httpx.Response) -> dict:
    try:
        payload = response.json()
    except ValueError:
        raise TikTokAPIError(
            f"TikTok API returned non-JSON ({response.status_code}): {response.text[:200]}",
            retryable=response.status_code == 429 or response.status_code >= 500,
        )

    if not response.is_success:
        raise TikTokAPIError(
            f"TikTok API request failed ({response.status_code}): "
            f"{payload.get('error_description') or payload.get('message') or payload}",
            retryable=response.status_code == 429 or response.status_code >= 500,
        )

    error = payload.get("error")
    if isinstance(error, dict) and error.get("code") not in (None, "ok"):
        detail = error.get("message") or error.get("code")
        log_id = error.get("log_id")
        suffix = f" (log_id: {log_id})" if log_id else ""
        raise TikTokAPIError(
            f"TikTok API error: {detail}{suffix}",
            retryable=error.get("code") in {"rate_limit_exceeded", "internal_error"},
        )
    return payload


def _post_json(path: str, access_token: str, payload: Optional[dict] = None) -> dict:
    try:
        response = httpx.post(
            f"{API_BASE_URL}{path}",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json; charset=UTF-8",
            },
            json=payload or {},
            timeout=60,
        )
    except httpx.HTTPError as exc:
        raise TikTokAPIError(f"Unable to reach TikTok API: {exc}", retryable=True) from exc
    return _parse_api_response(response)


def exchange_code_for_tokens(code: str, redirect_uri: str) -> dict:
    if not CLIENT_KEY or not CLIENT_SECRET:
        raise TikTokAPIError("TIKTOK_CLIENT_KEY and TIKTOK_CLIENT_SECRET are not configured.")
    try:
        response = httpx.post(
            OAUTH_TOKEN_URL,
            data={
                "client_key": CLIENT_KEY,
                "client_secret": CLIENT_SECRET,
                "code": code,
                "grant_type": "authorization_code",
                "redirect_uri": redirect_uri,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=30,
        )
    except httpx.HTTPError as exc:
        raise TikTokAPIError(f"Unable to reach TikTok OAuth: {exc}") from exc

    try:
        payload = response.json()
    except ValueError:
        raise TikTokAPIError(
            f"TikTok OAuth returned non-JSON ({response.status_code}): {response.text[:200]}"
        )
    if not response.is_success or payload.get("error"):
        raise TikTokAPIError(
            f"TikTok OAuth error: {payload.get('error_description') or payload.get('error') or response.status_code}"
        )
    if (
        not payload.get("access_token")
        or not payload.get("refresh_token")
        or not payload.get("open_id")
        or not payload.get("expires_in")
        or not payload.get("refresh_expires_in")
    ):
        raise TikTokAPIError("TikTok OAuth response is missing required token or account fields.")
    return payload


def get_user_info(access_token: str) -> dict:
    try:
        response = httpx.get(
            f"{API_BASE_URL}/v2/user/info/",
            params={"fields": "open_id,display_name,avatar_url"},
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=30,
        )
    except httpx.HTTPError as exc:
        raise TikTokAPIError(
            f"Unable to reach TikTok user info API: {exc}", retryable=True
        ) from exc
    return _parse_api_response(response).get("data", {}).get("user", {})


def refresh_account_token(db: Session, account: models.SocialAccount) -> str:
    if not account.encrypted_refresh_token:
        raise TikTokAPIError("TikTok refresh token is missing. Disconnect and reconnect this account.")
    if (
        account.refresh_token_expires_at
        and account.refresh_token_expires_at <= datetime.datetime.utcnow()
    ):
        raise TikTokAPIError("TikTok refresh token has expired. Disconnect and reconnect this account.")
    if not CLIENT_KEY or not CLIENT_SECRET:
        raise TikTokAPIError("TIKTOK_CLIENT_KEY and TIKTOK_CLIENT_SECRET are not configured.")

    refresh_token = security.decrypt_token(account.encrypted_refresh_token)
    try:
        response = httpx.post(
            OAUTH_TOKEN_URL,
            data={
                "client_key": CLIENT_KEY,
                "client_secret": CLIENT_SECRET,
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=30,
        )
    except httpx.HTTPError as exc:
        raise TikTokAPIError(
            f"Unable to refresh TikTok access token: {exc}", retryable=True
        ) from exc

    try:
        payload = response.json()
    except ValueError:
        raise TikTokAPIError(
            f"TikTok OAuth returned non-JSON ({response.status_code}): {response.text[:200]}"
        )
    if not response.is_success or payload.get("error"):
        raise TikTokAPIError(
            f"TikTok token refresh failed: "
            f"{payload.get('error_description') or payload.get('error') or response.status_code}"
        )
    if (
        not payload.get("access_token")
        or not payload.get("refresh_token")
        or not payload.get("expires_in")
        or not payload.get("refresh_expires_in")
    ):
        raise TikTokAPIError("TikTok token refresh response is missing rotated token values.")

    now = datetime.datetime.utcnow()
    account.encrypted_page_token = security.encrypt_token(payload["access_token"])
    account.encrypted_refresh_token = security.encrypt_token(payload["refresh_token"])
    account.token_expires_at = now + datetime.timedelta(seconds=int(payload["expires_in"]))
    account.refresh_token_expires_at = now + datetime.timedelta(
        seconds=int(payload["refresh_expires_in"])
    )
    db.commit()
    return payload["access_token"]


def get_valid_access_token(db: Session, account: models.SocialAccount) -> str:
    if not account.token_expires_at:
        return security.decrypt_token(account.encrypted_page_token)
    if account.token_expires_at <= datetime.datetime.utcnow() + datetime.timedelta(minutes=2):
        return refresh_account_token(db, account)
    return security.decrypt_token(account.encrypted_page_token)


def get_creator_info(access_token: str) -> dict:
    return _post_json("/v2/post/publish/creator_info/query/", access_token).get("data", {})


def _mp4_duration_seconds(path: str) -> float:
    file_size = os.path.getsize(path)
    with open(path, "rb") as media:
        while media.tell() + 8 <= file_size:
            box_start = media.tell()
            box_size, box_type = struct.unpack(">I4s", media.read(8))
            header_size = 8
            if box_size == 1:
                extended_size = media.read(8)
                if len(extended_size) != 8:
                    break
                box_size = struct.unpack(">Q", extended_size)[0]
                header_size = 16
            elif box_size == 0:
                box_size = file_size - box_start

            if box_size < header_size or box_start + box_size > file_size:
                break
            box_end = box_start + box_size
            if box_type == b"moov":
                while media.tell() + 8 <= box_end:
                    child_start = media.tell()
                    child_size, child_type = struct.unpack(">I4s", media.read(8))
                    child_header_size = 8
                    if child_size == 1:
                        extended_size = media.read(8)
                        if len(extended_size) != 8:
                            break
                        child_size = struct.unpack(">Q", extended_size)[0]
                        child_header_size = 16
                    elif child_size == 0:
                        child_size = box_end - child_start
                    if child_size < child_header_size or child_start + child_size > box_end:
                        break
                    if child_type == b"mvhd":
                        header = media.read(32)
                        if len(header) < 20:
                            break
                        version = header[0]
                        if version == 0:
                            timescale, duration = struct.unpack(">II", header[12:20])
                        elif version == 1 and len(header) >= 32:
                            timescale = struct.unpack(">I", header[20:24])[0]
                            duration = struct.unpack(">Q", header[24:32])[0]
                        else:
                            break
                        if timescale:
                            return duration / timescale
                        break
                    media.seek(child_start + child_size)
                break
            media.seek(box_end)
    raise TikTokAPIError("Unable to read the MP4 video duration; choose an MP4 or MOV video.")


def publish_video(
    access_token: str,
    video_url: Optional[str],
    caption: str,
    creator_info: dict,
    privacy_level: str,
    allow_comment: bool,
    allow_duet: bool,
    allow_stitch: bool,
    brand_content: bool,
    brand_organic: bool,
) -> str:
    privacy_options = creator_info.get("privacy_level_options") or []
    if privacy_level != "SELF_ONLY" or privacy_level not in privacy_options:
        raise TikTokAPIError(
            "TikTok does not currently allow private posting for this account. "
            "No video was sent."
        )
    if creator_info.get("can_post") is False:
        raise TikTokAPIError(
            "This TikTok account cannot publish more posts right now. Please try again later."
        )

    local_file = facebook_service._resolve_local_media_file(video_url)
    if not local_file:
        raise TikTokAPIError(
            "TikTok video must be uploaded to this app first; external video URLs are not supported."
        )

    size = os.path.getsize(local_file)
    if size <= 0:
        raise TikTokAPIError("The selected TikTok video is empty.")
    if size > 4 * 1024 * 1024 * 1024:
        raise TikTokAPIError("TikTok videos larger than 4 GB are not supported.")
    if os.path.splitext(local_file)[1].lower() not in {".mp4", ".mov"}:
        raise TikTokAPIError("TikTok publishing currently supports MP4 and MOV videos only.")
    duration = _mp4_duration_seconds(local_file)
    max_duration = creator_info.get("max_video_post_duration_sec")
    if max_duration is None:
        raise TikTokAPIError("TikTok did not return the maximum video duration for this account.")
    if duration > int(max_duration):
        raise TikTokAPIError(
            f"This video is {duration:.1f} seconds, longer than the "
            f"{int(max_duration)}-second limit for this TikTok account."
        )
    if len(caption.encode("utf-16-le")) // 2 > 2200:
        raise TikTokAPIError("TikTok captions must not exceed 2,200 characters.")

    chunk_size = size if size <= MAX_CHUNK_BYTES else min(
        MAX_CHUNK_BYTES, max(CHUNK_BYTES, math.ceil(size / math.ceil(size / MAX_CHUNK_BYTES)))
    )
    chunk_count = math.ceil(size / chunk_size)
    init = _post_json(
        "/v2/post/publish/video/init/",
        access_token,
        {
            "post_info": {
                "title": caption,
                "privacy_level": privacy_level,
                "disable_duet": not allow_duet or creator_info.get("duet_disabled") is True,
                "disable_comment": not allow_comment or creator_info.get("comment_disabled") is True,
                "disable_stitch": not allow_stitch or creator_info.get("stitch_disabled") is True,
                "brand_content_toggle": brand_content,
                "brand_organic_toggle": brand_organic,
            },
            "source_info": {
                "source": "FILE_UPLOAD",
                "video_size": size,
                "chunk_size": chunk_size,
                "total_chunk_count": chunk_count,
            },
        },
    ).get("data", {})
    publish_id = init.get("publish_id")
    upload_url = init.get("upload_url")
    if not publish_id or not upload_url:
        raise TikTokAPIError("TikTok did not return the video upload session.")

    sent = 0
    try:
        with open(local_file, "rb") as video:
            for chunk_index in range(chunk_count):
                chunk = video.read(chunk_size)
                if not chunk:
                    raise TikTokAPIError("Video file ended before the TikTok upload completed.")
                first_byte = sent
                last_byte = sent + len(chunk) - 1
                try:
                    mime_type = mimetypes.guess_type(local_file)[0] or "video/mp4"
                    response = httpx.put(
                        upload_url,
                        content=chunk,
                        headers={
                            "Content-Type": mime_type,
                            "Content-Length": str(len(chunk)),
                            "Content-Range": f"bytes {first_byte}-{last_byte}/{size}",
                        },
                        timeout=180,
                    )
                except httpx.HTTPError as exc:
                    raise TikTokAPIError(
                        f"Unable to upload video to TikTok: {exc}", retryable=True
                    ) from exc
                if response.status_code not in (200, 201, 206):
                    raise TikTokAPIError(
                        f"TikTok video upload failed ({response.status_code}): {response.text[:200]}",
                        retryable=response.status_code == 429 or response.status_code >= 500,
                    )
                sent += len(chunk)
    except OSError as exc:
        raise TikTokAPIError(f"Unable to read the selected video: {exc}") from exc
    return publish_id


def get_publish_status(access_token: str, publish_id: str) -> dict:
    return _post_json(
        "/v2/post/publish/status/fetch/",
        access_token,
        {"publish_id": publish_id},
    ).get("data", {})
