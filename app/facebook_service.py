import os
import json
import mimetypes
from urllib.parse import urlparse
from typing import Optional
import httpx
from dotenv import load_dotenv

load_dotenv()

GRAPH_VERSION = "v21.0"
GRAPH_URL = f"https://graph.facebook.com/{GRAPH_VERSION}"
GRAPH_VIDEO_URL = f"https://graph-video.facebook.com/{GRAPH_VERSION}"

FB_APP_ID = os.getenv("FB_APP_ID")
FB_APP_SECRET = os.getenv("FB_APP_SECRET")
FB_REDIRECT_URI = os.getenv("FB_REDIRECT_URI")
MEDIA_DIR = os.getenv("MEDIA_DIR", "media")
MEDIA_BASE_URL = os.getenv("MEDIA_BASE_URL", "http://localhost:8000/media")


class FacebookAPIError(Exception):
    pass


def _parse_response(r: httpx.Response) -> dict:
    try:
        data = r.json()
    except ValueError:
        raise FacebookAPIError(f"Facebook API returned non-JSON ({r.status_code}): {r.text[:200]}")
    if "error" in data:
        err = data["error"]
        msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
        raise FacebookAPIError(msg)
    return data


def _get(path: str, params: dict) -> dict:
    r = httpx.get(f"{GRAPH_URL}/{path}", params=params, timeout=30)
    return _parse_response(r)


def _post(path: str, params: dict = None, data: dict = None, files: dict = None, base_url: str = GRAPH_URL, timeout: int = 60) -> dict:
    r = httpx.post(f"{base_url}/{path}", params=params, data=data, files=files, timeout=timeout)
    return _parse_response(r)


def _resolve_local_media_file(media_url: Optional[str]) -> Optional[str]:
    """
    If media_url refers to a file in our local MEDIA_DIR (e.g. http://localhost:8000/media/abc.jpg),
    return its safe local filesystem path so we can upload bytes directly to Facebook Graph API.
    """
    if not media_url:
        return None

    media_root = os.path.abspath(MEDIA_DIR)
    candidate_name = None

    if media_url.startswith(MEDIA_BASE_URL.rstrip("/") + "/"):
        candidate_name = media_url[len(MEDIA_BASE_URL.rstrip("/") + "/"):]
    else:
        parsed = urlparse(media_url)
        if parsed.path.startswith("/media/"):
            candidate_name = parsed.path[len("/media/"):]
        elif not parsed.scheme:
            candidate_name = os.path.basename(media_url)

    if not candidate_name:
        return None

    safe_name = os.path.basename(candidate_name)
    full_path = os.path.abspath(os.path.join(media_root, safe_name))
    if not full_path.startswith(media_root):
        return None
    if os.path.isfile(full_path):
        return full_path
    return None


def _is_localhost_url(url: Optional[str]) -> bool:
    if not url:
        return False
    host = (urlparse(url).hostname or "").lower()
    return host in {"localhost", "127.0.0.1", "0.0.0.0", "10.0.2.2"}


def exchange_code_for_user_token(code: str, redirect_uri: Optional[str] = None) -> str:
    """Step 1: exchange OAuth `code` from the login redirect for a short-lived user token."""
    data = _get("oauth/access_token", {
        "client_id": FB_APP_ID,
        "client_secret": FB_APP_SECRET,
        "redirect_uri": redirect_uri or FB_REDIRECT_URI,
        "code": code,
    })
    return data["access_token"]


def get_long_lived_user_token(short_lived_token: str) -> str:
    """Step 2: exchange short-lived token for a long-lived one (~60 days)."""
    data = _get("oauth/access_token", {
        "grant_type": "fb_exchange_token",
        "client_id": FB_APP_ID,
        "client_secret": FB_APP_SECRET,
        "fb_exchange_token": short_lived_token,
    })
    return data["access_token"]


def get_user_pages(long_lived_user_token: str) -> list[dict]:
    """Step 3: list Pages the user manages, each with its own (effectively long-lived) Page token."""
    data = _get("me/accounts", {"access_token": long_lived_user_token, "limit": 100})
    return data.get("data", [])


def verify_page_token(page_id: str, page_token: str) -> dict:
    """Verify Page token validity and retrieve basic Page info."""
    return _get(page_id, {
        "fields": "id,name,fan_count,link",
        "access_token": page_token,
    })


