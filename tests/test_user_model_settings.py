# -*- coding: utf-8 -*-
"""Tests for per-user model settings, LLM runtime scoping and analysis quota."""

import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

try:  # Keep the module importable when optional LLM deps are missing.
    import litellm  # noqa: F401
except ModuleNotFoundError:
    sys.modules["litellm"] = MagicMock()

from cryptography.fernet import Fernet

from api.v1.endpoints import user_settings as user_settings_endpoint
from src.agent import llm_runtime
from src.agent.llm_adapter import LLMToolAdapter
from src.config import Config
from src.security import secrets_store
from src.services import user_analysis_guard, user_service
from src.storage import DatabaseManager


def _request_for(user):
    """Build a minimal Request double understood by api.deps.require_actor."""
    return SimpleNamespace(
        state=SimpleNamespace(user=user),
        headers={},
        cookies={},
        client=SimpleNamespace(host="127.0.0.1"),
        url=SimpleNamespace(scheme="http"),
    )


class UserModelSettingsTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.temp_dir.name)
        self._old_database_path = os.environ.get("DATABASE_PATH")
        self._old_secret_key = os.environ.get("APP_SECRET_KEY")
        os.environ["DATABASE_PATH"] = str(self.data_dir / "test.db")
        os.environ["APP_SECRET_KEY"] = Fernet.generate_key().decode("ascii")
        secrets_store.reset_secret_key_cache()
        Config.reset_instance()
        DatabaseManager.reset_instance()
        user_service.reset_bootstrap_state()
        user_service.create_initial_admin(password="adminpass123")
        self.user = user_service.create_user("alice", "alicepass123")

    def tearDown(self) -> None:
        DatabaseManager.reset_instance()
        Config.reset_instance()
        secrets_store.reset_secret_key_cache()
        if self._old_database_path is None:
            os.environ.pop("DATABASE_PATH", None)
        else:
            os.environ["DATABASE_PATH"] = self._old_database_path
        if self._old_secret_key is None:
            os.environ.pop("APP_SECRET_KEY", None)
        else:
            os.environ["APP_SECRET_KEY"] = self._old_secret_key
        self.temp_dir.cleanup()

    def test_save_settings_returns_mask_only(self) -> None:
        settings = user_service.update_model_settings(
            self.user["id"],
            provider="deepseek",
            model="deepseek-chat",
            api_base="https://api.deepseek.com",
            api_key="sk-test-abcdef123456",
        )
        self.assertTrue(settings["configured"])
        self.assertEqual(settings["provider"], "deepseek")
        self.assertEqual(settings["apiKeyMasked"], "******3456")
        self.assertNotIn("abcdef", str(settings))

        stored = user_service.get_model_settings_secret(self.user["id"])
        self.assertEqual(stored["api_key"], "sk-test-abcdef123456")
        self.assertEqual(stored["model"], "deepseek-chat")

    def test_update_without_key_keeps_existing_secret(self) -> None:
        user_service.update_model_settings(
            self.user["id"], provider="deepseek", model="deepseek-chat", api_key="sk-test-abcdef123456"
        )
        settings = user_service.update_model_settings(
            self.user["id"], provider="deepseek", model="deepseek-reasoner"
        )
        self.assertEqual(settings["model"], "deepseek-reasoner")
        self.assertTrue(settings["configured"])
        self.assertEqual(
            user_service.get_model_settings_secret(self.user["id"])["api_key"],
            "sk-test-abcdef123456",
        )

    def test_invalid_provider_rejected(self) -> None:
        with self.assertRaises(user_service.UserServiceError) as ctx:
            user_service.update_model_settings(
                self.user["id"], provider="unknown-provider", model="m", api_key="sk-test-abcdef123456"
            )
        self.assertEqual(ctx.exception.code, "invalid_model")

    def test_clear_settings(self) -> None:
        user_service.update_model_settings(
            self.user["id"], provider="deepseek", model="deepseek-chat", api_key="sk-test-abcdef123456"
        )
        self.assertTrue(user_service.clear_model_settings(self.user["id"]))
        self.assertFalse(user_service.get_model_settings(self.user["id"])["configured"])


class LLMRuntimeResolutionTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        os.environ["DATABASE_PATH"] = str(self.temp_dir.name + "/test.db")
        os.environ["APP_SECRET_KEY"] = Fernet.generate_key().decode("ascii")
        secrets_store.reset_secret_key_cache()
        Config.reset_instance()
        DatabaseManager.reset_instance()
        user_service.reset_bootstrap_state()
        user_service.create_initial_admin(password="adminpass123")
        self.user = user_service.create_user("alice", "alicepass123")

    def tearDown(self) -> None:
        DatabaseManager.reset_instance()
        Config.reset_instance()
        secrets_store.reset_secret_key_cache()
        os.environ.pop("DATABASE_PATH", None)
        os.environ.pop("APP_SECRET_KEY", None)
        self.temp_dir.cleanup()

    def _actor(self, role="user"):
        return {"id": self.user["id"], "username": "alice", "role": role}

    def test_user_key_wins(self) -> None:
        user_service.update_model_settings(
            self.user["id"], provider="deepseek", model="deepseek-chat", api_key="sk-test-abcdef123456"
        )
        runtime = llm_runtime.resolve_user_llm_runtime(
            self._actor(), SimpleNamespace(admin_allow_global_key_fallback=True)
        )
        self.assertIsNotNone(runtime)
        self.assertTrue(runtime.uses_user_key)
        self.assertEqual(runtime.model, "deepseek/deepseek-chat")

    def test_non_admin_without_key_is_rejected(self) -> None:
        with self.assertRaises(llm_runtime.UserLLMKeyRequired):
            llm_runtime.resolve_user_llm_runtime(
                self._actor("user"), SimpleNamespace(admin_allow_global_key_fallback=True)
            )

    def test_admin_falls_back_to_global_key(self) -> None:
        runtime = llm_runtime.resolve_user_llm_runtime(
            self._actor("admin"), SimpleNamespace(admin_allow_global_key_fallback=True)
        )
        self.assertIsNone(runtime)

    def test_admin_strict_mode_requires_own_key(self) -> None:
        with self.assertRaises(llm_runtime.UserLLMKeyRequired):
            llm_runtime.resolve_user_llm_runtime(
                self._actor("admin"), SimpleNamespace(admin_allow_global_key_fallback=False)
            )


class LLMAdapterUserKeyTestCase(unittest.TestCase):
    def test_user_runtime_bypasses_global_router(self) -> None:
        runtime = llm_runtime.UserLLMRuntime(
            user_id=7,
            username="alice",
            provider="deepseek",
            model="deepseek/deepseek-chat",
            api_key="sk-user-key-123456",
            api_base="https://api.deepseek.com",
        )
        fake_config = SimpleNamespace(llm_temperature=0.3, llm_model_list=[])
        response = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="ok", tool_calls=None), finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=1, completion_tokens=2, total_tokens=3),
        )
        with patch("src.agent.llm_adapter.litellm.completion", return_value=response) as completion, patch(
            "src.agent.llm_adapter.get_effective_agent_models_to_try",
            side_effect=AssertionError("global models must not be resolved"),
        ), patch("src.agent.llm_adapter.get_api_keys_for_model", side_effect=AssertionError("global keys must not be used")):
            adapter = LLMToolAdapter(fake_config, runtime=runtime)
            result = adapter.call_text([{"role": "user", "content": "hi"}])

        self.assertEqual(result.content, "ok")
        kwargs = completion.call_args.kwargs
        self.assertEqual(kwargs["model"], "deepseek/deepseek-chat")
        self.assertEqual(kwargs["api_key"], "sk-user-key-123456")
        self.assertEqual(kwargs["api_base"], "https://api.deepseek.com")
        self.assertEqual(kwargs["num_retries"], 0)

    def test_runtime_scope_exposes_runtime(self) -> None:
        runtime = llm_runtime.UserLLMRuntime(
            user_id=7, username="alice", provider="deepseek", model="deepseek/deepseek-chat", api_key="sk-x"
        )
        self.assertIsNone(llm_runtime.get_llm_runtime())
        with llm_runtime.llm_runtime_scope(runtime):
            self.assertIs(llm_runtime.get_llm_runtime(), runtime)
        self.assertIsNone(llm_runtime.get_llm_runtime())


