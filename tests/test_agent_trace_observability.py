import json
import os
import time
from types import SimpleNamespace

from api.v1.endpoints import agent as agent_module

from api.v1.endpoints.agent import (
    AgentTraceRunRequest,
    TraceArtifactWriter,
    _build_judge_sanity_summary,
    _build_llm_telemetry_summary,
    _infer_stock_code_from_message,
    _trace_history_item_from_artifact,
    _trace_message_symbols,
)


def test_history_overview_preserves_report_and_defers_diagnostics(tmp_path, monkeypatch):
    path = tmp_path / "20261201-100000-trace-demo"
    path.mkdir()
    (path / "summary.json").write_text('{"success":true}')
    (path / "stock_selection.json").write_text('{"enabled":true,"candidates":["example"]}')
    (path / "final.md").write_text("研究结论正文", encoding="utf-8")
    (path / "events.ndjson").write_text('{"type":"done"}\n')
    full = _trace_history_item_from_artifact("trace-demo", path)["result"]
    assert full["events"] and full["stock_selection"]["candidates"]
    monkeypatch.setattr(agent_module, "_read_trace_events", lambda *_: 1 / 0)
    overview = _trace_history_item_from_artifact("trace-demo", path, overview=True)["result"]
    assert overview["details_run_id"] == path.name
    assert not overview["events"] and "candidates" not in overview["stock_selection"]
    assert overview["content"] == full["content"] and "研究结论正文" in overview["content"]


def test_thread_page_only_reads_visible_recent_summaries(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_module, "_trace_artifact_root", lambda: tmp_path)
    for i in range(5):
        path = tmp_path / f"20261201-10000{i}-trace-{i}"
        path.mkdir()
        (path / "owner.json").write_text(json.dumps({"user_id": 1 if i else 2}))
        os.utime(path, (100 - i, 100 - i))
    reads = []
    original = agent_module._trace_run_summary

    def record(path):
        reads.append(path.name)
        return original(path)

    monkeypatch.setattr(agent_module, "_trace_run_summary", record)
    page = agent_module._trace_thread_index({"id": 1}, 2, 30)
    assert [item["session_id"] for item in page["threads"]] == ["trace-1", "trace-2"]
    assert len(reads) == 2


def test_trace_message_symbols_ignore_market_concept_abbreviations():
    message = "Deepseek IPO概念关联股票，按优先级列出前10"

    assert _trace_message_symbols(message) == []
    assert _infer_stock_code_from_message(message) == ""


def test_trace_message_symbols_keep_real_tickers_alongside_concepts():
    message = "对比 IPO 和 AAPL、600519 的走势"

    assert _trace_message_symbols(message) == ["AAPL", "600519"]
    assert _infer_stock_code_from_message(message) == "600519"


def test_trace_read_hides_internal_json_and_recovers_forecast_fundamentals(tmp_path):
    trace_dir = tmp_path / "20260813-trace-readable"
    trace_dir.mkdir()
    original = """基于证据，以下是决策结果。

```json
{"action":"reject","summary":"当前不宜追高"}
```

---

## 最终结论

当前不宜追高。

## 多维证据

基本面存在亏损风险。
"""
    (trace_dir / "final.md").write_text(original, encoding="utf-8")
    (trace_dir / "summary.json").write_text('{"success":true}', encoding="utf-8")
    (trace_dir / "request.json").write_text(
        '{"message":"分析天通股份","analysis_mode":"planning_execute"}',
        encoding="utf-8",
    )
    (trace_dir / "context.json").write_text('{}', encoding="utf-8")
    (trace_dir / "tool_calls.json").write_text(json.dumps([{
        "tool": "get_tushare_forecast",
        "success": True,
        "result_preview": (
            '{"status":"ok","items":[{"ann_date":"20260715",'
            '"type":"首亏","net_profit_min":-30000,"net_profit_max":-22000}]}'
        ),
    }], ensure_ascii=False), encoding="utf-8")
    (trace_dir / "dimensions.json").write_text(json.dumps({
        "fundamental": {
            "stage": "fundamental",
            "status": "degraded",
            "source": "single_agent_tool_evidence",
            "quality": {
                "dimension": "fundamental",
                "quality": "unavailable",
                "available_tools": [],
                "partial_tools": [],
                "failed_tools": ["get_stock_info"],
                "missing_evidence": ["fundamental_evidence_unavailable"],
            },
            "opinion": {
                "quality": "unavailable",
                "evidence_tools": [],
                "missing_evidence": ["fundamental_evidence_unavailable"],
            },
        },
    }, ensure_ascii=False), encoding="utf-8")

    item = _trace_history_item_from_artifact("trace-readable", trace_dir)

    assert item["result"]["content"].startswith("## 最终结论")
    assert "```json" not in item["result"]["content"]
    assert item["result"]["dimension_evidence"]["fundamental"]["quality"]["quality"] == "partial"
    assert item["result"]["dimension_evidence"]["fundamental"]["opinion"]["quality"] == "partial"
    assert (trace_dir / "final.md").read_text(encoding="utf-8") == original


