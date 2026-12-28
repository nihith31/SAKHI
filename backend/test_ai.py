"""Tests for the Gemini migration: chat fallback, embeddings, voice, config. No network needed."""
import math
import os
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import httpx
from fastapi.testclient import TestClient

from app.main import app
from app.services.auth import get_current_user
from app.services import ai_client
from app.services.ai_client import AIService, BUSY_MESSAGE
from app.services.embeddings import EmbeddingService, EmbeddingError
from app.config import Settings, settings
from app.routers import audio


def completion(text):
    c = MagicMock()
    c.choices = [MagicMock()]
    c.choices[0].message.content = text
    return c


class TestChatFallback(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.svc = AIService()
        self._key = settings.NVIDIA_API_KEY
        settings.NVIDIA_API_KEY = "test-key"  # make the fallback available

    def tearDown(self):
        settings.NVIDIA_API_KEY = self._key

    async def test_uses_primary_when_it_works(self):
        self.svc.client.chat.completions.create = AsyncMock(return_value=completion("hello from gemini"))
        self.svc.fallback_client.chat.completions.create = AsyncMock()
        self.assertEqual(await self.svc.chat([{"role": "user", "content": "hi"}]), "hello from gemini")
        self.svc.fallback_client.chat.completions.create.assert_not_called()

    async def test_falls_back_when_primary_is_rate_limited(self):
        self.svc.client.chat.completions.create = AsyncMock(side_effect=RuntimeError("429 RESOURCE_EXHAUSTED"))
        self.svc.fallback_client.chat.completions.create = AsyncMock(return_value=completion("from fallback"))
        out = await self.svc.chat([{"role": "user", "content": "hi"}], model="gemini-3.5-flash-lite")
        self.assertEqual(out, "from fallback")
        used = self.svc.fallback_client.chat.completions.create.call_args.kwargs["model"]
        self.assertEqual(used, settings.FALLBACK_MODEL)  # not the Gemini model name

    async def test_friendly_message_when_everything_fails_and_no_leak(self):
        self.svc.client.chat.completions.create = AsyncMock(side_effect=RuntimeError("secret-model-xyz key invalid"))
        self.svc.fallback_client.chat.completions.create = AsyncMock(side_effect=RuntimeError("also broken"))
        out = await self.svc.chat([{"role": "user", "content": "hi"}])
        self.assertEqual(out, BUSY_MESSAGE)
        self.assertNotIn("secret-model-xyz", out)

    async def test_no_fallback_without_nvidia_key(self):
        settings.NVIDIA_API_KEY = ""
        self.svc.client.chat.completions.create = AsyncMock(side_effect=RuntimeError("down"))
        self.svc.fallback_client.chat.completions.create = AsyncMock()
        self.assertEqual(await self.svc.chat([{"role": "user", "content": "hi"}]), BUSY_MESSAGE)
        self.svc.fallback_client.chat.completions.create.assert_not_called()

    async def test_system_prompt_is_sent_first(self):
        create = AsyncMock(return_value=completion("ok"))
        self.svc.client.chat.completions.create = create
        await self.svc.chat([{"role": "user", "content": "hi"}], system_prompt="be kind")
        msgs = create.call_args.kwargs["messages"]
        self.assertEqual(msgs[0], {"role": "system", "content": "be kind"})


class TestEmbeddings(unittest.TestCase):
    def setUp(self):
        self._key = settings.GEMINI_API_KEY
        settings.GEMINI_API_KEY = "test-key"
        self.svc = EmbeddingService()

    def tearDown(self):
        settings.GEMINI_API_KEY = self._key

    def _fake_http(self, responses):
        http = MagicMock()
        http.post.side_effect = responses
        self.svc._client = http
        return http

    @staticmethod
    def _resp(status, values=None):
        r = MagicMock()
        r.status_code = status
        r.json.return_value = {"embedding": {"values": values}}
        if status >= 400:
            r.raise_for_status.side_effect = httpx.HTTPStatusError("err", request=MagicMock(), response=r)
        return r

    def test_vector_is_normalised_and_right_size(self):
        raw = [3.0, 4.0] + [0.0] * (settings.EMBEDDING_DIMS - 2)
        self._fake_http([self._resp(200, raw)])
        vec = self.svc.embed_query("hello")
        self.assertEqual(len(vec), settings.EMBEDDING_DIMS)
        self.assertAlmostEqual(math.sqrt(sum(v * v for v in vec)), 1.0, places=6)

    def test_query_and_document_use_different_task_types(self):
        raw = [1.0] * settings.EMBEDDING_DIMS
        http = self._fake_http([self._resp(200, raw), self._resp(200, raw)])
        self.svc.embed_query("q")
        self.svc.embed_document("d")
        tasks = [c.kwargs["json"]["taskType"] for c in http.post.call_args_list]
        self.assertEqual(tasks, ["RETRIEVAL_QUERY", "RETRIEVAL_DOCUMENT"])

    def test_wrong_dimension_is_rejected(self):
        self._fake_http([self._resp(200, [1.0, 2.0])])
        with self.assertRaises(EmbeddingError):
            self.svc.embed_query("x")

    def test_retries_on_429_then_succeeds(self):
        raw = [1.0] * settings.EMBEDDING_DIMS
        http = self._fake_http([self._resp(429), self._resp(200, raw)])
        with patch("app.services.embeddings.time.sleep"):
            self.assertEqual(len(self.svc.embed_query("x")), settings.EMBEDDING_DIMS)
        self.assertEqual(http.post.call_count, 2)

    def test_gives_up_after_repeated_failures(self):
        self._fake_http([self._resp(503)] * 4)
        with patch("app.services.embeddings.time.sleep"):
            with self.assertRaises(EmbeddingError):
                self.svc.embed_query("x")

    def test_client_error_is_not_retried(self):
        http = self._fake_http([self._resp(400)])
        with self.assertRaises(EmbeddingError):
            self.svc.embed_query("x")
        self.assertEqual(http.post.call_count, 1)


class MockUser:
    id = "user-A"


class TestVoice(unittest.TestCase):
    def setUp(self):
        self._saved = app.dependency_overrides.get(get_current_user)
        app.dependency_overrides[get_current_user] = lambda: MockUser()
        self._key = settings.GEMINI_API_KEY
        settings.GEMINI_API_KEY = "test-key"
        self.client = TestClient(app)
        self.files = {"file": ("rec.m4a", b"fake-audio", "audio/m4a")}

    def tearDown(self):
        settings.GEMINI_API_KEY = self._key
        if self._saved is None:
            app.dependency_overrides.pop(get_current_user, None)
        else:
            app.dependency_overrides[get_current_user] = self._saved

    @patch("app.routers.audio.convert_to_wav_bytes", return_value=b"wav")
    @patch("app.routers.audio._transcribe_with_gemini", return_value="నాకు అలసటగా ఉంది")
    def test_returns_transcription(self, _t, _c):
        r = self.client.post("/api/audio/transcribe?language=te-IN", files=self.files)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["transcription"], "నాకు అలసటగా ఉంది")
        _t.assert_called_once_with(b"wav", "te-IN")

    @patch("app.routers.audio.convert_to_wav_bytes", return_value=b"wav")
    @patch("app.routers.audio._transcribe_with_gemini", return_value="")
    def test_empty_transcript_gives_friendly_error(self, _t, _c):
        r = self.client.post("/api/audio/transcribe", files=self.files)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["transcription"], "")
        self.assertIn("error", r.json())

    @patch("app.routers.audio.convert_to_wav_bytes", return_value=b"wav")
    def test_rate_limit_maps_to_429_without_leaking(self, _c):
        resp = MagicMock(status_code=429)
        err = httpx.HTTPStatusError("429 secret detail", request=MagicMock(), response=resp)
        with patch("app.routers.audio._transcribe_with_gemini", side_effect=err):
            r = self.client.post("/api/audio/transcribe", files=self.files)
        self.assertEqual(r.status_code, 429)
        self.assertNotIn("secret", r.text)

    @patch("app.routers.audio.convert_to_wav_bytes", return_value=b"wav")
    def test_provider_outage_maps_to_503(self, _c):
        with patch("app.routers.audio._transcribe_with_gemini", side_effect=httpx.ConnectError("boom")):
            r = self.client.post("/api/audio/transcribe", files=self.files)
        self.assertEqual(r.status_code, 503)

    def test_unconfigured_server_gives_503(self):
        settings.GEMINI_API_KEY = ""
        r = self.client.post("/api/audio/transcribe", files=self.files)
        self.assertEqual(r.status_code, 503)

    def test_request_payload_shape(self):
        resp = MagicMock()
        resp.json.return_value = {"candidates": [{"content": {"parts": [{"text": " hola "}]}}]}
        with patch("app.routers.audio.httpx.post", return_value=resp) as post:
            out = audio._transcribe_with_gemini(b"\x00\x01", "hi-IN")
        self.assertEqual(out, "hola")
        body = post.call_args.kwargs["json"]["contents"][0]["parts"]
        self.assertIn("Hindi", body[0]["text"])
        self.assertEqual(body[1]["inline_data"]["mime_type"], "audio/wav")
        self.assertIn(settings.STT_MODEL, post.call_args.args[0])
        self.assertEqual(post.call_args.kwargs["headers"]["x-goog-api-key"], "test-key")


class TestConfig(unittest.TestCase):
    def test_unknown_env_file_keys_do_not_crash_startup(self):
        # Regression: adding GEMINI_API_KEY to .env used to raise "Extra inputs are not permitted".
        with tempfile.NamedTemporaryFile("w", suffix=".env", delete=False) as f:
            f.write("SOME_RETIRED_SETTING=1\nNVIDIA_MODEL_CHAT=meta/llama-3.1-8b-instruct\nGEMINI_API_KEY=abc\n")
            path = f.name
        try:
            s = Settings(_env_file=path)
            self.assertEqual(s.GEMINI_API_KEY, "abc")
        finally:
            os.unlink(path)

    def test_defaults_point_at_live_models(self):
        self.assertNotIn("llama-3.1", settings.CHAT_MODEL)
        self.assertEqual(settings.EMBEDDING_DIMS, 768)


if __name__ == "__main__":
    unittest.main()
