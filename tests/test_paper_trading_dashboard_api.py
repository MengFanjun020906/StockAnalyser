# -*- coding: utf-8 -*-
"""Paper-trading dashboard API contract tests (offline, no network)."""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from tests.litellm_stub import ensure_litellm_stub

ensure_litellm_stub()

import src.auth as auth
from api.app import create_app
from src.agent.paper_trading.store import PaperTradingStore
from src.config import Config
from src.services import market_index_service
from src.services.market_index_service import market_phase
from src.services.paper_trading_dashboard_service import PaperTradingDashboardService
from src.storage import DatabaseManager


def _reset_auth_globals() -> None:
    auth._auth_enabled = None
    auth._session_secret = None
    auth._password_hash_salt = None
    auth._password_hash_stored = None
    auth._rate_limit = {}


class PaperTradingDashboardApiTestCase(unittest.TestCase):
    RISK_ENV_KEYS = (
        "AGENT_PAPER_TRADING_POSITION_CAP_PCT",
        "AGENT_PAPER_TRADING_MAX_DRAWDOWN_PCT",
    )

    def setUp(self) -> None:
        _reset_auth_globals()
        for key in self.RISK_ENV_KEYS:
            os.environ.pop(key, None)
        self.temp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.temp_dir.name)
        self.db_path = self.data_dir / "paper_dashboard.db"
        self.paper_dir = self.data_dir / "paper_trading"
        self.env_path = self.data_dir / ".env"
        self.env_path.write_text(
            "\n".join(
                [
                    "STOCK_LIST=600519",
                    "GEMINI_API_KEY=test",
                    "ADMIN_AUTH_ENABLED=false",
                    "ENABLE_REALTIME_QUOTE=false",
                    "AGENT_PAPER_TRADING_ENABLED=true",
                    "AGENT_PAPER_TRADING_INITIAL_CASH=200000",
                    f"AGENT_PAPER_TRADING_DB_DIR={self.paper_dir}",
                    f"DATABASE_PATH={self.db_path}",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        self._env_patch = patch.dict(
            os.environ,
            {
                "ENV_FILE": str(self.env_path),
                "DATABASE_PATH": str(self.db_path),
                "ENABLE_REALTIME_QUOTE": "false",
                "AGENT_PAPER_TRADING_ENABLED": "true",
                "AGENT_PAPER_TRADING_INITIAL_CASH": "200000",
                "AGENT_PAPER_TRADING_DB_DIR": str(self.paper_dir),
            },
        )
        self._env_patch.start()
        Config.reset_instance()
        DatabaseManager.reset_instance()
        market_index_service.reset_index_cache()
        self.client = TestClient(create_app(static_dir=self.data_dir / "empty-static"))
        self._name_patch = patch.object(
            PaperTradingDashboardService, "_stock_names", return_value={}
        )
        self._name_patch.start()

    def tearDown(self) -> None:
        self._name_patch.stop()
        DatabaseManager.reset_instance()
        Config.reset_instance()
        market_index_service.reset_index_cache()
        self._env_patch.stop()
        for key in self.RISK_ENV_KEYS:
            os.environ.pop(key, None)
        self.temp_dir.cleanup()

    def _seed_book(self) -> None:
        store = PaperTradingStore(self.paper_dir / "a.db", "A")
        store.ensure_account(200000)
        store.save_nav(
            "2026-12-08",
            {
                "cash": 200000,
                "market_value": 0,
                "equity": 200000,
                "benchmark_close": 5000,
                "benchmark_nav": 200000,
                "positions_count": 0,
            },
        )
        store.save_nav(
            "2026-12-09",
            {
                "cash": 190000,
                "market_value": 20000,
                "equity": 210000,
                "benchmark_close": 5125,
                "benchmark_nav": 205000,
                "positions_count": 1,
            },
        )
        store.save_positions(
            "2026-12-09",
            [
                {
                    "symbol": "600519",
                    "quantity": 1000,
                    "available_quantity": 0,
                    "avg_price": 19.0,
                    "last_price": 20.0,
                    "stop_loss": 17.0,
                    "target_1": 22.0,
                    "target_2": 25.0,
                    "target_1_exit_ratio": 0.5,
                    "target_1_done": 0,
                    "decision_id": "pd-1",
                }
            ],
        )
        store.save_trades(
            "2026-12-09",
            [
                {
                    "trade_id": "pt-1",
                    "symbol": "600519",
                    "side": "buy",
                    "quantity": 1000,
                    "price": 19.0,
                    "fees": 5.0,
                    "amount": 19000.0,
                    "reason": "entry_zone_touched",
                    "decision_id": "pd-1",
                }
            ],
        )
        store.upsert_decision(
            {
                "decision_id": "pd-1",
                "symbol": "600519",
                "source": "selection",
                "run_id": "run-1",
                "entry_as_of": "2026-12-09",
                "entry_price": 19.0,
                "quantity": 1000,
                "entry_fees": 5.0,
                "status": "open",
                "close_in_zone": True,
            }
        )

    def test_overview_and_sections(self) -> None:
        self._seed_book()

        overview = self.client.get("/api/v1/paper-trading/overview", params={"book": "A"}).json()
        self.assertTrue(overview["enabled"])
        self.assertTrue(overview["available"])
        self.assertEqual(overview["as_of"], "2026-12-09")
        account = overview["account"]
        self.assertEqual(account["equity"], 210000)
        self.assertEqual(account["total_return_pct"], 5.0)
        self.assertEqual(account["today_return"], 10000)
        self.assertEqual(account["benchmark_return_pct"], 2.5)
        self.assertEqual(account["excess_return_pct"], 2.5)
        self.assertEqual(account["max_drawdown_pct"], 0.0)

        positions = self.client.get("/api/v1/paper-trading/positions", params={"book": "A"}).json()
        self.assertEqual(positions["as_of"], "2026-12-09")
        item = positions["items"][0]
        self.assertEqual(item["symbol"], "600519")
        self.assertEqual(item["price_source"], "close")
        self.assertEqual(item["market_value"], 20000.0)
        self.assertEqual(item["unrealized_pnl"], 1000.0)
        self.assertEqual(item["weight_pct"], 100.0)

        nav = self.client.get("/api/v1/paper-trading/nav", params={"book": "A"}).json()
        self.assertEqual(nav["initial_cash"], 200000.0)
        self.assertEqual(len(nav["points"]), 2)
        self.assertEqual(nav["points"][-1]["nav"], 1.05)

        trades = self.client.get("/api/v1/paper-trading/trades", params={"book": "A"}).json()
        self.assertEqual(trades["items"][0]["symbol"], "600519")
        self.assertEqual(trades["items"][0]["side"], "buy")

        decisions = self.client.get("/api/v1/paper-trading/decisions", params={"book": "A"}).json()
        self.assertEqual(decisions["stats"]["open"], 1)
        self.assertEqual(decisions["items"][0]["decision_id"], "pd-1")

        books = self.client.get("/api/v1/paper-trading/books").json()
        by_book = {row["book"]: row for row in books["books"]}
        self.assertTrue(by_book["A"]["available"])
        self.assertFalse(by_book["B"]["available"])

    def test_empty_ledger_is_displayed_not_failed(self) -> None:
        response = self.client.get("/api/v1/paper-trading/overview", params={"book": "B"})
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["enabled"])
        self.assertFalse(payload["available"])
        self.assertIn("尚未初始化", payload["message"])

    def test_settle_endpoint_runs_one_session(self) -> None:
        from src.agent.paper_trading import runner

        fake = {
            "status": "ok",
            "as_of": "2026-12-09",
            "books": {"A": {"status": "ok"}, "B": {"status": "ok"}},
        }
        with patch.object(runner, "run_paper_books", return_value=fake) as mocked:
            response = self.client.post("/api/v1/paper-trading/settle")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["as_of"], "2026-12-09")
        self.assertIn("已完成结算", payload["message"])
        self.assertTrue(mocked.called)

    def test_settle_endpoint_reports_missing_bars(self) -> None:
        from src.agent.paper_trading import runner

        fake = {
            "status": "ok",
            "as_of": "2026-12-09",
            "books": {"A": {"status": "no_bar"}, "B": {"status": "no_bar"}},
        }
        with patch.object(runner, "run_paper_books", return_value=fake):
            response = self.client.post("/api/v1/paper-trading/settle")

        self.assertEqual(response.status_code, 200)
        self.assertIn("无法结算", response.json()["message"])

    def test_risk_config_roundtrip(self) -> None:
        initial = self.client.get("/api/v1/paper-trading/risk-config")
        self.assertEqual(initial.status_code, 200)
        self.assertEqual(initial.json()["position_cap_pct"], 0.0)
        self.assertEqual(initial.json()["max_drawdown_pct"], 0.0)

        updated = self.client.put(
            "/api/v1/paper-trading/risk-config",
            json={"position_cap_pct": 15, "max_drawdown_pct": 8},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["position_cap_pct"], 15.0)
        self.assertEqual(updated.json()["max_drawdown_pct"], 8.0)

        env_text = self.env_path.read_text(encoding="utf-8")
        self.assertIn("AGENT_PAPER_TRADING_POSITION_CAP_PCT=15", env_text)
        self.assertIn("AGENT_PAPER_TRADING_MAX_DRAWDOWN_PCT=8", env_text)

        overview = self.client.get("/api/v1/paper-trading/overview", params={"book": "A"}).json()
        self.assertEqual(overview["risk"]["position_cap_pct"], 15.0)
        self.assertEqual(overview["risk"]["max_drawdown_pct"], 8.0)

        # A second write must take effect immediately: the running process must not
        # keep serving the previous values from its own environment.
        reset = self.client.put(
            "/api/v1/paper-trading/risk-config",
            json={"position_cap_pct": 0, "max_drawdown_pct": 0},
        )
        self.assertEqual(reset.status_code, 200)
        self.assertEqual(reset.json()["position_cap_pct"], 0.0)
        self.assertEqual(self.client.get("/api/v1/paper-trading/risk-config").json()["max_drawdown_pct"], 0.0)

    def test_risk_config_rejects_out_of_range(self) -> None:
        response = self.client.put(
            "/api/v1/paper-trading/risk-config",
            json={"position_cap_pct": 150, "max_drawdown_pct": 0},
        )
        self.assertEqual(response.status_code, 422)

    def test_index_dashboard_payload(self) -> None:
        with patch.object(market_index_service, "_fetch_realtime", return_value=[]), patch.object(
            market_index_service,
            "_fetch_index_daily",
            return_value=[{"date": "2026-12-09", "open": 1, "close": 2, "high": 3, "low": 0}],
        ), patch.object(
            market_index_service,
            "_fetch_index_intraday",
            return_value=[{"time": "09:31", "price": 100.0, "avg": 100.0, "volume": 1.0}],
        ):
            response = self.client.get("/api/v1/market/indices/dashboard")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(len(payload["indices"]), 3)
        self.assertEqual(payload["indices"][0]["name"], "上证指数")
        self.assertEqual(payload["indices"][0]["intraday"]["points"][0]["price"], 100.0)
        self.assertEqual(len(payload["indices"][0]["daily"]["bars"]), 1)

    def test_index_dashboard_degrades_on_source_failure(self) -> None:
        with patch.object(
            market_index_service, "_fetch_realtime", side_effect=RuntimeError("boom")
        ), patch.object(
            market_index_service, "_fetch_index_daily", side_effect=RuntimeError("boom")
        ), patch.object(
            market_index_service, "_fetch_index_intraday", side_effect=RuntimeError("boom")
        ):
            response = self.client.get("/api/v1/market/indices/dashboard")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(len(payload["indices"]), 3)
        self.assertEqual(payload["indices"][0]["intraday"]["points"], [])


class MarketPhaseTestCase(unittest.TestCase):
    def test_phase_boundaries(self) -> None:
        self.assertEqual(market_phase(datetime(2026, 12, 10, 9, 0))["phase"], "pre_open")
        self.assertEqual(market_phase(datetime(2026, 12, 10, 10, 0))["phase"], "open")
        self.assertEqual(market_phase(datetime(2026, 12, 10, 12, 0))["phase"], "break")
        self.assertEqual(market_phase(datetime(2026, 12, 10, 16, 0))["phase"], "closed")
        weekend = market_phase(datetime(2026, 12, 12, 10, 0))
        self.assertEqual(weekend["phase"], "closed")
        self.assertFalse(weekend["is_trading_day"])


if __name__ == "__main__":
    unittest.main()