def test_report_presentation_handles_large_internal_json_without_regex_backtracking():
    from src.agent.report_presentation import normalize_planning_execute_final_content

    payload = {
        "action": "reject",
        "summary": "暂不入场",
        "evidence": {"technical": [f"证据 {index}" for index in range(5000)]},
    }
    content = (
        "基于证据，以下是决策结果。\n\n```json\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
        + "\n```\n\n---\n\n## 最终结论\n\n暂不入场。"
    )

    started = time.perf_counter()
    normalized = normalize_planning_execute_final_content(content)

    assert time.perf_counter() - started < 0.5
    assert normalized == "## 最终结论\n\n暂不入场。"


def test_trace_read_hides_legacy_fundamental_supplement_without_rewriting_artifact(tmp_path):
    trace_dir = tmp_path / "20260813-trace-legacy-fundamental-supplement"
    trace_dir.mkdir()
    original = """## 最终结论

暂不入场。

## 基本面补充资料

以下内容来自公开网页检索。

- **财务表现**：[网页摘要](https://example.com/report)

<!-- deterministic-price-plan:start -->
## 确定性价格计划

- 计划状态：仅观察
<!-- deterministic-price-plan:end -->
"""
    (trace_dir / "final.md").write_text(original, encoding="utf-8")
    (trace_dir / "summary.json").write_text('{"success":true}', encoding="utf-8")
    (trace_dir / "request.json").write_text(
        '{"message":"分析天通股份","analysis_mode":"planning_execute"}',
        encoding="utf-8",
    )
    (trace_dir / "context.json").write_text('{}', encoding="utf-8")
    (trace_dir / "tool_calls.json").write_text('[]', encoding="utf-8")

    item = _trace_history_item_from_artifact(
        "trace-legacy-fundamental-supplement",
        trace_dir,
    )

    content = item["result"]["content"]
    assert "基本面补充资料" not in content
    assert "网页摘要" not in content
    assert "<!-- deterministic-price-plan:start -->" in content
    assert "## 确定性价格计划" in content
    assert (trace_dir / "final.md").read_text(encoding="utf-8") == original


def test_build_llm_telemetry_summary(tmp_path):
    events = [
        {
            "ok": True,
            "stage": "candidate_screening",
            "input_tokens": 100,
            "output_tokens": 50,
            "total_tokens": 150,
            "latency_ms": 1200.5,
            "estimated_cost": 0.001,
        },
        {
            "ok": False,
            "stage": "judge_decision",
            "input_tokens": 80,
            "output_tokens": 0,
            "total_tokens": 80,
            "latency_ms": 300.0,
            "estimated_cost": 0.0004,
        },
    ]
    (tmp_path / "llm_usage.jsonl").write_text(
        "\n".join(json.dumps(item, ensure_ascii=False) for item in events),
        encoding="utf-8",
    )

    summary = _build_llm_telemetry_summary(tmp_path)

    assert summary["total_calls"] == 2
    assert summary["ok_calls"] == 1
    assert summary["failed_calls"] == 1
    assert summary["input_tokens"] == 180
    assert summary["output_tokens"] == 50
    assert summary["total_tokens"] == 230
    assert summary["total_latency_ms"] == 1500.5
    assert summary["estimated_cost"] == 0.0014
    assert {item["stage"] for item in summary["by_stage"]} == {"candidate_screening", "judge_decision"}


