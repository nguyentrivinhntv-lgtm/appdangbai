import os
import sys
import io
import tempfile
import datetime
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Configure isolated test DB before importing app modules
_TEST_DIR = tempfile.mkdtemp(prefix="fb_autopost_test_")
os.environ["DATABASE_URL"] = f"sqlite:///{os.path.join(_TEST_DIR, 'test.db')}"
os.environ["MEDIA_DIR"] = os.path.join(_TEST_DIR, "media")
os.environ["MEDIA_BASE_URL"] = "http://localhost:8000/media"
os.environ["USE_CELERY"] = "false"
os.environ["ENABLE_EMBEDDED_SCHEDULER"] = "false"
os.environ["FB_APP_ID"] = "test_app_id"
os.environ["FB_APP_SECRET"] = "test_app_secret"
os.environ["FB_REDIRECT_URI"] = "http://localhost:3000/auth.html"

from fastapi import BackgroundTasks, HTTPException, UploadFile  # noqa: E402
from fastapi.security import OAuth2PasswordRequestForm  # noqa: E402
from main import app, health  # noqa: E402
from app.database import SessionLocal, ensure_schema  # noqa: E402
from app import models, schemas, security, tasks, facebook_service  # noqa: E402
from app.routers import auth as auth_router  # noqa: E402
from app.routers import posts as posts_router  # noqa: E402
from app.routers import chatbot as chatbot_router  # noqa: E402


