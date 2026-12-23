# FB Auto-Poster (backend)

FastAPI backend cho app đăng bài Facebook tự động, nhiều user / nhiều Page,
hỗ trợ text + ảnh + video, có lịch đăng qua Celery.

## Chạy nhanh

```bash
cp .env.example .env
# điền FB_APP_ID, FB_APP_SECRET, TOKEN_ENCRYPTION_KEY (xem hướng dẫn trong .env.example)
docker compose up --build
```

API chạy ở `http://localhost:8000`, docs tự sinh ở `/docs`.

## Setup app trên Meta for Developers

1. Tạo app tại https://developers.facebook.com/apps
2. Thêm sản phẩm **Facebook Login for Business**
3. Redirect URI: giống `FB_REDIRECT_URI` trong `.env`
4. Xin các quyền: `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`
   - Test với Page do chính bạn quản lý thì không cần App Review.
   - Muốn user khác kết nối Page của họ → phải qua **App Review** + **Business Verification**.

## Luồng hoạt động

1. User đăng ký/đăng nhập vào app của bạn (JWT riêng, không phải Facebook login).
2. Frontend gọi `GET /auth/facebook/login-url` → mở URL đó cho user duyệt quyền trên Facebook.
3. Facebook redirect về `FB_REDIRECT_URI?code=...` → frontend gửi `code` này tới
   `GET /auth/facebook/callback?code=...` (kèm JWT của user) → backend đổi code lấy token,
   lấy danh sách Page, lưu token đã mã hóa vào DB.
4. User tạo bài đăng: `POST /posts/upload-media` để lấy `media_url`, rồi
   `POST /posts` với `caption`, `media_type`, `media_path` (chính là media_url), `scheduled_at`
   (bỏ trống = đăng ngay), `target_account_ids` (danh sách Page muốn đăng).
5. Nếu đăng ngay → Celery worker xử lý liền. Nếu có lịch → `celery beat` quét mỗi phút,
   tới giờ sẽ tự đẩy vào hàng đợi.

## Lưu ý quan trọng

- **Media phải có URL public**: Facebook API kéo ảnh/video qua URL, không nhận file trực tiếp
  theo cách đơn giản này. Trong `.env`, `MEDIA_BASE_URL` phải trỏ tới domain thật (không phải
  `localhost`) khi deploy production — dùng S3/CDN sẽ ổn định hơn thư mục local.
- **Page access token** lấy từ `/me/accounts` bằng long-lived user token thì bản thân nó
  gần như không hết hạn, nhưng vẫn nên có job định kỳ gọi lại để refresh phòng trường hợp
  user đổi mật khẩu Facebook hoặc thu hồi quyền.
- Video lớn nên dùng **resumable upload API** của Facebook thay vì `file_url` đơn giản này
  nếu bạn cần upload file base64/binary thay vì để Facebook tự pull.

## Cấu trúc

```
app/
  main.py            - FastAPI entrypoint
  database.py        - SQLAlchemy engine/session
  models.py          - User, SocialAccount, Post, PostTarget
  schemas.py         - Pydantic request/response models
  security.py        - JWT auth, password hashing, token encryption
  facebook_service.py- Toàn bộ lời gọi Graph API
  tasks.py           - Celery worker + beat (lịch đăng)
  routers/
    auth.py          - Đăng ký/đăng nhập, OAuth Facebook, danh sách Page
    posts.py         - Tạo/xem bài đăng, upload media
```