def get_post_engagement(fb_post_id: str, page_token: str) -> dict:
    """Fetch engagement summary (likes, comments, shares, permalink) for a published post."""
    data = _get(fb_post_id, {
        "fields": "id,permalink_url,shares,likes.summary(true),comments.summary(true)",
        "access_token": page_token,
    })
    likes_count = ((data.get("likes") or {}).get("summary") or {}).get("total_count", 0)
    comments_count = ((data.get("comments") or {}).get("summary") or {}).get("total_count", 0)
    shares_count = (data.get("shares") or {}).get("count", 0)
    return {
        "fb_post_id": data.get("id", fb_post_id),
        "permalink_url": data.get("permalink_url"),
        "likes": likes_count,
        "comments": comments_count,
        "shares": shares_count,
    }


def reply_to_comment(comment_id: str, page_token: str, message: str) -> str:
    """Post a public reply under a Facebook comment (requires pages_manage_engagement)."""
    data = _post(f"{comment_id}/comments", data={
        "message": message,
        "access_token": page_token,
    })
    return data["id"]


def _build_quick_replies(quick_replies: Optional[list[str]]) -> list[dict]:
    """Build Messenger quick_replies payload (max 13 items, each title <= 20 chars)."""
    if not quick_replies:
        return []
    built = []
    for item in quick_replies[:13]:
        label = item.strip()
        if not label:
            continue
        title = label[:20]
        built.append({
            "content_type": "text",
            "title": title,
            "payload": label,
        })
    return built


def send_private_reply(
    page_id: str,
    comment_id: str,
    page_token: str,
    message: str,
    quick_replies: Optional[list[str]] = None,
) -> str:
    """Send a Messenger Private Reply to a commenter (requires pages_messaging)."""
    msg_payload: dict = {"text": message}
    qr = _build_quick_replies(quick_replies)
    if qr:
        msg_payload["quick_replies"] = qr

    r = httpx.post(
        f"{GRAPH_URL}/{page_id}/messages",
        params={"access_token": page_token},
        json={
            "recipient": {"comment_id": comment_id},
            "message": msg_payload,
        },
        timeout=30,
    )
    data = _parse_response(r)
    return data.get("message_id") or data.get("id", "")


def send_messenger_message(
    page_id: str,
    recipient_psid: str,
    page_token: str,
    message: str,
    quick_replies: Optional[list[str]] = None,
) -> str:
    """Send a Messenger reply (with optional Quick Replies) to a user PSID."""
    msg_payload: dict = {"text": message}
    qr = _build_quick_replies(quick_replies)
    if qr:
        msg_payload["quick_replies"] = qr

    r = httpx.post(
        f"{GRAPH_URL}/{page_id}/messages",
        params={"access_token": page_token},
        json={
            "recipient": {"id": recipient_psid},
            "messaging_type": "RESPONSE",
            "message": msg_payload,
        },
        timeout=30,
    )
    data = _parse_response(r)
    return data.get("message_id") or data.get("id", "")


def send_messenger_image(
    page_id: str,
    recipient_psid: str,
    page_token: str,
    image_url: str,
) -> str:
    """Send a single image attachment on Messenger from a public HTTPS URL."""
    r = httpx.post(
        f"{GRAPH_URL}/{page_id}/messages",
        params={"access_token": page_token},
        json={
            "recipient": {"id": recipient_psid},
            "messaging_type": "RESPONSE",
            "message": {
                "attachment": {
                    "type": "image",
                    "payload": {
                        "url": image_url,
                        "is_reusable": True,
                    },
                }
            },
        },
        timeout=30,
    )
    data = _parse_response(r)
    return data.get("message_id") or data.get("id", "")


def subscribe_page_webhooks(page_id: str, page_token: str, fields: str = "feed") -> dict:
    """Subscribe a Facebook Page to this App's webhooks (requires pages_manage_metadata)."""
    return _post(
        f"{page_id}/subscribed_apps",
        data={"subscribed_fields": fields, "access_token": page_token},
    )


