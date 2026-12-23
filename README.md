# Multi-Platform Auto-Poster (backend)

FastAPI backend cho app đăng bài Facebook/TikTok, nhiều user / nhiều tài khoản.
Facebook hỗ trợ text + ảnh + video; TikTok MVP hỗ trợ video riêng tư và hẹn giờ.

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

## Setup TikTok for Developers (MVP)

1. Tạo app TikTok, thêm **Login Kit** và **Content Posting API**, bật **Direct Post**.
2. Yêu cầu các scope `user.info.basic` và `video.publish`.
3. Đăng ký HTTPS redirect URI chính xác, ví dụ
   `https://<frontend-domain>/auth.html`. URI này phải giống `TIKTOK_REDIRECT_URI`
   trên Render và được khai báo trong TikTok Developer Portal.
4. Cấu hình Render variables `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET` và
   `TIKTOK_REDIRECT_URI`. Không đưa client secret vào Flutter.
5. Màn hình kết nối TikTok hiện chỉ hỗ trợ Flutter Web. Trước khi đăng, người dùng
   phải chọn thủ công quyền riêng tư, cài đặt tương tác, disclosure thương mại (nếu
   có), và xác nhận Music Usage Confirmation. App kiểm tra Creator Info và trạng thái
   đăng; video được chuyển tới TikTok bằng FILE_UPLOAD.

**Giới hạn quan trọng:** app chưa qua Content Posting API Audit nên chỉ có thể đăng
ở chế độ **Chỉ mình tôi (SELF_ONLY)**. TikTok cũng giới hạn app chưa Audit tối đa
5 người đăng trong 24 giờ. Bản MVP hiện giới hạn video TikTok ở MP4/MOV; video chờ
TikTok xử lý sẽ giữ trạng thái `publishing` và được scheduler kiểm tra tiếp.

## Luồng hoạt động

1. User đăng ký/đăng nhập vào app của bạn (JWT riêng, không phải Facebook login).
2. Frontend gọi `GET /auth/facebook/login-url` → mở URL đó cho user duyệt quyền trên Facebook.
3. Facebook redirect về `FB_REDIRECT_URI?code=...` → frontend gửi `code` này tới
   `GET /auth/facebook/callback?code=...` (kèm JWT của user) → backend đổi code lấy token,
   lấy danh sách Page, lưu token đã mã hóa vào DB.
4. User tạo bài đăng: `POST /posts/upload-media` để lấy `media_url`, rồi
   `POST /posts` với `caption`, `media_type`, `media_path` (chính là media_url), `scheduled_at`
   (bỏ trống = đăng ngay), `target_account_ids` (danh sách tài khoản muốn đăng).
5. Nếu đăng ngay → Celery worker xử lý liền. Nếu có lịch → `celery beat` quét mỗi phút,
   tới giờ sẽ tự đẩy vào hàng đợi.
6. TikTok dùng cùng bảng `social_accounts` và `post_targets`; access/refresh token được
   mã hóa. Refresh token được xoay vòng và trạng thái publish được poll qua scheduler.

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
  facebook_service.py- Toàn bộ lời gọi Facebook Graph API
  tiktok_service.py  - TikTok OAuth tokens, Creator Info và Content Posting API
  tasks.py           - Celery worker + beat (lịch đăng)
  routers/
    auth.py          - Đăng ký/đăng nhập, OAuth Facebook, danh sách Page
    posts.py         - Tạo/xem bài đăng, upload media
```