class AnalysisGuardTestCase(unittest.TestCase):
    def setUp(self) -> None:
        user_analysis_guard.reset_state()

    def tearDown(self) -> None:
        user_analysis_guard.reset_state()

    def test_concurrency_limit(self) -> None:
        config = SimpleNamespace(user_analysis_concurrency=1, user_daily_analysis_limit=10)
        actor = {"id": 5, "username": "alice", "role": "user"}
        with patch.object(user_analysis_guard, "is_auth_enabled", return_value=True), patch.object(
            user_service, "count_audit_actions_today", return_value=0
        ):
            slot = user_analysis_guard.acquire(actor, config)
            self.assertEqual(slot, 5)
            with self.assertRaises(user_analysis_guard.AnalysisQuotaExceeded) as ctx:
                user_analysis_guard.acquire(actor, config)
            self.assertEqual(ctx.exception.code, "analysis_concurrency_limited")
            user_analysis_guard.release(slot)
            self.assertEqual(user_analysis_guard.acquire(actor, config), 5)
            user_analysis_guard.release(5)

    def test_daily_limit(self) -> None:
        config = SimpleNamespace(user_analysis_concurrency=3, user_daily_analysis_limit=2)
        actor = {"id": 6, "username": "bob", "role": "user"}
        with patch.object(user_analysis_guard, "is_auth_enabled", return_value=True), patch.object(
            user_service, "count_audit_actions_today", return_value=2
        ):
            with self.assertRaises(user_analysis_guard.AnalysisQuotaExceeded) as ctx:
                user_analysis_guard.acquire(actor, config)
            self.assertEqual(ctx.exception.code, "analysis_quota_exceeded")

    def test_local_mode_is_unlimited(self) -> None:
        config = SimpleNamespace(user_analysis_concurrency=1, user_daily_analysis_limit=1)
        with patch.object(user_analysis_guard, "is_auth_enabled", return_value=False):
            self.assertIsNone(user_analysis_guard.acquire({"id": 1, "role": "user"}, config))


class UserModelSettingsApiTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.temp_dir.name)
        self._old_database_path = os.environ.get("DATABASE_PATH")
        self._old_secret_key = os.environ.get("APP_SECRET_KEY")
        os.environ["DATABASE_PATH"] = str(self.data_dir / "test.db")
        os.environ["APP_SECRET_KEY"] = Fernet.generate_key().decode("ascii")
        secrets_store.reset_secret_key_cache()
        Config.reset_instance()
        DatabaseManager.reset_instance()
        user_service.reset_bootstrap_state()
        user_service.create_initial_admin(password="adminpass123")
        self.user = user_service.create_user("alice", "alicepass123")

    def tearDown(self) -> None:
        DatabaseManager.reset_instance()
        Config.reset_instance()
        secrets_store.reset_secret_key_cache()
        if self._old_database_path is None:
            os.environ.pop("DATABASE_PATH", None)
        else:
            os.environ["DATABASE_PATH"] = self._old_database_path
        if self._old_secret_key is None:
            os.environ.pop("APP_SECRET_KEY", None)
        else:
            os.environ["APP_SECRET_KEY"] = self._old_secret_key
        self.temp_dir.cleanup()

    def test_put_get_delete_roundtrip(self) -> None:
        req = _request_for({**self.user, "role": "user", "is_active": True})
        body = user_settings_endpoint.ModelSettingsUpdateRequest(
            provider="deepseek", model="deepseek-chat", apiKey="sk-test-abcdef123456"
        )
        put_resp = asyncio.run(user_settings_endpoint.update_my_model_settings(req, body))
        self.assertTrue(put_resp["settings"]["configured"])
        self.assertNotIn("abcdef", str(put_resp))

        get_resp = asyncio.run(user_settings_endpoint.get_my_model_settings(req))
        self.assertEqual(get_resp["settings"]["apiKeyMasked"], "******3456")

        del_resp = asyncio.run(user_settings_endpoint.delete_my_model_settings(req))
        self.assertTrue(del_resp["ok"])
        self.assertFalse(del_resp["settings"]["configured"])

    def test_local_mode_rejects_model_settings(self) -> None:
        req = _request_for({"id": 0, "username": "local", "role": "admin", "is_active": True})
        resp = asyncio.run(user_settings_endpoint.get_my_model_settings(req))
        self.assertEqual(resp.status_code, 400)