def get_page_recent_comments(page_id: str, page_token: str, posts_limit: int = 10) -> list[dict]:
    """Fetch recent posts and their top-level comments for polling fallback."""
    data = _get(f"{page_id}/posts", {
        "fields": "id,comments.limit(25){id,message,from,created_time,comments.limit(10){from}}",
        "limit": posts_limit,
        "access_token": page_token,
    })
    items = []
    for post in data.get("data", []):
        fb_post_id = post.get("id")
        comments = ((post.get("comments") or {}).get("data") or [])
        for c in comments:
            replies = ((c.get("comments") or {}).get("data") or [])
            already_replied_by_page = any(
                str((r.get("from") or {}).get("id", "")) == str(page_id)
                for r in replies
            )
            sender = c.get("from") or {}
            items.append({
                "fb_post_id": fb_post_id,
                "fb_comment_id": str(c.get("id", "")),
                "commenter_id": str(sender.get("id")) if sender.get("id") else None,
                "commenter_name": sender.get("name"),
                "comment_text": c.get("message") or "",
                "already_replied_by_page": already_replied_by_page,
            })
    return items


def publish_text(page_id: str, page_token: str, message: str, link_url: Optional[str] = None) -> str:
    payload = {"message": message, "access_token": page_token}
    if link_url:
        payload["link"] = link_url
    data = _post(f"{page_id}/feed", data=payload)
    return data["id"]


def _upload_photo(page_id: str, page_token: str, image_url: str, caption: str = "", published: bool = True) -> dict:
    local_file = _resolve_local_media_file(image_url)
    payload = {
        "caption": caption,
        "published": "true" if published else "false",
        "access_token": page_token,
    }
    if local_file and (_is_localhost_url(image_url) or os.path.isfile(local_file)):
        mime_type = mimetypes.guess_type(local_file)[0] or "image/jpeg"
        with open(local_file, "rb") as f:
            return _post(
                f"{page_id}/photos",
                data=payload,
                files={"source": (os.path.basename(local_file), f, mime_type)},
            )
    payload["url"] = image_url
    return _post(f"{page_id}/photos", data=payload)


def publish_photo(page_id: str, page_token: str, image_url: str, caption: str = "") -> str:
    data = _upload_photo(page_id, page_token, image_url, caption=caption, published=True)
    return data.get("post_id") or data["id"]


def publish_multi_photos(page_id: str, page_token: str, image_urls: list[str], caption: str = "") -> str:
    attached = {}
    for idx, url in enumerate(image_urls):
        uploaded = _upload_photo(page_id, page_token, url, caption="", published=False)
        attached[f"attached_media[{idx}]"] = json.dumps({"media_fbid": uploaded["id"]})

    payload = {
        "message": caption or "",
        "access_token": page_token,
        **attached,
    }
    data = _post(f"{page_id}/feed", data=payload)
    return data["id"]


def publish_video(page_id: str, page_token: str, video_url: str, description: str = "") -> str:
    local_file = _resolve_local_media_file(video_url)
    payload = {
        "description": description,
        "access_token": page_token,
    }
    if local_file and (_is_localhost_url(video_url) or os.path.isfile(local_file)):
        mime_type = mimetypes.guess_type(local_file)[0] or "video/mp4"
        with open(local_file, "rb") as f:
            data = _post(
                f"{page_id}/videos",
                data=payload,
                files={"source": (os.path.basename(local_file), f, mime_type)},
                base_url=GRAPH_VIDEO_URL,
                timeout=180,
            )
        return data["id"]

    payload["file_url"] = video_url
    data = _post(f"{page_id}/videos", data=payload, timeout=120)
    return data["id"]


def publish_post_to_page(
    page_id: str,
    page_token: str,
    media_type: str,
    media_url: Optional[str],
    caption: str,
    media_urls: Optional[list[str]] = None,
    link_url: Optional[str] = None,
) -> str:
    """Dispatch based on media_type. Supports local binary upload as well as public URLs."""
    urls = [u for u in (media_urls or []) if u]
    if not urls and media_url:
        urls = [media_url]

    if media_type == "image" and urls:
        return publish_multi_photos(page_id, page_token, urls, caption or "")
    if media_type == "video" and urls:
        return publish_video(page_id, page_token, urls[0], caption or "")
    if media_type == "link" and link_url:
        return publish_text(page_id, page_token, caption or "", link_url=link_url)
    return publish_text(page_id, page_token, caption or "", link_url=link_url)
