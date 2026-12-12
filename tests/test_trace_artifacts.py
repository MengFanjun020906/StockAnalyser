# -*- coding: utf-8 -*-
"""Scheduled runs must publish the same trace artifacts as UI runs."""

from __future__ import annotations

import json
import re
from datetime import date
from types import SimpleNamespace

from src.agent.trace_artifacts import ScheduledTraceWriter, trace_root


def _config(tmp_path):
    return SimpleNamespace(database_path=str(tmp_path / "main.db"))


def _selection_payload() -> dict:
    return {
        "enabled": True,
        "success": True,
        "selection_context": {"run_id": "selection-run"},
        "final_markdown": "# 每日自动选股\n\n- 600519 贵州茅台",
        "final_report_json": {
            "portfolio_allocation": {
                "summary": {"portfolio_action": "open"},
                "full": {
                    "positions_plan": [
                        {
                            "code": "600519",
                            "name": "贵州茅台",
                            "action": "open",
                            "initial_position_pct": 20.0,
                            "execution_mode": "touch",
                        }
                    ]
                },
            }
        },
    }


def test_scheduled_run_is_listable_as_trace_session(tmp_path):
    from api.v1.endpoints import agent as agent_api

    writer = ScheduledTraceWriter(
        session_id="trace-daily-selection-2026-12-12",
        message="每日自动选股",
        config=_config(tmp_path),
        source="daily_selection",
    )
    path = writer.start()
    writer.append_event({"type": "llm_call", "step": 1})
    writer.finish(
        success=True,
        content="# 每日自动选股",
        stock_selection=_selection_payload(),
        provider="deepseek",
        model="deepseek-v4-flash",
        total_steps=3,
        total_tokens=1200,
    )

    assert path is not None
    # Same layout rule the 链路追踪 page uses to discover runs.
    assert re.match(r"^\d{8}-\d{6}-trace-.+$", path.name)
    assert agent_api._trace_session_id_from_artifact_dir(path) == "trace-daily-selection-2026-12-12"

    item = agent_api._trace_history_list_item(path)
    assert item["status"] == "success"
    assert item["message"] == "每日自动选股"
    assert item["result"]["provider"] == "deepseek"
    assert item["result"]["total_steps"] == 3

    summary = json.loads((path / "summary.json").read_text(encoding="utf-8"))
    assert summary["source"] == "daily_selection"
    assert summary["duration_ms"] is not None


def test_failed_scheduled_run_records_error(tmp_path):
    writer = ScheduledTraceWriter(
        session_id="trace-daily-selection-2026-12-13",
        message="每日自动选股",
        config=_config(tmp_path),
    )
    path = writer.start()
    writer.finish(success=False, error="LLM timeout")

    summary = json.loads((path / "summary.json").read_text(encoding="utf-8"))
    assert summary["success"] is False
    assert summary["error"] == "LLM timeout"
    assert (path / "events.ndjson").read_text(encoding="utf-8").count("run_finished") == 1


def test_paper_trading_ingests_scheduled_selection(tmp_path):
    """The daily schedule should feed the shadow books through the same files."""

    from src.agent.paper_trading.artifacts import discover_selection_artifacts

    writer = ScheduledTraceWriter(
        session_id="trace-daily-selection-2026-12-12",
        message="每日自动选股",
        config=_config(tmp_path),
    )
    path = writer.start()
    writer.finish(success=True, content="# 每日自动选股", stock_selection=_selection_payload())

    records = discover_selection_artifacts(trace_root(_config(tmp_path)), since=date(2026, 12, 1))

    assert len(records) == 1
    record = records[0]
    # The directory timestamp is "now", so the decision date comes from it.
    assert record.decision_date == date.today()
    assert [(order.symbol, order.ai_action) for order in record.orders] == [("600519", "open")]
    assert path is not None