def test_build_judge_sanity_summary_extracts_plan_changes():
    stock_selection = {
        "final_report_json": {
            "judge_decision": {
                "summary": {
                    "final_action": "watch",
                    "decision_summary": "等待回踩确认。",
                },
                "full": {
                    "primary_plan_verdict": "downgraded",
                    "sanity_checks": [
                        {
                            "rule_id": "open_without_position_plan",
                            "action": "downgrade",
                            "from_action": "open",
                            "to_action": "watch",
                            "reason": "缺少明确入场条件。",
                        }
                    ],
                    "required_plan_changes": [
                        {"field": "action", "from": "open", "to": "watch"}
                    ],
                },
            },
        },
    }

    summary = _build_judge_sanity_summary(stock_selection)

    assert summary is not None
    assert summary["final_action"] == "watch"
    assert summary["primary_plan_verdict"] == "downgraded"
    assert summary["decision_summary"] == "等待回踩确认。"
    assert summary["check_count"] == 1
    assert summary["required_change_count"] == 1
    assert summary["sanity_checks"][0]["rule_id"] == "open_without_position_plan"


def test_trace_artifact_finalize_writes_observability_summaries(tmp_path, monkeypatch):
    monkeypatch.setattr("api.v1.endpoints.agent._trace_artifact_root", lambda: tmp_path)
    writer = TraceArtifactWriter("trace-observability-test")
    request = AgentTraceRunRequest(message="帮我选一下下周可以入手的股票")
    writer.initialize(request=request, context={})
    (writer.path / "llm_usage.jsonl").write_text(
        json.dumps(
            {
                "ok": True,
                "stage": "judge_decision",
                "input_tokens": 100,
                "output_tokens": 50,
                "total_tokens": 150,
                "latency_ms": 800,
                "estimated_cost": 0.001,
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    stock_selection = {
        "final_report_json": {
            "judge_decision": {
                "summary": {"final_action": "wait", "decision_summary": "降级等待。"},
                "full": {
                    "primary_plan_verdict": "downgraded",
                    "sanity_checks": [{"rule_id": "open_without_position_plan", "action": "downgrade"}],
                    "required_plan_changes": [{"field": "action", "to": "wait"}],
                },
            }
        },
        "selection_context": {"stages": {}},
    }
    result = SimpleNamespace(
        success=True,
        error=None,
        total_steps=0,
        total_tokens=0,
        provider="smoke",
        model="local-json",
        content="ok",
        tool_calls_log=[],
        debate=None,
        report_quality={
            "status": "fallback",
            "initial_issues": ["report_too_short"],
            "source": "deterministic_fallback",
        },
        stock_selection=stock_selection,
    )

    writer.finalize(result=result)

    llm_summary = json.loads((writer.path / "llm_telemetry.json").read_text(encoding="utf-8"))
    judge_summary = json.loads((writer.path / "judge_sanity.json").read_text(encoding="utf-8"))
    summary = json.loads((writer.path / "summary.json").read_text(encoding="utf-8"))
    report_quality = json.loads((writer.path / "report_quality.json").read_text(encoding="utf-8"))
    assert llm_summary["total_calls"] == 1
    assert llm_summary["total_tokens"] == 150
    assert judge_summary["final_action"] == "wait"
    assert judge_summary["sanity_checks"][0]["rule_id"] == "open_without_position_plan"
    assert summary["llm_telemetry"]["total_calls"] == 1
    assert summary["judge_sanity"]["required_change_count"] == 1
    assert report_quality["status"] == "fallback"
    assert summary["report_quality"]["initial_issues"] == ["report_too_short"]


def test_trace_artifact_writer_aggregates_dimension_opinions(tmp_path, monkeypatch):
    monkeypatch.setattr("api.v1.endpoints.agent._trace_artifact_root", lambda: tmp_path)
    writer = TraceArtifactWriter("trace-dimensions-test")
    request = AgentTraceRunRequest(message="分析 600519")
    writer.initialize(request=request, context={})

    writer.append_event({
        "type": "stage_done",
        "stage": "capital",
        "status": "completed",
        "duration": 1.2,
        "dimension_status": {
            "quality": "partial",
            "missing_evidence": ["margin_trading"],
        },
        "dimension_opinion": {
            "signal": "hold",
            "confidence": 0.6,
            "reasoning": "资金证据部分可用",
            "quality": "partial",
            "missing_evidence": ["margin_trading"],
        },
    })

    dimensions = json.loads((writer.path / "dimensions.json").read_text(encoding="utf-8"))
    assert dimensions["capital"]["quality"]["quality"] == "partial"
    assert dimensions["capital"]["opinion"]["missing_evidence"] == ["margin_trading"]


def test_trace_artifact_writer_builds_dimensions_from_single_agent_tools(tmp_path, monkeypatch):
    monkeypatch.setattr("api.v1.endpoints.agent._trace_artifact_root", lambda: tmp_path)
    writer = TraceArtifactWriter("trace-single-agent-dimensions")
    request = AgentTraceRunRequest(message="分析太极实业")
    writer.initialize(request=request, context={})
    tool_calls = [
        {
            "step": 1,
            "tool": "search_comprehensive_intel",
            "arguments": {"stock_code": "600667"},
            "success": True,
            "result_preview": '{"status":"ok","intel":{"items":[{"title":"公司公告"}]}}',
        },
        {
            "step": 2,
            "tool": "get_tushare_financial_indicators",
            "arguments": {"stock_code": "600667"},
            "success": True,
            "result_preview": '{"status":"ok","items":[{"roe":8.4}]}',
        },
    ]
    result = SimpleNamespace(
        success=True,
        content="ok",
        error=None,
        total_steps=2,
        total_tokens=0,
        provider="test",
        model="test",
        tool_calls_log=tool_calls,
        debate=None,
        report_quality=None,
        stock_selection=None,
    )

    writer.finalize(result=result)

    dimensions = json.loads((writer.path / "dimensions.json").read_text(encoding="utf-8"))
    assert dimensions["intel"]["quality"]["quality"] != "unavailable"
    assert dimensions["fundamental"]["quality"]["quality"] != "unavailable"
    assert dimensions["intel"]["source"] == "single_agent_tool_evidence"


def test_trace_finalize_preserves_multi_agent_opinion_and_adds_tool_coverage(tmp_path, monkeypatch):
    monkeypatch.setattr("api.v1.endpoints.agent._trace_artifact_root", lambda: tmp_path)
    writer = TraceArtifactWriter("trace-multi-agent-dimensions")
    request = AgentTraceRunRequest(message="分析太极实业")
    writer.initialize(request=request, context={})
    opinion = {
        "signal": "hold",
        "confidence": 0.6,
        "quality": "partial",
        "reasoning": "财务数据部分可用",
        "missing_evidence": ["cash_flow"],
    }
    writer.append_event({
        "type": "stage_done",
        "stage": "fundamental",
        "status": "completed",
        "duration": 1.0,
        "dimension_status": {"quality": "partial", "missing_evidence": ["cash_flow"]},
        "dimension_opinion": opinion,
    })
    result = SimpleNamespace(
        success=True,
        content="ok",
        error=None,
        total_steps=1,
        total_tokens=0,
        provider="test",
        model="test",
        tool_calls_log=[{
            "step": 1,
            "tool": "get_tushare_financial_indicators",
            "arguments": {"stock_code": "600667"},
            "success": True,
            "result_preview": '{"status":"ok","items":[{"roe":8.4}]}',
        }],
        debate=None,
        report_quality=None,
        stock_selection=None,
    )

    writer.finalize(result=result)

    dimensions = json.loads((writer.path / "dimensions.json").read_text(encoding="utf-8"))
    assert dimensions["fundamental"]["opinion"] == opinion
    assert dimensions["fundamental"]["tool_evidence"]["available_tools"] == [
        "get_tushare_financial_indicators"
    ]


def test_build_trace_session_memory_records_question_facts_and_conclusion(tmp_path, monkeypatch):
    from api.v1.endpoints import agent as agent_module

    monkeypatch.setattr(agent_module, "_trace_artifact_root", lambda: tmp_path)
    artifact_dir = tmp_path / "20261206-120000-trace-memory"
    artifact_dir.mkdir()

    request = agent_module.AgentTraceRunRequest(
        message="分析 600519 的入场机会",
        session_id="trace-memory",
    )
    context = {
        "stock_code": "600519",
        "_trace_intent_resolution": {"intent": "entry_analysis"},
    }
    memory = agent_module._build_trace_session_memory(
        session_id="trace-memory",
        artifact_dir=artifact_dir,
        request=request,
        context=context,
        result=SimpleNamespace(success=True, error=None),
        tool_calls=[
            {
                "tool": "get_realtime_quote",
                "success": True,
                "result_preview": json.dumps({
                    "code": "600519",
                    "price": 1500,
                    "pct_change": 2.1,
                    "items": [1, 2, 3],
                }),
            },
            {
                "tool": "get_capital_flow",
                "success": False,
                "result_preview": "timeout",
            },
        ],
        dimension_evidence={
            "technical": {
                "status": "completed",
                "tool_evidence": {
                    "quality": "ok",
                    "available_tools": ["analyze_trend"],
                    "partial_tools": [],
                    "missing_evidence": [],
                },
                "opinion": {"summary": "趋势向上"},
            },
        },
        composite_verdict={"score": 0.72, "status": "ok", "reasons": ["a"]},
        risk_gate={"status": "passed", "risk_level": "medium"},
        final_content="## 最终结论\n\n可以分批建仓。\n\n## 多维证据\n\n细节略。",
    )

    assert memory["round"] == 1
    assert memory["session_id"] == "trace-memory"
    assert memory["question"].startswith("分析 600519")
    assert memory["stock_code"] == "600519"
    assert memory["intent"] == "entry_analysis"
    assert memory["success"] is True
    assert memory["conclusion"] == "可以分批建仓。"
    assert memory["risk_gate"] == {"status": "passed", "risk_level": "medium"}

    cards = memory["fact_cards"]
    dimension_card = next(card for card in cards if card["type"] == "dimension")
    assert dimension_card["label"] == "技术面"
    assert dimension_card["quality"] == "ok"
    assert dimension_card["tools"] == ["analyze_trend"]
    assert dimension_card["summary"] == "趋势向上"

    quote_card = next(card for card in cards if card.get("tool") == "get_realtime_quote")
    assert quote_card["status"] == "success"
    assert "1500" in quote_card["fact"]
    assert "list[3]" in quote_card["fact"]

    failed_card = next(card for card in cards if card.get("tool") == "get_capital_flow")
    assert failed_card["status"] == "failed"
    assert failed_card["fact"] == "timeout"


def test_load_trace_session_memory_prefers_latest_artifact_with_memory(tmp_path, monkeypatch):
    from api.v1.endpoints import agent as agent_module

    monkeypatch.setattr(agent_module, "_trace_artifact_root", lambda: tmp_path)
    older = tmp_path / "20261206-110000-trace-memory"
    older.mkdir()
    (older / "session_memory.json").write_text('{"round": 1}', encoding="utf-8")
    latest_without_memory = tmp_path / "20261206-130000-trace-memory"
    latest_without_memory.mkdir()

    assert agent_module._load_trace_session_memory("trace-memory") == {"round": 1}

    newer = tmp_path / "20261206-120000-trace-memory"
    newer.mkdir()
    (newer / "session_memory.json").write_text('{"round": 2}', encoding="utf-8")

    assert agent_module._load_trace_session_memory("trace-memory") == {"round": 2}