class TestFBAutoPosterBackend(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_schema()

    def setUp(self):
        self.db = SessionLocal()

    def tearDown(self):
        self.db.close()

    def _create_user_and_token(self, email: str, password: str = "secret123") -> tuple[models.User, str]:
        existing = self.db.query(models.User).filter_by(email=email).first()
        if not existing:
            user = auth_router.register(
                schemas.UserCreate(email=email, password=password),
                db=self.db,
            )
        else:
            user = existing
        form = OAuth2PasswordRequestForm(username=email, password=password, scope="")
        tok = auth_router.login(form_data=form, db=self.db)
        resolved = security.get_current_user(token=tok["access_token"], db=self.db)
        return resolved, tok["access_token"]

    def _seed_page(self, user: models.User, fb_page_id: str, page_name: str) -> models.SocialAccount:
        acc = models.SocialAccount(
            user_id=user.id,
            fb_page_id=fb_page_id,
            page_name=page_name,
            encrypted_page_token=security.encrypt_token(f"token_{fb_page_id}"),
            is_active=True,
        )
        self.db.add(acc)
        self.db.commit()
        self.db.refresh(acc)
        return acc

    def _run_bg(self, bg: BackgroundTasks):
        for task in bg.tasks:
            task.func(*task.args, **task.kwargs)

    def test_routes_registered_and_health(self):
        paths = {r.path for r in app.routes}
        self.assertIn("/health", paths)
        self.assertIn("/auth/me", paths)
        self.assertIn("/auth/facebook/pages/{account_id}", paths)
        self.assertIn("/posts/stats", paths)
        self.assertIn("/posts/{post_id}/retry", paths)
        self.assertIn("/posts/{post_id}/duplicate", paths)
        self.assertIn("/posts/{post_id}/engagement", paths)
        self.assertEqual(health()["status"], "ok")

    def test_facebook_oauth_state_and_pages_crud(self):
        user, _ = self._create_user_and_token("oauth@example.com")
        login_data = auth_router.facebook_login_url(current_user=user)
        self.assertIn("state=", login_data["url"])
        self.assertTrue(security.verify_oauth_state(login_data["state"]))

        # OAuth state JWT must not be accepted as a user auth token
        with self.assertRaises(HTTPException) as ctx:
            security.get_current_user(token=login_data["state"], db=self.db)
        self.assertEqual(ctx.exception.status_code, 401)

        with patch("app.facebook_service.exchange_code_for_user_token", return_value="short_tok"), \
             patch("app.facebook_service.get_long_lived_user_token", return_value="long_tok"), \
             patch("app.facebook_service.get_user_pages", return_value=[
                 {"id": "111222", "name": "My Shop Page", "access_token": "page_tok_1"}
             ]), \
             patch("app.facebook_service.subscribe_page_webhooks", return_value={"success": True}):
            cb = auth_router.facebook_callback(
                code="fake_code",
                state=login_data["state"],
                db=self.db,
                current_user=user,
            )
            self.assertEqual(cb["count"], 1)

        pages = auth_router.list_pages(include_inactive=False, db=self.db, current_user=user)
        self.assertEqual(len(pages), 1)
        page_id = pages[0].id

        updated = auth_router.update_page(
            account_id=page_id,
            payload=schemas.SocialAccountUpdate(is_active=False),
            db=self.db,
            current_user=user,
        )
        self.assertFalse(updated.is_active)
        self.assertEqual(len(auth_router.list_pages(include_inactive=False, db=self.db, current_user=user)), 0)
        self.assertEqual(len(auth_router.list_pages(include_inactive=True, db=self.db, current_user=user)), 1)

    def test_upload_validation_multi_page_partial_retry_and_local_binary_resolution(self):
        user, _ = self._create_user_and_token("publisher@example.com")
        p1 = self._seed_page(user, "pg_ok", "Page OK")
        p2 = self._seed_page(user, "pg_fail", "Page Fail")

        # Reject invalid extension
        bad_file = UploadFile(filename="evil.exe", file=io.BytesIO(b"MZ"))
        with self.assertRaises(HTTPException) as ctx:
            posts_router.upload_media(file=bad_file, current_user=user)
        self.assertEqual(ctx.exception.status_code, 400)

        # Valid image upload + local file resolution
        good_file = UploadFile(filename="photo.jpg", file=io.BytesIO(b"\xff\xd8\xff\xe0test"))
        up = posts_router.upload_media(file=good_file, current_user=user)
        media_url = up["media_url"]
        self.assertEqual(up["media_type"], "image")
        resolved_local = facebook_service._resolve_local_media_file(media_url)
        self.assertIsNotNone(resolved_local)
        self.assertTrue(os.path.isfile(resolved_local))

        def fake_publish(page_id, page_token, media_type, media_url, caption, media_urls=None, link_url=None):
            if page_id == "pg_fail":
                raise facebook_service.FacebookAPIError("Rate limit exceeded")
            return f"fb_post_{page_id}"

        bg = BackgroundTasks()
        payload = schemas.PostCreate(
            caption="Hello multi-page!",
            media_type="image",
            media_path=media_url,
            media_paths=[media_url],
            target_account_ids=[p1.id, p2.id],
        )
        with patch("app.facebook_service.publish_post_to_page", side_effect=fake_publish):
            post = posts_router.create_post(payload=payload, background_tasks=bg, db=self.db, current_user=user)
            self._run_bg(bg)

        self.db.expire_all()
        refreshed = posts_router.get_post(post_id=post.id, db=self.db, current_user=user)
        self.assertEqual(refreshed.status.value, "partial")
        t_map = {t.fb_page_id: t for t in refreshed.targets}
        self.assertEqual(t_map["pg_ok"].status.value, "published")
        self.assertEqual(t_map["pg_fail"].status.value, "failed")
        self.assertIn("Rate limit", t_map["pg_fail"].error_message)

        # Retry should ONLY retry pg_fail
        called_pages = []

        def fake_retry(page_id, page_token, media_type, media_url, caption, media_urls=None, link_url=None):
            called_pages.append(page_id)
            return f"fb_post_{page_id}_retry"

        bg2 = BackgroundTasks()
        with patch("app.facebook_service.publish_post_to_page", side_effect=fake_retry):
            posts_router.retry_post(post_id=post.id, background_tasks=bg2, db=self.db, current_user=user)
            self._run_bg(bg2)

        self.db.expire_all()
        after_retry = posts_router.get_post(post_id=post.id, db=self.db, current_user=user)
        self.assertEqual(called_pages, ["pg_fail"])
        self.assertEqual(after_retry.status.value, "published")

    def test_draft_schedule_timezone_claim_and_duplicate(self):
        user, _ = self._create_user_and_token("scheduler@example.com")
        p1 = self._seed_page(user, "pg_sched", "Sched Page")

        draft = posts_router.create_post(
            payload=schemas.PostCreate(
                caption="Draft caption",
                media_type="text",
                is_draft=True,
                target_account_ids=[],
            ),
            background_tasks=BackgroundTasks(),
            db=self.db,
            current_user=user,
        )
        self.assertEqual(draft.status.value, "draft")

        # +07:00 timezone offset normalized to naive UTC
        past_vn = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=7))) - datetime.timedelta(minutes=5)
        scheduled = posts_router.update_post(
            post_id=draft.id,
            payload=schemas.PostUpdate(
                scheduled_at=past_vn,
                target_account_ids=[p1.id],
                is_draft=False,
            ),
            background_tasks=BackgroundTasks(),
            db=self.db,
            current_user=user,
        )
        self.assertEqual(scheduled.status.value, "scheduled")
        self.assertIsNone(scheduled.scheduled_at.tzinfo)

        claimed_1 = tasks.claim_due_posts()
        self.assertIn(draft.id, claimed_1)
        claimed_2 = tasks.claim_due_posts()
        self.assertNotIn(draft.id, claimed_2)

        dup = posts_router.duplicate_post(post_id=draft.id, db=self.db, current_user=user)
        self.assertEqual(dup.status.value, "draft")
        self.assertEqual(dup.caption, "Draft caption")

        stats = posts_router.post_stats(db=self.db, current_user=user)
        self.assertGreaterEqual(stats.total, 2)

    def test_chatbot_rules_simulate_webhook_and_deduplication(self):
        user, _ = self._create_user_and_token("chatbot@example.com")
        page = self._seed_page(user, "pg_bot_1", "Bot Shop Page")

        rule = chatbot_router.create_rule(
            payload=schemas.AutoReplyRuleCreate(
                name="Báo giá tự động",
                social_account_id=page.id,
                keywords="giá, bao nhiêu, ib",
                reply_comment="Chào {name}, shop đã inbox rồi nhé!",
                private_message="Chào {name}, giá sản phẩm là 199k ạ!",
            ),
            db=self.db,
            current_user=user,
        )
        self.assertTrue(rule.is_active)

        # Simulate matching comment
        sim = chatbot_router.simulate_comment(
            payload=schemas.ChatbotSimulateRequest(
                comment_text="Shop ơi áo này bao nhiêu vậy?",
                source="comment",
                social_account_id=page.id,
                commenter_name="Minh",
                save_log=True,
            ),
            db=self.db,
            current_user=user,
        )
        self.assertTrue(sim["matched"])
        self.assertIn("Minh", sim["reply_comment"])
        self.assertIn("199k", sim["private_message"])

        # Webhook verification
        resp = chatbot_router.verify_facebook_webhook(
            hub_mode="subscribe",
            hub_verify_token=chatbot_router.FB_WEBHOOK_VERIFY_TOKEN,
            hub_challenge="12345",
        )
        self.assertEqual(resp.body.decode(), "12345")

        # Process real comment event with mocked Graph API calls + deduplication check
        with patch("app.routers.chatbot.SessionLocal", return_value=SessionLocal()), \
             patch("app.facebook_service.reply_to_comment", return_value="rep_1") as mock_rep, \
             patch("app.facebook_service.send_private_reply", return_value="pm_1") as mock_pm:
            chatbot_router.process_comment_event(
                fb_page_id="pg_bot_1",
                fb_post_id="pg_bot_1_999",
                fb_comment_id="cmt_unique_1",
                commenter_id="cust_1",
                commenter_name="Lan",
                comment_text="cho xin giá ạ",
            )
            self.assertEqual(mock_rep.call_count, 1)
            self.assertEqual(mock_pm.call_count, 1)

        with patch("app.routers.chatbot.SessionLocal", return_value=SessionLocal()), \
             patch("app.facebook_service.reply_to_comment") as mock_rep2, \
             patch("app.facebook_service.send_private_reply") as mock_pm2:
            chatbot_router.process_comment_event(
                fb_page_id="pg_bot_1",
                fb_post_id="pg_bot_1_999",
                fb_comment_id="cmt_unique_1",
                commenter_id="cust_1",
                commenter_name="Lan",
                comment_text="cho xin giá ạ",
            )
            mock_rep2.assert_not_called()
            mock_pm2.assert_not_called()

        logs = chatbot_router.list_logs(limit=20, db=self.db, current_user=user)
        self.assertGreaterEqual(len(logs), 2)

    def test_messenger_dm_reply_with_quick_replies_and_echo_skip(self):
        user, _ = self._create_user_and_token("messenger@example.com")
        page = self._seed_page(user, "pg_mes_1", "Mes Shop")

        chatbot_router.create_rule(
            payload=schemas.AutoReplyRuleCreate(
                name="Chào khách Messenger",
                social_account_id=page.id,
                trigger_source="messenger",
                keywords="xin chào, tư vấn",
                private_message="Chào bạn, shop có thể giúp gì cho bạn ạ?",
                quick_replies="Xem bảng giá, Đặt hàng ngay, Địa chỉ shop",
            ),
            db=self.db,
            current_user=user,
        )

        # Simulate Messenger DM
        sim = chatbot_router.simulate_comment(
            payload=schemas.ChatbotSimulateRequest(
                comment_text="xin chào shop",
                source="messenger",
                social_account_id=page.id,
                save_log=False,
            ),
            db=self.db,
            current_user=user,
        )
        self.assertTrue(sim["matched"])
        self.assertEqual(sim["quick_replies"], ["Xem bảng giá", "Đặt hàng ngay", "Địa chỉ shop"])

        # Real Messenger webhook event processing
        with patch("app.routers.chatbot.SessionLocal", return_value=SessionLocal()), \
             patch("app.facebook_service.send_messenger_message", return_value="mid_reply_1") as mock_send:
            chatbot_router.process_messenger_event(
                fb_page_id="pg_mes_1",
                sender_psid="psid_user_1",
                message_id="mid_in_1",
                message_text="xin chào shop",
            )
            mock_send.assert_called_once()
            _, kwargs = mock_send.call_args
            self.assertEqual(kwargs["quick_replies"], ["Xem bảng giá", "Đặt hàng ngay", "Địa chỉ shop"])

    def test_chatbot_ai_settings_encryption_and_test_endpoint(self):
        user, _ = self._create_user_and_token("aiuser@example.com")

        saved = chatbot_router.update_ai_settings(
            payload=schemas.ChatbotAISettingsUpdate(
                is_enabled=True,
                provider="gemini",
                model="gemini-2.5-flash",
                api_key="AIzaSyTestKey12345678",
                system_prompt="Shop ban ao thun freeship.",
                reply_mode="fallback",
                default_quick_replies="Xem gia, Dat hang",
            ),
            db=self.db,
            current_user=user,
        )
        self.assertTrue(saved.is_enabled)
        self.assertTrue(saved.has_api_key)
        self.assertEqual(saved.api_key_masked, "AIza...5678")

        with patch(
            "app.ai_service.generate_chatbot_reply",
            return_value={"reply": "Chào bạn, áo thun đang freeship ạ!", "quick_replies": ["Xem gia", "Dat hang"]},
        ):
            res = chatbot_router.test_ai_reply(
                payload=schemas.ChatbotAITestRequest(message="Co freeship khong?", source="messenger"),
                db=self.db,
                current_user=user,
            )
        self.assertTrue(res["ok"])
        self.assertIn("freeship", res["reply"])

    def test_multi_ai_profiles_crud_and_priority_fallback(self):
        user, _ = self._create_user_and_token("multiai@example.com")
        chatbot_router.update_ai_settings(
            payload=schemas.ChatbotAISettingsUpdate(
                is_enabled=True,
                provider="gemini",
                model="gemini-2.5-flash",
                reply_mode="fallback",
            ),
            db=self.db,
            current_user=user,
        )

        p1 = chatbot_router.create_ai_profile(
            payload=schemas.ChatbotAIProfileCreate(
                name="Gemini chính",
                provider="gemini",
                model="gemini-2.5-flash",
                api_key="AIzaFirstKey1111",
                priority=1,
            ),
            db=self.db,
            current_user=user,
        )
        p2 = chatbot_router.create_ai_profile(
            payload=schemas.ChatbotAIProfileCreate(
                name="Groq dự phòng",
                provider="groq",
                api_base_url="https://api.groq.com/openai/v1",
                model="llama-3.3-70b-versatile",
                api_key="gsk_SecondKey2222",
                priority=2,
            ),
            db=self.db,
            current_user=user,
        )
        self.assertEqual(p1.api_key_masked, "AIza...1111")
        self.assertEqual(p2.api_key_masked, "gsk_...2222")

        listed = chatbot_router.list_ai_profiles(db=self.db, current_user=user)
        self.assertEqual([p.name for p in listed], ["Gemini chính", "Groq dự phòng"])

        # Simulate p1 failing with quota error -> must automatically fall back to p2
        called = []

        def fake_gen(provider, **kwargs):
            called.append(provider)
            if provider == "gemini":
                from app.ai_service import AIServiceError
                raise AIServiceError("Quota exceeded")
            return {"reply": "Trả lời từ Groq dự phòng!", "quick_replies": ["Xem giá"]}

        with patch("app.ai_service.generate_chatbot_reply", side_effect=fake_gen):
            res = chatbot_router.test_ai_reply(
                payload=schemas.ChatbotAITestRequest(message="Hi", source="messenger"),
                db=self.db,
                current_user=user,
            )
        self.assertEqual(called, ["gemini", "groq"])
        self.assertEqual(res["profile_name"], "Groq dự phòng")
        self.assertEqual(res["provider"], "groq")


if __name__ == "__main__":
    unittest.main()
