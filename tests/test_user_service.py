# -*- coding: utf-8 -*-
"""Unit tests for multi-user account, invite and audit services."""

import asyncio
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from fastapi import HTTPException

from api.v1.endpoints import admin as admin_endpoint
from src.config import Config
from src.services import user_service
from src.storage import AppInvite, DatabaseManager, SecurityAuditLog


class UserServiceTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.temp_dir.name)
        self._old_database_path = os.environ.get("DATABASE_PATH")
        os.environ["DATABASE_PATH"] = str(self.data_dir / "test.db")
        Config.reset_instance()
        DatabaseManager.reset_instance()
        user_service.reset_bootstrap_state()
        user_service.create_initial_admin(password="adminpass123")

    def tearDown(self) -> None:
        DatabaseManager.reset_instance()
        Config.reset_instance()
        if self._old_database_path is None:
            os.environ.pop("DATABASE_PATH", None)
        else:
            os.environ["DATABASE_PATH"] = self._old_database_path
        self.temp_dir.cleanup()

    def _db(self):
        return DatabaseManager.get_instance().session_scope()

    def test_initial_admin_is_created_once(self) -> None:
        self.assertTrue(user_service.admin_user_exists())
        self.assertEqual(
            user_service.create_initial_admin(password="anotheradmin1"),
            "已存在管理员账号",
        )

    def test_invite_registration_creates_normal_user(self) -> None:
        invite, code = user_service.create_invite(note="friend")
        self.assertTrue(invite["usable"])

        user = user_service.register_with_invite(
            username="Alice",
            password="alicepass123",
            invite_code=code.lower(),
        )
        self.assertEqual(user["username"], "alice")
        self.assertEqual(user["role"], "user")
        self.assertTrue(user_service.authenticate("alice", "alicepass123")["id"])

    def test_invite_code_is_single_use(self) -> None:
        _, code = user_service.create_invite()
        user_service.register_with_invite("bob", "bobpass12345", code)
        with self.assertRaises(user_service.UserServiceError) as ctx:
            user_service.register_with_invite("carol", "carolpass123", code)
        self.assertEqual(ctx.exception.code, "invalid_invite")

    def test_expired_invite_is_rejected(self) -> None:
        invite, code = user_service.create_invite(ttl_hours=1)
        with self._db() as db:
            row = db.query(AppInvite).filter(AppInvite.id == invite["id"]).first()
            row.expires_at = datetime.now() - timedelta(minutes=1)
        ok, reason = user_service.redeem_invite(code)
        self.assertFalse(ok)
        self.assertIn("过期", reason)

    def test_revoked_invite_is_rejected(self) -> None:
        invite, code = user_service.create_invite()
        self.assertTrue(user_service.revoke_invite(invite["id"]))
        ok, reason = user_service.redeem_invite(code)
        self.assertFalse(ok)
        self.assertIn("吊销", reason)

    def test_duplicate_username_rejected_case_insensitive(self) -> None:
        user_service.create_user("Dave", "davepass1234")
        with self.assertRaises(user_service.UserServiceError) as ctx:
            user_service.create_user("dave", "davepass5678")
        self.assertEqual(ctx.exception.code, "username_taken")

    def test_cannot_disable_last_admin(self) -> None:
        admin = user_service.list_users()[0]
        with self.assertRaises(user_service.UserServiceError) as ctx:
            user_service.set_user_active(admin["id"], False)
        self.assertEqual(ctx.exception.code, "last_admin")

    def test_session_epoch_changes_after_invalidation(self) -> None:
        user = user_service.create_user("erin", "erinpass1234")
        self.assertEqual(user["session_epoch"], 0)
        epoch = user_service.invalidate_user_sessions(user["id"])
        self.assertEqual(epoch, 1)
        refreshed = user_service.get_user_by_id(user["id"])
        self.assertEqual(refreshed["session_epoch"], 1)

    def test_registration_and_login_are_audited(self) -> None:
        _, code = user_service.create_invite()
        user_service.register_with_invite("frank", "frankpass123", code)
        user_service.authenticate("frank", "frankpass123")

        with self._db() as db:
            actions = {
                row.action
                for row in db.query(SecurityAuditLog).order_by(SecurityAuditLog.id.asc()).all()
            }
        self.assertIn("auth.register", actions)
        self.assertIn("auth.login.success", actions)


class AdminEndpointTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.temp_dir.name)
        self._old_database_path = os.environ.get("DATABASE_PATH")
        os.environ["DATABASE_PATH"] = str(self.data_dir / "test.db")
        Config.reset_instance()
        DatabaseManager.reset_instance()
        user_service.reset_bootstrap_state()
        user_service.create_initial_admin(password="adminpass123")

    def tearDown(self) -> None:
        DatabaseManager.reset_instance()
        Config.reset_instance()
        if self._old_database_path is None:
            os.environ.pop("DATABASE_PATH", None)
        else:
            os.environ["DATABASE_PATH"] = self._old_database_path
        self.temp_dir.cleanup()

    @staticmethod
    def _request(role: str = "admin"):
        return SimpleNamespace(
            state=SimpleNamespace(
                user={
                    "id": 1,
                    "username": "admin" if role == "admin" else "normal",
                    "role": role,
                    "is_active": True,
                    "session_epoch": 0,
                }
            ),
            headers={},
            client=SimpleNamespace(host="127.0.0.1"),
        )

    def test_admin_can_create_and_revoke_invite(self) -> None:
        created = asyncio.run(
            admin_endpoint.create_invite(
                self._request(),
                admin_endpoint.InviteCreateRequest(note="friend", ttlHours=24, maxUses=1),
            )
        )
        self.assertTrue(created["code"])
        invites = asyncio.run(admin_endpoint.list_invites(self._request()))
        self.assertEqual(len(invites["items"]), 1)

        response = asyncio.run(admin_endpoint.revoke_invite(self._request(), created["invite"]["id"]))
        self.assertEqual(response, {"ok": True})

    def test_non_admin_gets_404_for_admin_endpoints(self) -> None:
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(admin_endpoint.list_users(self._request(role="user")))
        self.assertEqual(ctx.exception.status_code, 404)

    def test_admin_can_disable_user(self) -> None:
        user = user_service.create_user("gina", "ginapass1234")
        response = asyncio.run(
            admin_endpoint.update_user_active(
                self._request(),
                user["id"],
                admin_endpoint.UserActiveRequest(active=False),
            )
        )
        self.assertTrue(response["ok"])
        self.assertFalse(response["user"]["is_active"])


if __name__ == "__main__":
    unittest.main()