class TraceOwnerVisibilityTestCase(unittest.TestCase):
    def test_owner_scoping(self) -> None:
        from api.v1.endpoints import agent

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            own = root / "20261212-100000-trace-own"
            own.mkdir()
            (own / "owner.json").write_text('{"user_id": 2, "username": "alice"}', encoding="utf-8")
            (own / "summary.json").write_text("{}", encoding="utf-8")
            other = root / "20261212-100000-trace-other"
            other.mkdir()
            (other / "owner.json").write_text('{"user_id": 3, "username": "bob"}', encoding="utf-8")
            (other / "summary.json").write_text("{}", encoding="utf-8")
            legacy = root / "20261212-100000-trace-legacy"
            legacy.mkdir()
            (legacy / "summary.json").write_text("{}", encoding="utf-8")

            alice = {"id": 2, "username": "alice", "role": "user"}
            admin = {"id": 9, "username": "root", "role": "admin"}

            self.assertTrue(agent._trace_visible_to(own, alice))
            self.assertFalse(agent._trace_visible_to(other, alice))
            self.assertFalse(agent._trace_visible_to(legacy, alice))
            self.assertTrue(agent._trace_visible_to(legacy, admin))

            with patch("api.v1.endpoints.agent._trace_artifact_root", return_value=root):
                payload = asyncio.run(
                    agent.list_agent_trace_sessions(limit=10, http_request=_request_for(alice))
                )
            session_ids = [item["id"] for item in payload["sessions"]]
            self.assertEqual(session_ids, ["trace-own"])


class TraceRunDeleteTestCase(unittest.TestCase):
    def _make_run(self, root: Path, run_id: str, owner=None) -> Path:
        path = root / run_id
        path.mkdir()
        (path / "summary.json").write_text('{"session_id": "trace-own"}', encoding="utf-8")
        if owner is not None:
            (path / "owner.json").write_text(
                '{"user_id": %d, "username": "%s"}' % (owner["user_id"], owner["username"]),
                encoding="utf-8",
            )
        return path

    def test_owner_can_delete_own_run(self) -> None:
        from api.v1.endpoints import agent

        alice = {"id": 2, "username": "alice", "role": "user"}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            own = self._make_run(root, "20261212-100000-trace-own", {"user_id": 2, "username": "alice"})
            with patch("api.v1.endpoints.agent._trace_artifact_root", return_value=root), \
                    patch.object(user_service, "record_audit") as audit:
                payload = asyncio.run(
                    agent.delete_agent_trace_run("20261212-100000-trace-own", http_request=_request_for(alice))
                )
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["session_id"], "trace-own")
            self.assertFalse(own.exists())
            audit.assert_called_once()
            self.assertEqual(audit.call_args.args[0], "trace.run.delete")

    def test_other_user_cannot_delete(self) -> None:
        from fastapi import HTTPException

        from api.v1.endpoints import agent

        alice = {"id": 2, "username": "alice", "role": "user"}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            other = self._make_run(root, "20261212-100000-trace-other", {"user_id": 3, "username": "bob"})
            with patch("api.v1.endpoints.agent._trace_artifact_root", return_value=root):
                with self.assertRaises(HTTPException) as ctx:
                    asyncio.run(
                        agent.delete_agent_trace_run("20261212-100000-trace-other", http_request=_request_for(alice))
                    )
            self.assertEqual(ctx.exception.status_code, 404)
            self.assertTrue(other.exists())

    def test_admin_can_delete_other_user_run(self) -> None:
        from api.v1.endpoints import agent

        admin = {"id": 9, "username": "root", "role": "admin"}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            other = self._make_run(root, "20261212-100000-trace-other", {"user_id": 3, "username": "bob"})
            with patch("api.v1.endpoints.agent._trace_artifact_root", return_value=root), \
                    patch.object(user_service, "record_audit"):
                payload = asyncio.run(
                    agent.delete_agent_trace_run("20261212-100000-trace-other", http_request=_request_for(admin))
                )
            self.assertTrue(payload["ok"])
            self.assertFalse(other.exists())

    def test_invalid_run_id_rejected(self) -> None:
        from fastapi import HTTPException

        from api.v1.endpoints import agent

        alice = {"id": 2, "username": "alice", "role": "user"}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch("api.v1.endpoints.agent._trace_artifact_root", return_value=root):
                for bad in ("../escape", "trace-own", "20261212-100000-trace-"):
                    with self.assertRaises(HTTPException) as ctx:
                        asyncio.run(agent.delete_agent_trace_run(bad, http_request=_request_for(alice)))
                    self.assertEqual(ctx.exception.status_code, 400)

    def test_missing_run_returns_404(self) -> None:
        from fastapi import HTTPException

        from api.v1.endpoints import agent

        alice = {"id": 2, "username": "alice", "role": "user"}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch("api.v1.endpoints.agent._trace_artifact_root", return_value=root):
                with self.assertRaises(HTTPException) as ctx:
                    asyncio.run(
                        agent.delete_agent_trace_run("20261212-100000-trace-missing", http_request=_request_for(alice))
                    )
            self.assertEqual(ctx.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
