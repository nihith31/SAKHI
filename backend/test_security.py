"""Regression tests for the P0 security fixes. No network or real Supabase needed."""
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fastapi.testclient import TestClient
from app.main import app
from app.services.auth import get_current_user
from app.routers import lab_reports


class MockUser:
    id = "user-A"


class TestAuthRequired(unittest.TestCase):
    """P0-1: endpoints must reject requests with no token."""

    def setUp(self):
        # Other test modules share `app` and install an auth override; remove
        # it for these tests and put it back afterwards.
        self._saved = app.dependency_overrides.pop(get_current_user, None)
        self.client = TestClient(app)

    def tearDown(self):
        if self._saved is not None:
            app.dependency_overrides[get_current_user] = self._saved

    def test_chat_requires_login(self):
        r = self.client.post("/api/chat", json={"message": "hello"})
        self.assertEqual(r.status_code, 401)

    def test_transcribe_requires_login(self):
        r = self.client.post(
            "/api/audio/transcribe",
            files={"file": ("rec.m4a", b"fake-audio", "audio/m4a")},
        )
        self.assertEqual(r.status_code, 401)

    def test_chat_rejects_malformed_header(self):
        r = self.client.post(
            "/api/chat", json={"message": "hello"}, headers={"Authorization": "nope"}
        )
        self.assertEqual(r.status_code, 401)


class TestNotificationsOnlyToSelf(unittest.TestCase):
    """P0-2: a caller cannot pick another user as the target."""

    def setUp(self):
        self._saved = app.dependency_overrides.get(get_current_user)
        app.dependency_overrides[get_current_user] = lambda: MockUser()
        self.client = TestClient(app)

    def tearDown(self):
        if self._saved is None:
            app.dependency_overrides.pop(get_current_user, None)
        else:
            app.dependency_overrides[get_current_user] = self._saved

    @patch("app.routers.notifications.send_expo_push")
    @patch("app.routers.notifications.supabase_admin")
    def test_user_id_in_body_is_ignored(self, mock_db, mock_push):
        eq = mock_db.table.return_value.select.return_value.eq
        eq.return_value.single.return_value.execute.return_value = MagicMock(
            data={"expo_push_token": "ExponentPushToken[A]"}
        )
        mock_push.return_value = {"status": "ok"}

        r = self.client.post(
            "/api/notifications/send",
            json={"title": "t", "body": "b", "user_id": "victim-B"},
        )

        self.assertEqual(r.status_code, 200)
        eq.assert_called_with("id", "user-A")  # looked up the caller, not victim-B


class TestHealthIsCheap(unittest.TestCase):
    """P0-7: the public /health endpoint must never call the AI provider."""

    def test_health_makes_no_ai_call(self):
        from app.services import ai_client
        from app.services.embeddings import embedding_service

        client = TestClient(app)
        svc = ai_client.ai_service
        with patch.object(svc.client.chat.completions, "create") as primary, \
             patch.object(svc.fallback_client.chat.completions, "create") as fallback, \
             patch.object(embedding_service, "_http") as http:
            r = client.get("/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "healthy")
        self.assertIn("ai_configured", r.json())
        primary.assert_not_called()
        fallback.assert_not_called()
        http.assert_not_called()


class TestCors(unittest.TestCase):
    """P0-4: only listed origins get CORS headers."""

    def setUp(self):
        self.client = TestClient(app)

    def _preflight(self, origin):
        return self.client.options(
            "/api/chat",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "authorization,content-type",
            },
        )

    def test_unknown_origin_not_allowed(self):
        r = self._preflight("https://evil.example")
        self.assertNotIn("access-control-allow-origin", r.headers)

    def test_website_origin_allowed(self):
        r = self._preflight("https://trysakhiai.vercel.app")
        self.assertEqual(
            r.headers.get("access-control-allow-origin"), "https://trysakhiai.vercel.app"
        )
        self.assertNotIn("access-control-allow-credentials", r.headers)


class TestStoragePath(unittest.TestCase):
    """P0-3: the file_url column may hold a bare path or an old public URL."""

    def test_bare_path(self):
        self.assertEqual(lab_reports._storage_path("u1/abc_report.pdf"), "u1/abc_report.pdf")

    def test_legacy_public_url(self):
        url = "https://x.supabase.co/storage/v1/object/public/lab-reports/u1/abc_report.pdf"
        self.assertEqual(lab_reports._storage_path(url), "u1/abc_report.pdf")

    def test_legacy_url_with_query_and_encoding(self):
        url = "https://x.supabase.co/storage/v1/object/public/lab-reports/u1/abc_my%20report.pdf?t=1"
        self.assertEqual(lab_reports._storage_path(url), "u1/abc_my report.pdf")

    @patch("app.routers.lab_reports.supabase_admin")
    def test_signed_url_returned(self, mock_db):
        mock_db.storage.from_.return_value.create_signed_url.return_value = {"signedURL": "https://signed"}
        self.assertEqual(lab_reports._signed_url("u1/a.pdf"), "https://signed")
        mock_db.storage.from_.return_value.create_signed_url.assert_called_with("u1/a.pdf", 3600)

    @patch("app.routers.lab_reports.supabase_admin")
    def test_signed_url_failure_gives_none(self, mock_db):
        mock_db.storage.from_.return_value.create_signed_url.side_effect = RuntimeError("boom")
        self.assertIsNone(lab_reports._signed_url("u1/a.pdf"))

    def test_signed_url_empty(self):
        self.assertIsNone(lab_reports._signed_url(None))


if __name__ == "__main__":
    unittest.main()
