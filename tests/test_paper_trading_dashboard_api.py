# -*- coding: utf-8 -*-
"""Paper-trading dashboard API contract tests (offline, no network)."""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from tests.litellm_stub import ensure_litellm_stub

ensure_litellm_stub()

import src.auth as auth
from api.app import create_app
from src.agent.paper_trading.store import PaperTradingStore
from src.config import Config
from src.services import market_index_service
from src.services import paper_trading_dashboard_service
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
        from api.v1.endpoints import paper_trading as paper_trading_api

        paper_trading_api._last_settle_at = None
        self._settle_interval_patch = patch.object(
            paper_trading_api, "_SETTLE_MIN_INTERVAL_SECONDS", 0.0
        )
        self._settle_interval_patch.start()
        self.client = TestClient(create_app(static_dir=self.data_dir / "empty-static"))
        self._name_patch = patch.object(
            PaperTradingDashboardService, "_stock_names", return_value={}
        )
        self._name_patch.start()

    def tearDown(self) -> None:
        self._name_patch.stop()
        self._settle_interval_patch.stop()
        from api.v1.endpoints import paper_trading as paper_trading_api

        paper_trading_api._last_settle_at = None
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
        store.record_ingest({
            "source": "execution_session", "run_id": "2026-12-09", "decision_date": "2026-12-09",
            "payload": {"outcomes": {"600519": "已成交"}, "filled": ["600519"], "skips": []},
        })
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
        self.assertEqual(overview["execution_history"][0]["details"], [{"symbol": "600519", "reason": "已成交"}])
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
        # Weight is measured against total equity (cash + market value), not
        # against the sum of positions, so a 190k/20k book shows ~9.5%.
        self.assertEqual(item["weight_pct"], 9.52)
        self.assertEqual(positions["weight_basis"], "equity")
        self.assertEqual(positions["equity"], 210000.0)
        self.assertEqual(positions["settled_equity"], 210000.0)
        self.assertEqual(positions["cash"], 190000.0)
        self.assertEqual(positions["settled_market_value"], 20000.0)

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

    def _positions_with_quote(self, moment: datetime):
        paper_trading_dashboard_service._QUOTE_CACHE.clear()
        self.addCleanup(paper_trading_dashboard_service._QUOTE_CACHE.clear)
        config = SimpleNamespace(
            enable_realtime_quote=True,
            agent_paper_trading_enabled=True,
            agent_paper_trading_initial_cash=200000,
            agent_paper_trading_db_dir=str(self.paper_dir),
        )
        service = PaperTradingDashboardService(config=config, now=moment)
        with patch.object(
            paper_trading_dashboard_service,
            "_fetch_tencent_quotes",
            return_value={"600519": (25.0, "贵州茅台")},
        ):
            return service.positions("A")

    def test_post_close_positions_use_latest_close_quote(self) -> None:
        # Between the close and the evening settlement the ledger still holds
        # yesterday's close, so the display must pick up today's close quote.
        self._seed_book()

        payload = self._positions_with_quote(datetime(2026, 12, 9, 16, 30))

        item = payload["items"][0]
        self.assertEqual(item["current_price"], 25.0)
        self.assertEqual(item["price_source"], "close")
        self.assertEqual(item["last_price"], 20.0)
        self.assertEqual(item["market_value"], 25000.0)
        self.assertEqual(item["settled_market_value"], 20000.0)
        self.assertEqual(payload["equity"], 215000.0)

    def test_live_positions_mark_quote_as_realtime(self) -> None:
        self._seed_book()

        payload = self._positions_with_quote(datetime(2026, 12, 9, 10, 30))

        item = payload["items"][0]
        self.assertEqual(item["current_price"], 25.0)
        self.assertEqual(item["price_source"], "realtime")

    def _overview_with_quote(self, moment: datetime, quotes=None):
        paper_trading_dashboard_service._QUOTE_CACHE.clear()
        self.addCleanup(paper_trading_dashboard_service._QUOTE_CACHE.clear)
        config = SimpleNamespace(
            enable_realtime_quote=True,
            agent_paper_trading_enabled=True,
            agent_paper_trading_initial_cash=200000,
            agent_paper_trading_db_dir=str(self.paper_dir),
        )
        service = PaperTradingDashboardService(config=config, now=moment)
        with patch.object(
            paper_trading_dashboard_service,
            "_fetch_tencent_quotes",
            return_value={"600519": (25.0, "贵州茅台")} if quotes is None else quotes,
        ):
            return service.overview("A")

    def test_post_close_overview_uses_latest_close_estimate(self) -> None:
        # After the close the settled account still reflects yesterday's
        # close; the overview estimate must include the held stock at today's close.
        self._seed_book()

        payload = self._overview_with_quote(datetime(2026, 12, 10, 16, 30))

        self.assertEqual(payload["settlement"]["state"], "pending")
        account = payload["account"]
        self.assertEqual(account["equity"], 210000.0)
        self.assertEqual(account["total_return_pct"], 5.0)
        intraday = payload["intraday"]
        self.assertTrue(intraday["available"])
        self.assertEqual(intraday["basis"], "close")
        self.assertEqual(intraday["equity"], 215000.0)
        self.assertEqual(intraday["market_value"], 25000.0)
        self.assertEqual(intraday["total_return"], 15000.0)
        self.assertEqual(intraday["total_return_pct"], 7.5)
        self.assertEqual(intraday["today_return"], 15000.0)
        self.assertEqual(intraday["today_return_pct"], 7.5)
        self.assertFalse(intraday["stale"])

    def test_live_overview_marks_realtime_basis(self) -> None:
        self._seed_book()

        payload = self._overview_with_quote(datetime(2026, 12, 10, 10, 30))

        intraday = payload["intraday"]
        self.assertTrue(intraday["available"])
        self.assertEqual(intraday["basis"], "realtime")
        self.assertEqual(intraday["equity"], 215000.0)

    def test_post_close_overview_falls_back_without_quotes(self) -> None:
        self._seed_book()

        payload = self._overview_with_quote(datetime(2026, 12, 10, 16, 30), quotes={})

        self.assertIsNone(payload["intraday"])
        self.assertEqual(payload["account"]["equity"], 210000.0)

    def test_books_return_pct_uses_latest_close_estimate(self) -> None:
        # The book tabs show cumulative return, so they must follow the same
        # latest-price estimate as the overview instead of the settled equity.
        self._seed_book()
        paper_trading_dashboard_service._QUOTE_CACHE.clear()
        self.addCleanup(paper_trading_dashboard_service._QUOTE_CACHE.clear)
        config = SimpleNamespace(
            enable_realtime_quote=True,
            agent_paper_trading_enabled=True,
            agent_paper_trading_initial_cash=200000,
            agent_paper_trading_db_dir=str(self.paper_dir),
        )

        with patch.object(
            paper_trading_dashboard_service,
            "_fetch_tencent_quotes",
            return_value={"600519": (25.0, "贵州茅台")},
        ):
            payload = PaperTradingDashboardService(
                config=config, now=datetime(2026, 12, 10, 16, 30)
            ).books()

        by_book = {row["book"]: row for row in payload["books"]}
        self.assertEqual(by_book["A"]["equity"], 215000.0)
        self.assertEqual(by_book["A"]["return_pct"], 7.5)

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
        self.assertIn("未完成结算", response.json()["message"])

    def test_settle_message_reports_mixed_book_status(self) -> None:
        from src.agent.paper_trading import runner

        fake = {
            "status": "ok",
            "as_of": "2026-12-09",
            "books": {"A": {"status": "ok"}, "B": {"status": "no_bar"}},
        }
        with patch.object(runner, "run_paper_books", return_value=fake):
            payload = self.client.post("/api/v1/paper-trading/settle").json()

        # Only one book settled: the message must not claim full success.
        self.assertIn("部分结算完成", payload["message"])
        self.assertIn("B 账本缺少 2026-12-09 的日线数据", payload["message"])

    def test_settle_message_reports_refused_rewrite(self) -> None:
        from src.agent.paper_trading import runner

        fake = {
            "status": "ok",
            "as_of": "1999-01-01",
            "books": {
                "A": {"status": "refused_historical_rewrite"},
                "B": {"status": "no_bar"},
            },
        }
        with patch.object(runner, "run_paper_books", return_value=fake):
            payload = self.client.post("/api/v1/paper-trading/settle").json()

        self.assertIn("未完成结算", payload["message"])
        self.assertIn("拒绝回写", payload["message"])

    def test_featured_books_do_not_fall_back_to_a(self):
        for book in ("C", "E"):
            result = self.client.get("/api/v1/paper-trading/overview", params={"book": book})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()["book"], book)

    def test_invalid_book_is_rejected(self) -> None:
        # Silent fallback to A hides client bugs, so unknown books are a 400.
        for endpoint in ("overview", "positions", "nav", "trades", "decisions"):
            response = self.client.get(f"/api/v1/paper-trading/{endpoint}", params={"book": "Z"})
            self.assertEqual(response.status_code, 400, endpoint)
            self.assertEqual(response.json()["error"], "invalid_book")

    def test_nav_and_decisions_limit_bounds(self) -> None:
        self._seed_book()
        self.assertEqual(
            self.client.get("/api/v1/paper-trading/nav", params={"book": "A", "limit": 0}).status_code,
            422,
        )
        self.assertEqual(
            self.client.get(
                "/api/v1/paper-trading/nav", params={"book": "A", "limit": 5000}
            ).status_code,
            422,
        )
        trimmed = self.client.get(
            "/api/v1/paper-trading/nav", params={"book": "A", "limit": 1}
        ).json()
        self.assertEqual(trimmed["returned_points"], 1)
        self.assertEqual(trimmed["total_points"], 2)

        decisions = self.client.get(
            "/api/v1/paper-trading/decisions", params={"book": "A", "limit": 1}
        ).json()
        self.assertEqual(len(decisions["items"]), 1)
        self.assertEqual(decisions["stats"]["total"], 1)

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

    def test_risk_config_partial_update_keeps_other_knob(self) -> None:
        self.client.put(
            "/api/v1/paper-trading/risk-config",
            json={"position_cap_pct": 15, "max_drawdown_pct": 8},
        )
        # Only the drawdown is sent; the position cap must survive.
        updated = self.client.put(
            "/api/v1/paper-trading/risk-config",
            json={"max_drawdown_pct": 12},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["position_cap_pct"], 15.0)
        self.assertEqual(updated.json()["max_drawdown_pct"], 12.0)
        env_text = self.env_path.read_text(encoding="utf-8")
        self.assertIn("AGENT_PAPER_TRADING_POSITION_CAP_PCT=15", env_text)
        self.assertIn("AGENT_PAPER_TRADING_MAX_DRAWDOWN_PCT=12", env_text)

    def test_risk_config_empty_payload_rejected(self) -> None:
        response = self.client.put("/api/v1/paper-trading/risk-config", json={})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "empty_update")

    def test_settle_rate_limited(self) -> None:
        from src.agent.paper_trading import runner
        from api.v1.endpoints import paper_trading as paper_trading_api

        fake = {"status": "ok", "as_of": "2026-12-09", "books": {"A": {"status": "ok"}}}
        with patch.object(paper_trading_api, "_SETTLE_MIN_INTERVAL_SECONDS", 30.0), patch.object(
            runner, "run_paper_books", return_value=fake
        ):
            paper_trading_api._last_settle_at = None
            first = self.client.post("/api/v1/paper-trading/settle")
            second = self.client.post("/api/v1/paper-trading/settle")

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 429)
        self.assertEqual(second.json()["error"], "settle_rate_limited")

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


    def test_index_daily_falls_back_to_tushare(self) -> None:
        import pandas as pd

        from datetime import date

        frame = pd.DataFrame(
            [
                {
                    "trade_date": "20261208",
                    "open": 3600.0,
                    "high": 3650.0,
                    "low": 3590.0,
                    "close": 3640.0,
                    "vol": 1.0,
                    "amount": 2.0,
                },
                {
                    "trade_date": "20261209",
                    "open": 3640.0,
                    "high": 3660.0,
                    "low": 3630.0,
                    "close": 3652.7,
                    "vol": 1.0,
                    "amount": 2.0,
                },
            ]
        )
        with patch.object(
            market_index_service, "_fetch_daily_tencent", side_effect=RuntimeError("waf")
        ), patch.object(
            market_index_service, "_fetch_daily_akshare", side_effect=RuntimeError("eastmoney down")
        ), patch(
            "data_provider.tushare_client.query_tushare_api", return_value=frame
        ):
            bars = market_index_service._fetch_index_daily("sh000001", date(2026, 12, 9))

        self.assertEqual([bar["date"] for bar in bars], ["2026-12-08", "2026-12-09"])
        self.assertEqual(bars[-1]["close"], 3652.7)

    def test_index_daily_falls_back_to_local_cache(self) -> None:
        from datetime import date

        from src.backtest.factor_eval.data import BenchmarkSeries

        series = BenchmarkSeries(
            code="000001.SH",
            bars={date(2026, 12, 9): {"open": 3640.0, "close": 3652.7}},
            source="cache",
        )
        with patch.object(
            market_index_service, "_fetch_daily_tencent", side_effect=RuntimeError("waf")
        ), patch.object(
            market_index_service, "_fetch_daily_akshare", side_effect=RuntimeError("eastmoney down")
        ), patch.object(
            market_index_service, "_fetch_daily_tushare", side_effect=RuntimeError("no token")
        ), patch(
            "src.backtest.factor_eval.data.load_benchmark_series", return_value=series
        ):
            bars = market_index_service._fetch_index_daily("sh000001", date(2026, 12, 9))

        self.assertEqual(len(bars), 1)
        self.assertEqual(bars[0]["close"], 3652.7)

    def test_realtime_falls_back_to_tencent(self) -> None:
        with patch.object(
            market_index_service, "_fetch_realtime_sina", side_effect=RuntimeError("sina down")
        ), patch.object(
            market_index_service,
            "_fetch_realtime_tencent",
            return_value=[{"code": "sh000001", "current": 3652.7}],
        ):
            rows = market_index_service._fetch_realtime()

        self.assertEqual(rows[0]["code"], "sh000001")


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
