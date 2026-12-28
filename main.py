import os
import asyncio
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

from app.database import ensure_schema
from app.routers import auth, posts, chatbot, products
from app.routers.chatbot import poll_recent_comments
from app.tasks import (
    claim_due_posts,
    dispatch_post_publish,
    poll_pending_tiktok_posts,
    _is_redis_available,
)

logger = logging.getLogger(__name__)

MEDIA_DIR = os.getenv("MEDIA_DIR", "media")
os.makedirs(MEDIA_DIR, exist_ok=True)


async def _embedded_scheduler_loop(stop_event: asyncio.Event):
    """
    Lightweight local scheduler so scheduled posts and comment auto-replies execute
    automatically even without Celery/Redis or Meta Webhooks.
    """
    while not stop_event.is_set():
        try:
            # Skip if Celery/Redis is actively handling beat, unless explicitly requested
            if os.getenv("FORCE_EMBEDDED_SCHEDULER", "false").lower() == "true" or not _is_redis_available():
                due_ids = await asyncio.to_thread(claim_due_posts)
                for post_id in due_ids:
                    dispatch_post_publish(post_id)
            if os.getenv("ENABLE_COMMENT_POLLING", "true").lower() == "true":
                await asyncio.to_thread(poll_recent_comments)
            await asyncio.to_thread(poll_pending_tiktok_posts)
        except Exception:
            logger.exception("Embedded scheduler sweep error")

        try:
            await asyncio.wait_for(stop_event.wait(), timeout=15.0)
        except asyncio.TimeoutError:
            pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_schema()
    stop_event = asyncio.Event()
    scheduler_task = None
    if os.getenv("ENABLE_EMBEDDED_SCHEDULER", "true").lower() == "true":
        scheduler_task = asyncio.create_task(_embedded_scheduler_loop(stop_event))
    try:
        yield
    finally:
        stop_event.set()
        if scheduler_task is not None:
            await scheduler_task


app = FastAPI(title="FB Auto-Poster API", version="2.0.0", lifespan=lifespan)

raw_origins = os.getenv("CORS_ORIGINS", "")
cors_origins = [o.strip() for o in raw_origins.split(",") if o.strip()] if raw_origins else [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:8080",
    "http://127.0.0.1:8080",
]
frontend_origin_env = os.getenv("FRONTEND_ORIGIN", "").strip().rstrip("/")
if frontend_origin_env and frontend_origin_env not in cors_origins:
    cors_origins.append(frontend_origin_env)

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$|^https://[a-zA-Z0-9-]+\.vercel\.app$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/media", StaticFiles(directory=MEDIA_DIR), name="media")

app.include_router(auth.router)
app.include_router(posts.router)
app.include_router(chatbot.router)
app.include_router(chatbot.webhook_router)
app.include_router(products.router)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "redis_celery_available": _is_redis_available(),
    }


@app.get("/auth.html")
def oauth_https_relay(request: Request):
    """
    HTTPS OAuth relay for Live Meta Apps:
    Meta redirects to https://<public-domain>/auth.html?code=...&state=...,
    and we immediately bounce back to local Flutter Web auth.html to complete popup postMessage.
    """
    frontend_origin = os.getenv("FRONTEND_ORIGIN", "http://localhost:3000").rstrip("/")
    qs = request.url.query
    target = f"{frontend_origin}/auth.html" + (f"?{qs}" if qs else "")
    return RedirectResponse(url=target, status_code=302)


@app.api_route("/privacy", methods=["GET", "HEAD"], response_class=HTMLResponse)
def privacy_policy():
    return """<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Chính sách quyền riêng tư - FB Auto-Poster</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; max-width: 720px; margin: 40px auto; padding: 0 20px; line-height: 1.6; color: #1e293b; }
    h1 { color: #1877f2; }
  </style>
</head>
<body>
  <h1>Chính sách quyền riêng tư (Privacy Policy)</h1>
  <p>Ứng dụng <strong>FB Auto-Poster (appdangbai)</strong> chỉ sử dụng quyền truy cập Facebook Pages do chính người dùng cấp phép để:</p>
  <ul>
    <li>Hiển thị danh sách Trang Facebook mà người dùng quản lý.</li>
    <li>Đăng bài viết (văn bản, hình ảnh, video, liên kết) và hẹn giờ đăng bài theo yêu cầu.</li>
    <li>Đọc tương tác cơ bản và tự động trả lời bình luận trên Trang theo quy tắc do người dùng cấu hình.</li>
  </ul>
  <p>Chúng tôi không bán, chia sẻ hoặc sử dụng dữ liệu người dùng cho bất kỳ mục đích quảng cáo hoặc bên thứ ba nào.</p>
  <p>Người dùng có thể ngắt kết nối Trang hoặc thu hồi quyền truy cập bất kỳ lúc nào tại <em>Cài đặt Facebook &gt; Tích hợp doanh nghiệp</em>, hoặc yêu cầu xóa dữ liệu bằng cách liên hệ email quản trị viên.</p>
</body>
</html>"""


@app.api_route("/terms", methods=["GET", "HEAD"], response_class=HTMLResponse)
def terms_of_service():
    return """<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Điều khoản sử dụng - FB Auto-Poster</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; max-width: 720px; margin: 40px auto; padding: 0 20px; line-height: 1.6; color: #1e293b; }
    h1 { color: #1877f2; }
  </style>
</head>
<body>
  <h1>Điều khoản sử dụng</h1>
  <p>Ứng dụng <strong>FB Auto-Poster (appdangbai)</strong> hỗ trợ quản trị viên tự động hóa việc đăng bài và trả lời bình luận trên các Trang Facebook do mình sở hữu hoặc quản lý, tuân thủ chính sách nền tảng Meta.</p>
</body>
</html>"""


@app.api_route("/data-deletion", methods=["GET", "HEAD"], response_class=HTMLResponse)
def data_deletion_instructions():
    return """<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Hướng dẫn xóa dữ liệu người dùng - FB Auto-Poster</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; max-width: 720px; margin: 40px auto; padding: 0 20px; line-height: 1.6; color: #1e293b; }
    h1 { color: #1877f2; }
    ol { padding-left: 20px; }
  </style>
</head>
<body>
  <h1>Hướng dẫn xóa dữ liệu người dùng (Data Deletion Instructions)</h1>
  <p>Ứng dụng <strong>FB Auto-Poster (appdangbai)</strong> tôn trọng quyền riêng tư của bạn. Bạn có thể tự xóa hoặc yêu cầu xóa toàn bộ dữ liệu liên quan đến tài khoản Facebook theo các bước sau:</p>
  <ol>
    <li><strong>Ngắt kết nối Trang trực tiếp trong ứng dụng:</strong> Đăng nhập vào <em>FB Auto-Poster</em> → mục <strong>Trang</strong> → bấm biểu tượng xóa cạnh Trang Facebook muốn gỡ bỏ. Hệ thống sẽ xóa token truy cập và dữ liệu liên kết của Trang đó ngay lập tức.</li>
    <li><strong>Thu hồi quyền từ phía Facebook:</strong> Vào <em>Facebook → Cài đặt &amp; quyền riêng tư → Cài đặt → Tích hợp doanh nghiệp (Business Integrations)</em> → chọn <strong>appdangbaimoi</strong> → bấm <strong>Gỡ (Remove)</strong>.</li>
    <li><strong>Yêu cầu xóa toàn bộ tài khoản &amp; lịch sử:</strong> Gửi email yêu cầu đến quản trị viên ứng dụng kèm địa chỉ email đăng nhập. Toàn bộ dữ liệu sẽ được xóa vĩnh viễn trong vòng 48 giờ.</li>
  </ol>
</body>
</html>"""
