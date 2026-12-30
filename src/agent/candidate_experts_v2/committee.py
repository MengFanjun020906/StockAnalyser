# -*- coding: utf-8 -*-
"""LLM expert committee facade for candidate discovery.

This module is the *only* entry point that stock_selection should use when
``AGENT_CANDIDATE_DISCOVERY_MODE=llm_expert_committee`` or
``AGENT_CANDIDATE_DISCOVERY_MODE=thesis_desk_committee``.

Both modes return a payload structurally compatible with the deterministic
``discover_watchlist_candidates`` tool so downstream pipeline stages remain
untouched.

``run_committee_discovery`` (llm_expert_committee mode) delegates to
``run_thesis_desk_committee`` (P4 thesis-desk pipeline: recall → desks →
aggregate → allocate_slots) and preserves the legacy payload shape.

Seed pool construction (ordered/capped deterministic sources, runs before any LLM call):
1. User-provided target_symbols → source="user_watchlist"
2. Daily screener / local post-close candidates → source="daily_screener"
3. AlphaSift + Sequoia quant candidates → source="alphasift" / "sequoia"
4. Market heat / theme / capital anomaly candidates → source-specific buckets
5. Optional Graphiti / news-signal-card evidence attaches to seeds without replacing source provenance.

If the committee expert layer fails or returns no picks, the facade fails the
candidate-discovery stage and attaches diagnostics. The seed pool is input
provenance, not an automatic L1 candidate fallback.
"""

from __future__ import annotations

import json
import logging
import math
import re
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from src.agent.candidate_experts_v2.experts.base import (
    LLMCallable,
    LLMToolCall,
    LLMTurn,
)
from src.agent.candidate_experts_v2.runtime import run_experts_parallel
from src.agent.candidate_experts_v2.schemas import (
    AggregatedCandidate,
    ExpertPacketV2,
    FeatureRow,
    SeedItem,
    SeedSummaryV2,
)
from src.agent.candidate_experts_v2.runtime import ExpertTask  # noqa: F401 — re-export for callers
from src.agent.theme_momentum import (
    apply_theme_profile_to_seed,
    build_theme_momentum_snapshot,
)

logger = logging.getLogger(__name__)

# Stance strength for resolving a single top-level stance from per-desk stances.
_STANCE_RANK: Dict[str, int] = {
    "support": 3,
    "watch": 2,
    "neutral": 1,
    "oppose": 0,
    "invalid": -1,
}


CommitteeOverallTimeoutSeconds = 90.0
SEED_SOURCE_CAPS: Dict[str, int] = {
    "user_watchlist": 20,
    "daily_screener": 20,
    "limit_up_pool": 10,
    "hot_rank": 8,
    "sector_theme": 6,
    "news_theme_daily": 8,
    "capital_flow_anomaly": 8,
    "margin_financing": 6,
    "block_trade": 6,
    "dragon_tiger": 6,
    "valuation_liquidity": 6,
    "alphasift": 14,
    "sequoia": 12,
    "fallback": 4,
}
SEED_SOURCE_WEIGHTS: Dict[str, int] = {
    "alphasift": 2,
    "sequoia": 2,
}
SEED_SOURCE_ORDER = [
    "user_watchlist",
    "daily_screener",
    "alphasift",
    "sequoia",
    "limit_up_pool",
    "hot_rank",
    "sector_theme",
    "news_theme_daily",
    "capital_flow_anomaly",
    "margin_financing",
    "block_trade",
    "dragon_tiger",
    "valuation_liquidity",
    "fallback",
]
SEED_BUILD_LIMIT = 32
SEED_GATE_INPUT_LIMIT = 20
SEED_GATE_OUTPUT_LIMIT = 12
SEED_GATE_MIN_KEEP = 6
SEED_GATE_TRIGGER_THRESHOLD = 30
LOCAL_HARD_EXCLUSION_MIN_TRADING_DAYS = 60
LOCAL_HARD_EXCLUSION_MIN_AVG_TURNOVER = 10_000_000.0


def _compress_seed_priority_score(raw_score: float) -> float:
    """Keep seed priority sortable without flattening strong local signals at 100."""
    score = max(0.0, _safe_float(raw_score) or 0.0)
    if score <= 95.0:
        return round(score, 2)
    return round(95.0 + 4.8 * (1.0 - math.exp(-(score - 95.0) / 20.0)), 2)


@dataclass
class SeedPoolBuildResult:
    """Deterministic seed-pool assembly output before LLM gate filtering."""

    seeds: List[SeedItem]
    diagnostics: List[Dict[str, Any]] = field(default_factory=list)
    hard_exclusion: Dict[str, Any] = field(default_factory=dict)
    source_quality: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    total_limit: int = 40
    market_regime: Dict[str, Any] = field(default_factory=dict)
    theme_momentum: Dict[str, Any] = field(default_factory=dict)


@dataclass
class SeedGateResult:
    """LLM gate output with deterministic fallback preserved."""

    seeds: List[SeedItem]
    status: str
    diagnostics: List[Dict[str, Any]] = field(default_factory=list)
    decisions: List[Dict[str, Any]] = field(default_factory=list)
    kept_count: int = 0
    rejected_count: int = 0
    error: str = ""


def _safe_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        parsed = float(value)
        return parsed if math.isfinite(parsed) else None
    except Exception:
        return None


def _format_stockapi_date(value: Any) -> str:
    text = str(value or "").strip()
    if re.fullmatch(r"\d{8}", text):
        return f"{text[:4]}-{text[4:6]}-{text[6:8]}"
    return text


def _news_signal_evidence_code(value: Any) -> str:
    text = str(value or "").strip().upper()
    digits = "".join(char for char in text if char.isdigit())
    if 5 <= len(digits) <= 6:
        return digits.zfill(6)
    return text


def _annotate_seed_buckets_with_theme(
    seeds_by_source: Dict[str, List[SeedItem]],
    theme_momentum: Dict[str, Any],
) -> None:
    for bucket in seeds_by_source.values():
        for seed in bucket:
            try:
                apply_theme_profile_to_seed(seed, theme_momentum)
            except Exception as exc:
                logger.debug("theme profile annotation failed for %s: %s", getattr(seed, "code", ""), exc)


def _attach_news_signal_card_evidence(
    seeds_by_source: Dict[str, List[SeedItem]],
    *,
    signal_date: str,
) -> Dict[str, Any]:
    codes = sorted(
        {
            _news_signal_evidence_code(seed.code)
            for bucket in seeds_by_source.values()
            for seed in bucket
            if _news_signal_evidence_code(seed.code)
        }
    )
    if not codes:
        return _source_diagnostic("news_signal_cards", "empty", count=0)

    try:
        from src.services.news_signal_service import NewsSignalService

        evidence_result = NewsSignalService().seed_evidence_for_codes(
            codes,
            signal_date=_format_stockapi_date(signal_date),
        )
        items_by_code = evidence_result.get("items_by_code") if isinstance(evidence_result, dict) else {}
        items_by_code = items_by_code if isinstance(items_by_code, dict) else {}
        attached = 0
        matched_seeds: set[str] = set()

        for source, bucket in list(seeds_by_source.items()):
            enriched_bucket: List[SeedItem] = []
            for seed in bucket:
                code = str(seed.code or "").strip()
                lookup_code = _news_signal_evidence_code(code)
                evidence_items = items_by_code.get(lookup_code) if isinstance(items_by_code.get(lookup_code), list) else []
                if not evidence_items:
                    enriched_bucket.append(seed)
                    continue
                trigger_signals = list(seed.trigger_signals or [])
                existing_card_ids = {
                    str((signal.get("value") or {}).get("card_id") or "")
                    for signal in trigger_signals
                    if isinstance(signal, dict) and isinstance(signal.get("value"), dict)
                }
                for evidence in evidence_items:
                    if not isinstance(evidence, dict):
                        continue
                    card_id = str(evidence.get("card_id") or "").strip()
                    if not card_id or card_id in existing_card_ids:
                        continue
                    trigger_signals.append(
                        _build_signal(
                            dimension="news_event",
                            signal_type="news_signal_card",
                            value=evidence,
                            threshold="matched_existing_seed",
                            deviation=evidence.get("signal_score"),
                            label=str(evidence.get("summary_short") or "持久化新闻信号卡")[:80],
                        )
                    )
                    existing_card_ids.add(card_id)
                    attached += 1
                context_hint = str(seed.context_hint or "").strip()
                note = "持久化新闻信号卡仅作为既有 seed 的补充证据，仍需价格、资金和风险核验。"
                if note not in context_hint:
                    context_hint = f"{context_hint} {note}".strip()
                enriched_bucket.append(
                    seed.model_copy(
                        update={
                            "trigger_signals": trigger_signals,
                            "context_hint": context_hint,
                        }
                    )
                )
                matched_seeds.add(lookup_code)
            seeds_by_source[source] = enriched_bucket

        status = "ok" if attached else "empty"
        return _source_diagnostic(
            "news_signal_cards",
            status,
            count=attached,
            detail={
                "signal_date": _format_stockapi_date(signal_date),
                "requested_codes": len(codes),
                "matched_seed_codes": len(matched_seeds),
                "as_of": evidence_result.get("as_of"),
                "visible_cards": evidence_result.get("visible_cards"),
                "matched_card_ids": sorted({str(item.get("card_id")) for values in items_by_code.values()
                                            for item in values if isinstance(item, dict) and item.get("card_id")}),
                "skipped": evidence_result.get("skipped") if isinstance(evidence_result, dict) else {},
                "mode": "evidence_only_no_direct_seed",
            },
        )
    except Exception as exc:
        logger.warning("news signal seed evidence attachment failed: %s", exc)
        return _source_diagnostic(
            "news_signal_cards",
            "failed",
            count=0,
            error=f"{type(exc).__name__}: {exc}",
            detail={"signal_date": _format_stockapi_date(signal_date)},
        )


def _attach_news_counter_evidence(
    seeds_by_source: Dict[str, List[SeedItem]],
    *,
    signal_date: str,
) -> Dict[str, Any]:
    """Attach read-only negative/positive news sentiment to already-seeded stocks.

    The seed-entry gates (benefit-only, score>=50) are untouched: negative or
    low-score cards never create seeds. This step only reads persisted cards for
    codes that already entered through other sources, so FAC-02 can distinguish
    ``queried_no_match`` from ``unavailable`` without lowering the entry bar.
    """
    codes = sorted(
        {
            _news_signal_evidence_code(seed.code)
            for bucket in seeds_by_source.values()
            for seed in bucket
            if _news_signal_evidence_code(seed.code)
        }
    )
    if not codes:
        return _source_diagnostic("news_counter_evidence", "empty", count=0)

    reference_date = _format_stockapi_date(signal_date)
    try:
        from src.services.news_signal_service import NewsSignalService

        result = NewsSignalService().counter_evidence_for_codes(
            codes,
            signal_date=reference_date,
            lookback_days=7,
        )
        status = str(result.get("status") or "unavailable")
        items_by_code = result.get("items_by_code") if isinstance(result.get("items_by_code"), dict) else {}
        matched_codes: set[str] = set()
        attached = 0

        for bucket in seeds_by_source.values():
            for seed in bucket:
                metrics = seed.extras.get("metrics") if isinstance(seed.extras, dict) else None
                if not isinstance(metrics, dict):
                    metrics = {}
                    seed.extras["metrics"] = metrics
                if status != "ok":
                    metrics["news_sentiment_status"] = "unavailable"
                    metrics["news_sentiment_reason"] = str(result.get("error") or "query_unavailable")
                    continue
                lookup_code = _news_signal_evidence_code(seed.code)
                items = items_by_code.get(lookup_code) or items_by_code.get(str(seed.code or "")) or []
                if not items:
                    # Query succeeded; no persisted card for this code = genuine no match.
                    metrics["news_sentiment_status"] = "queried_no_match"
                    metrics["news_sentiment_as_of"] = reference_date
                    continue
                metrics["news_sentiment_status"] = "ok"
                metrics["negative_score"] = max(float(item.get("negative_score") or 0.0) for item in items)
                metrics["positive_score"] = max(float(item.get("positive_score") or 0.0) for item in items)
                metrics["neutral_score"] = max(float(item.get("neutral_score") or 0.0) for item in items)
                metrics["news_counter_evidence"] = items[:3]
                recent = (result.get("recent_facts") or {}).get(lookup_code)
                if recent:
                    seed.extras["recent_news_facts"] = recent
                metrics["news_sentiment_as_of"] = max(
                    str(item.get("signal_date") or reference_date) for item in items
                )
                matched_codes.add(lookup_code)
                attached += 1

        final_status = "unavailable" if status != "ok" else ("ok" if attached else "queried_no_match")
        return _source_diagnostic(
            "news_counter_evidence",
            final_status,
            count=attached,
            error=str(result.get("error") or ""),
            detail={
                "signal_date": reference_date,
                "lookback_days": result.get("lookback_days", 7),
                "requested_codes": len(codes),
                "matched_seed_codes": len(matched_codes),
                "skipped": result.get("skipped") if isinstance(result, dict) else {},
                "mode": "counter_evidence_only_no_seed",
            },
        )
    except Exception as exc:
        logger.warning("news counter-evidence attachment failed: %s", exc)
        for bucket in seeds_by_source.values():
            for seed in bucket:
                metrics = seed.extras.get("metrics") if isinstance(seed.extras, dict) else None
                if not isinstance(metrics, dict):
                    metrics = {}
                    seed.extras["metrics"] = metrics
                metrics["news_sentiment_status"] = "unavailable"
                metrics["news_sentiment_reason"] = f"{type(exc).__name__}: {exc}"
        return _source_diagnostic(
            "news_counter_evidence",
            "failed",
            count=0,
            error=f"{type(exc).__name__}: {exc}",
            detail={"signal_date": reference_date},
        )


def _attach_knowledge_graph_evidence(
    seeds_by_source: Dict[str, List[SeedItem]],
    graph_evidence: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    evidence = graph_evidence if isinstance(graph_evidence, dict) else {}
    items_by_code = evidence.get("by_code") if isinstance(evidence.get("by_code"), dict) else {}
    attached = 0
    matched_codes: set[str] = set()
    for source, bucket in list(seeds_by_source.items()):
        enriched_bucket: List[SeedItem] = []
        for seed in bucket:
            code = _news_signal_evidence_code(seed.code)
            items = items_by_code.get(code) if isinstance(items_by_code.get(code), list) else []
            if not items:
                enriched_bucket.append(seed)
                continue
            trigger_signals = list(seed.trigger_signals or [])
            trigger_signals.append(
                _build_signal(
                    dimension="knowledge_graph",
                    signal_type="knowledge_graph_evidence",
                    value={
                        "source": evidence.get("source"),
                        "degraded": bool(evidence.get("degraded", False)),
                        "fallback_reason": evidence.get("fallback_reason"),
                        "items": items[:3],
                        "guardrails": evidence.get("guardrails") or [],
                    },
                    threshold="required_context_only",
                    deviation=len(items[:3]),
                    label="历史分析与关联事件证据",
                )
            )
            enriched_bucket.append(seed.model_copy(update={"trigger_signals": trigger_signals}))
            attached += len(items[:3])
            matched_codes.add(code)
        seeds_by_source[source] = enriched_bucket
    return _source_diagnostic(
        "knowledge_graph",
        "ok" if attached else str(evidence.get("status") or "empty"),
        count=attached,
        error=str(evidence.get("error") or ""),
        detail={
            "graph_source": evidence.get("source"),
            "degraded": bool(evidence.get("degraded", False)),
            "matched_seed_codes": len(matched_codes),
            "required": bool(evidence.get("required", True)),
        },
    )


def _seed_pool_summary(seeds: Sequence[SeedItem], *, total_limit: int) -> Dict[str, Any]:
    source_counts: Dict[str, int] = {}
    preview: List[Dict[str, Any]] = []
    dimension_counts: Dict[str, int] = {}
    theme_regime_counts: Dict[str, int] = {}
    stock_role_counts: Dict[str, int] = {}
    for seed in seeds:
        source_counts[seed.source] = source_counts.get(seed.source, 0) + 1
        theme_profile = (
            seed.theme_profile
            if isinstance(getattr(seed, "theme_profile", None), dict)
            else (seed.extras.get("theme_profile") if isinstance(seed.extras, dict) else None)
        )
        if isinstance(theme_profile, dict):
            theme_regime = str(theme_profile.get("theme_regime") or "").strip()
            stock_role = str(theme_profile.get("stock_role") or "").strip()
            if theme_regime:
                theme_regime_counts[theme_regime] = theme_regime_counts.get(theme_regime, 0) + 1
            if stock_role:
                stock_role_counts[stock_role] = stock_role_counts.get(stock_role, 0) + 1
        for signal in seed.trigger_signals or []:
            if not isinstance(signal, dict):
                continue
            dimension = str(signal.get("dimension") or "").strip()
            if dimension:
                dimension_counts[dimension] = dimension_counts.get(dimension, 0) + 1
        if len(preview) < 20:
            preview.append(
                {
                    "code": seed.code,
                    "name": seed.name,
                    "source": seed.source,
                    "hint": seed.hint,
                    "priority_score": seed.priority_score,
                    "freshness": seed.freshness,
                    "trigger_signals": seed.trigger_signals[:4],
                    "theme_profile": theme_profile if isinstance(theme_profile, dict) else None,
                }
            )
    return {
        "seed_count": len(seeds),
        "seed_sources": source_counts,
        "signal_dimensions": dimension_counts,
        "theme_regime_counts": theme_regime_counts,
        "stock_role_counts": stock_role_counts,
        "total_limit": total_limit,
        "preview": preview,
    }


def _compact_desk_packet_for_trace(packet: ExpertPacketV2) -> Dict[str, Any]:
    """Serialize one thesis-desk packet for trace/UI inspection."""

    try:
        payload = packet.model_dump(mode="json")
    except Exception:
        payload = {
            "expert": getattr(packet, "expert", ""),
            "dimension": getattr(packet, "dimension", ""),
            "status": getattr(packet, "status", "unknown"),
            "candidates": [],
            "rejected": [],
            "diagnostics": [],
            "errors": [],
        }
    payload["candidate_count"] = len(payload.get("candidates") or [])
    payload["rejected_count"] = len(payload.get("rejected") or [])
    return payload


def _first_diag_code(diagnostics: Sequence[Dict[str, Any]]) -> str:
    for item in diagnostics or []:
        if not isinstance(item, dict):
            continue
        for key in ("code", "stock_code", "symbol", "expected_code"):
            value = str(item.get(key) or "").strip()
            if value:
                return value
    return ""


def _packet_reason(packet: Dict[str, Any], *, fallback: str) -> str:
    for error in packet.get("errors") or []:
        text = str(error or "").strip()
        if text:
            return text
    for diag in packet.get("diagnostics") or []:
        if not isinstance(diag, dict):
            continue
        parts = [
            str(diag.get(key) or "").strip()
            for key in ("reason", "error", "note", "source", "status")
            if str(diag.get(key) or "").strip()
        ]
        if parts:
            return " · ".join(parts)
    return fallback


def _build_negative_conclusion_reasons(
    *,
    rows: Sequence[FeatureRow],
    desk_packets: Sequence[ExpertPacketV2],
    final_candidates: Optional[Sequence[AggregatedCandidate]] = None,
) -> List[Dict[str, Any]]:
    """Explain trace-negative outcomes instead of only recording the outcome.

    The list is intentionally trace-facing: it says why a seed did not become a
    final candidate, why a desk did not produce a row, and why a desk packet
    timed out or failed.
    """

    row_by_code = {str(row.code): row for row in rows or [] if str(row.code or "").strip()}
    final_codes = {
        str(candidate.code)
        for candidate in (final_candidates or [])
        if str(getattr(candidate, "code", "") or "").strip()
    }
    reasons_by_key: Dict[Tuple[str, str, str], Dict[str, Any]] = {}

    def _add(
        *,
        code: str,
        name: str = "",
        desk: str = "",
        conclusion: str,
        reason: str,
        status: str = "",
        stage: str = "thesis_desk_committee",
        evidence: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        code_text = str(code or "").strip()
        if not code_text:
            return
        reason_text = str(reason or "").strip()
        if not reason_text:
            reason_text = "未记录具体原因。"
        key = (code_text, str(desk or ""), str(conclusion or ""))
        row = row_by_code.get(code_text)
        reasons_by_key[key] = {
            "code": code_text,
            "name": name or (row.name if row is not None else ""),
            "desk": desk,
            "stage": stage,
            "status": status,
            "conclusion": conclusion,
            "reason": reason_text,
            "evidence": evidence or [],
        }

    for packet_model in desk_packets or []:
        packet = _compact_desk_packet_for_trace(packet_model)
        desk = str(packet.get("expert") or packet.get("desk") or "unknown")
        packet_status = str(packet.get("status") or "unknown")
        packet_errors = [str(item) for item in (packet.get("errors") or []) if str(item)]
        if packet_status in {"failed", "timeout", "unavailable"}:
            packet_reason = _packet_reason(packet, fallback=f"{desk} 未返回可用席位结论。")
            _add(
                code=_first_diag_code(packet.get("diagnostics") or []) or "__committee__",
                desk=desk,
                conclusion="desk_packet_failed",
                status=packet_status,
                reason=packet_reason,
                evidence=packet.get("diagnostics") or [],
            )

        for diag in packet.get("diagnostics") or []:
            if not isinstance(diag, dict):
                continue
            if str(diag.get("source") or "") != "desk_filter_excluded_seed":
                continue
            code = str(diag.get("code") or "").strip()
            _add(
                code=code,
                desk=desk,
                conclusion="not_entered_desk",
                status=str(diag.get("status") or "not_in_scope"),
                reason=str(diag.get("reason") or "").strip()
                or f"{desk} 过滤后未进入本席位评估范围。",
                evidence=[diag],
            )

        for row in packet.get("rejected") or []:
            if not isinstance(row, dict):
                continue
            code = str(row.get("code") or row.get("stock_code") or "").strip()
            _add(
                code=code,
                name=str(row.get("name") or ""),
                desk=desk,
                conclusion="rejected_by_desk",
                status=packet_status,
                reason=str(row.get("reason") or row.get("summary") or row.get("reject_reason") or "").strip()
                or f"{desk} 明确拒绝但未写 reason。",
                evidence=row.get("evidence") if isinstance(row.get("evidence"), list) else [],
            )

        for seed_packet in packet.get("per_seed_packets") or []:
            if not isinstance(seed_packet, dict):
                continue
            nested_codes = {
                str(item.get("code") or item.get("stock_code") or "").strip()
                for bucket in ("candidates", "rejected")
                for item in (seed_packet.get(bucket) or [])
                if isinstance(item, dict)
            }
            code = _first_diag_code(seed_packet.get("diagnostics") or [])
            if not code:
                code = next((item for item in nested_codes if item), "")
            if not code:
                continue
            seed_status = str(seed_packet.get("status") or packet_status or "unknown")
            if seed_status in {"timeout", "failed", "unavailable"}:
                _add(
                    code=code,
                    desk=desk,
                    conclusion="desk_seed_no_structured_output",
                    status=seed_status,
                    reason=_packet_reason(
                        seed_packet,
                        fallback=f"{desk} 对 {code} 未产出 candidates/rejected 结构化结论。",
                    ),
                    evidence=seed_packet.get("diagnostics") or [],
                )
            elif seed_status == "empty" and code not in nested_codes:
                _add(
                    code=code,
                    desk=desk,
                    conclusion="desk_seed_empty",
                    status=seed_status,
                    reason=f"{desk} 对 {code} 运行完成，但没有输出候选或拒绝明细。",
                    evidence=seed_packet.get("diagnostics") or [],
                )
            if seed_status in {"timeout", "failed", "unavailable"} and packet_errors:
                _add(
                    code=code,
                    desk=desk,
                    conclusion="desk_seed_error",
                    status=seed_status,
                    reason=packet_errors[0],
                    evidence=seed_packet.get("diagnostics") or [],
                )

    for code, row in row_by_code.items():
        if final_codes and code in final_codes:
            continue
        existing = [item for item in reasons_by_key.values() if item.get("code") == code]
        if existing:
            reason = "；".join(str(item.get("reason") or "") for item in existing[:3] if item.get("reason"))
        else:
            sources = ", ".join(row.recall_sources or []) or "unknown"
            reason = f"召回层进入种子池但四席位未给出支持票，recall_sources={sources}。"
        _add(
            code=code,
            name=row.name,
            conclusion="not_promoted_to_final_candidates",
            status="not_selected",
            reason=reason,
        )

    return list(reasons_by_key.values())


def _coerce_llm_callable(llm_adapter: Any) -> LLMCallable:
    """Wrap ``llm_adapter`` into the ``LLMCallable`` signature.

    Accepts either:
    - a callable already matching ``(messages, tool_decls) -> LLMTurn``; or
    - an object with ``.chat(messages, tools=...)`` returning either an
      ``LLMTurn`` or an OpenAI-style ``{"tool_calls": [...], "content": "..."}``
      mapping.
    """

    if callable(llm_adapter):
        # Best-effort: assume the caller already supplied the right shape.
        return llm_adapter  # type: ignore[return-value]

    chat = getattr(llm_adapter, "chat", None)
    if not callable(chat):
        raise TypeError(
            "llm_adapter must be callable or expose a .chat(messages, tools=...) method"
        )

    def _call(
        messages: List[Dict[str, Any]],
        tool_decls: List[Dict[str, Any]],
        **kwargs: Any,
    ) -> LLMTurn:
        raw = chat(messages, tools=tool_decls, **kwargs)
        if isinstance(raw, LLMTurn):
            return raw
        if isinstance(raw, dict):
            tool_calls_raw = raw.get("tool_calls") or []
            tool_calls: List[LLMToolCall] = []
            for tc in tool_calls_raw:
                if not isinstance(tc, dict):
                    continue
                fn = tc.get("function") if isinstance(tc.get("function"), dict) else tc
                tool_calls.append(
                    LLMToolCall(
                        name=str(fn.get("name") or ""),
                        arguments=dict(fn.get("arguments") or {}),
                        call_id=str(tc.get("id") or ""),
                    )
                )
            return LLMTurn(
                tool_calls=tool_calls,
                text=str(raw.get("content") or ""),
                finish_reason=str(raw.get("finish_reason") or ""),
            )
        return LLMTurn(tool_calls=[], text=str(raw))

    return _call


def _market_regime_key(regime: Any) -> str:
    """Normalize a MarketRegime payload into the enum key used by allocation."""
    if isinstance(regime, dict):
        value = regime.get("regime") or regime.get("market_regime") or regime.get("name")
    else:
        value = regime
    key = str(value or "unknown").strip().lower()
    return key or "unknown"


def _to_seed_items(seed_symbols: Sequence[str], market: str) -> List[SeedItem]:
    items: List[SeedItem] = []
    for symbol in seed_symbols or []:
        code = str(symbol or "").strip()
        if not code:
            continue
        items.append(
            SeedItem(
                code=code,
                name=code,
                market=market,
                source="user_watchlist",
                hint="用户输入/关注列表",
                trigger_signals=[
                    {
                        "dimension": "user",
                        "signal_type": "user_watchlist",
                        "value": 1,
                        "threshold": 1,
                        "deviation": 0,
                    }
                ],
                priority_score=100.0,
                freshness="request",
                context_hint="用户显式关注，必须保留给下游专家核验。",
            )
        )
    return items


def _safe_tool_call(tool_registry: Any, name: str, **kwargs: Any) -> Dict[str, Any]:
    """Execute a tool by name from ToolRegistry or dict, swallowing all errors."""
    try:
        execute_fn = getattr(tool_registry, "execute", None)
        if callable(execute_fn):
            result = execute_fn(name, **kwargs)
            return result if isinstance(result, dict) else {}
        if isinstance(tool_registry, dict):
            fn = tool_registry.get(name)
            if callable(fn):
                result = fn(**kwargs)
                return result if isinstance(result, dict) else {}
    except Exception as exc:
        logger.debug("_safe_tool_call %s failed: %s", name, exc)
    return {}


_HARD_SEED_TOOL_FAILURE_STATUSES = {"failed", "timeout", "not_supported", "unavailable"}


def _previous_weekday_ymds(seed_ymd: str, lookback: int = 5) -> List[str]:
    """Return ``YYYYMMDD`` weekdays before *seed_ymd*, newest first."""
    text = re.sub(r"\D", "", str(seed_ymd or ""))
    if len(text) != 8:
        return []
    try:
        cursor = datetime.strptime(text, "%Y%m%d").date() - timedelta(days=1)
    except ValueError:
        return []
    out: List[str] = []
    for _ in range(max(1, lookback)):
        while cursor.weekday() >= 5:
            cursor -= timedelta(days=1)
        out.append(cursor.strftime("%Y%m%d"))
        cursor -= timedelta(days=1)
    return out


def _safe_tool_call_with_recent_trade_date(
    tool_registry: Any,
    name: str,
    *,
    trade_date: str = "",
    lookback: int = 5,
    **kwargs: Any,
) -> Dict[str, Any]:
    """Call a seed tool and retry previous weekdays when the day has no rows.

    Tushare feeds behind the seed pool (moneyflow_dc / margin_detail /
    block_trade / top_list / limit_list_d / daily_basic) publish with a lag, so
    an after-close run may request a trading day whose rows are not available
    yet. Rather than reporting the source as ``empty``, retry the previous
    weekdays until one returns rows. The returned payload keeps the actual day
    in ``trade_date`` and records skipped days in ``trade_date_backoff``.

    Non-empty payloads and hard failures are returned unchanged without extra
    calls, so genuine errors stay visible instead of being masked by retries.
    """
    result = _safe_tool_call(tool_registry, name, trade_date=trade_date, **kwargs)
    if not trade_date or _extract_payload_items(result):
        return result
    status = str(result.get("status") or "").lower()
    if status in _HARD_SEED_TOOL_FAILURE_STATUSES:
        return result

    skipped: List[str] = []
    for candidate in _previous_weekday_ymds(trade_date, lookback):
        retry = _safe_tool_call(tool_registry, name, trade_date=candidate, **kwargs)
        retry_status = str(retry.get("status") or "").lower()
        if retry_status in _HARD_SEED_TOOL_FAILURE_STATUSES:
            skipped.append(candidate)
            break
        if _extract_payload_items(retry):
            payload = dict(retry)
            payload["trade_date"] = candidate
            payload["trade_date_backoff"] = [*skipped, candidate]
            return payload
        skipped.append(candidate)

    payload = dict(result)
    if skipped:
        payload["trade_date_backoff"] = skipped
    return payload


def _build_signal(
    *,
    dimension: str,
    signal_type: str,
    value: Any,
    threshold: Any = None,
    deviation: Any = None,
    label: str = "",
) -> Dict[str, Any]:
    signal: Dict[str, Any] = {
        "dimension": dimension,
        "signal_type": signal_type,
        "value": value,
    }
    if threshold is not None:
        signal["threshold"] = threshold
    if deviation is not None:
        signal["deviation"] = deviation
    if label:
        signal["label"] = label
    return signal


def _source_diagnostic(
    source: str,
    status: str,
    *,
    count: int = 0,
    error: str = "",
    detail: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {"source": source, "status": status, "count": count}
    if error:
        payload["error"] = error
    if detail:
        payload.update(detail)
    return payload


def _source_quality(status: str, *, freshness: str = "unknown", error: str = "") -> Dict[str, Any]:
    ok = status in {"ok", "partial", "empty"}
    quality = {
        "status": status,
        "freshness": freshness,
        "available": ok,
    }
    if error:
        quality["error"] = error
    return quality


def _strategy_trunk_health_diagnostic(
    seeds_by_source: Dict[str, List[SeedItem]],
    source_quality: Dict[str, Dict[str, Any]],
) -> Dict[str, Any]:
    source_payload: Dict[str, Dict[str, Any]] = {}
    usable_count = 0
    total_count = 0
    for source in ("alphasift", "sequoia"):
        count = len(seeds_by_source.get(source) or [])
        status = str((source_quality.get(source) or {}).get("status") or "missing").lower()
        usable = count > 0 and status not in {"failed", "missing", "timeout", "error", "unavailable"}
        source_payload[source] = {
            "status": status,
            "count": count,
            "usable": usable,
        }
        total_count += count
        if usable:
            usable_count += 1

    if usable_count == 2:
        status = "ok"
        error = ""
    elif usable_count == 1:
        status = "partial"
        error = "Only one strategy trunk source produced candidates."
    else:
        status = "failed"
        error = "AlphaSift and Sequoia produced no usable strategy candidates."

    return _source_diagnostic(
        "strategy_trunk_health",
        status,
        count=total_count,
        error=error,
        detail={
            "hard_strategy_trunk_missing": usable_count == 0,
            "strategy_trunk_sources": source_payload,
        },
    )


def _seed_from_candidate(
    cand: Dict[str, Any],
    *,
    market: str,
    source: str,
    fallback_hint: str,
    default_dimension: str,
    default_signal_type: str,
    freshness: str = "latest_local",
) -> Optional[SeedItem]:
    code = str(cand.get("code") or cand.get("symbol") or "").strip()
    if not code:
        return None
    metrics = cand.get("metrics") if isinstance(cand.get("metrics"), dict) else {}
    dimensions = cand.get("reason_dimensions") if isinstance(cand.get("reason_dimensions"), list) else []
    trigger_signals: List[Dict[str, Any]] = []
    for dimension_item in dimensions[:4]:
        if not isinstance(dimension_item, dict):
            continue
        dimension = str(dimension_item.get("dimension") or default_dimension).strip() or default_dimension
        trigger_signals.append(
            _build_signal(
                dimension=dimension,
                signal_type=default_signal_type,
                value=dimension_item.get("detail") or cand.get("reason") or fallback_hint,
                label=str(dimension_item.get("label") or ""),
            )
        )
    if not trigger_signals:
        trigger_signals.append(
            _build_signal(
                dimension=default_dimension,
                signal_type=default_signal_type,
                value=cand.get("reason") or fallback_hint,
                threshold=cand.get("matched_strategies") or cand.get("strategy_tags") or None,
            )
        )
    priority = _safe_float(cand.get("signal_score")) or _safe_float(cand.get("score")) or 50.0
    latest_date = str(cand.get("latest_date") or cand.get("updated_at") or "").strip()
    return SeedItem(
        code=code,
        name=str(cand.get("name") or code),
        market=market,
        source=source,  # type: ignore[arg-type]
        hint=str(cand.get("reason") or fallback_hint)[:240],
        trigger_signals=trigger_signals,
        priority_score=round(float(priority), 2),
        freshness=latest_date or freshness,
        context_hint=str(cand.get("ranking_hints") or cand.get("reason") or fallback_hint)[:240],
        extras={
            "metrics": metrics,
            "matched_strategies": cand.get("matched_strategies") or [],
            "strategy_tags": cand.get("strategy_tags") or [],
            "raw_source": cand.get("source") or source,
        },
    )


def _dedupe_by_code(seeds: Sequence[SeedItem]) -> List[SeedItem]:
    by_code: Dict[str, SeedItem] = {}
    for seed in seeds:
        code = str(seed.code or "").strip()
        if not code:
            continue
        if code not in by_code:
            by_code[code] = seed
            continue
        current = by_code[code]
        current_sources = list(current.extras.get("recall_sources") or [current.source])
        if seed.source not in current_sources:
            current_sources.append(seed.source)
        merged_signals = [*(current.trigger_signals or []), *(seed.trigger_signals or [])]
        current.trigger_signals = merged_signals[:12]
        current.priority_score = round(max(current.priority_score, seed.priority_score) + 3.0, 2)
        current.extras["recall_sources"] = current_sources
        current.extras.setdefault("merged_hints", [])
        current.extras["merged_hints"] = [*current.extras["merged_hints"], seed.hint][:6]
        if len(set(sig.get("dimension") for sig in merged_signals if isinstance(sig, dict))) >= 2:
            current.priority_score = round(current.priority_score + 2.0, 2)
    return list(by_code.values())


def _capital_flow_seed_from_item(
    item: Dict[str, Any],
    *,
    market: str,
    api_label: str,
    rank: int,
    freshness: str,
) -> Optional[SeedItem]:
    code = str(item.get("code") or "").strip()
    if not code:
        return None
    net_inflow = _safe_float(item.get("net_inflow"))
    net_5d = _safe_float(item.get("net_5d_inflow"))
    large = _safe_float(item.get("large_net_inflow") or item.get("extra_large_net_inflow"))
    change_pct = _safe_float(item.get("pct_change") or item.get("change_ratio"))
    if all(value is None for value in (net_inflow, net_5d, large)):
        return None
    strongest = max(abs(value or 0.0) for value in (net_inflow, net_5d, large))
    if strongest < 20_000_000:
        return None
    direction = "净流入" if (net_inflow or 0.0) >= 0 else "净流出"
    signals = [
        _build_signal(
            dimension="capital",
            signal_type=f"{api_label}_main_net_inflow",
            value=round(net_inflow or 0.0, 2),
            threshold=20_000_000,
            deviation=round((net_inflow or 0.0) / 100_000_000, 3),
            label=f"主力资金{direction}",
        )
    ]
    if net_5d is not None:
        signals.append(
            _build_signal(
                dimension="capital",
                signal_type=f"{api_label}_5d_net_inflow",
                value=round(net_5d, 2),
                threshold=20_000_000,
                deviation=round(net_5d / 100_000_000, 3),
                label="5日资金变化",
            )
        )
    score = 64.0 + min(16.0, strongest / 100_000_000 * 3.0) + max(0.0, 8.0 - rank * 0.4)
    if change_pct is not None:
        score += min(8.0, abs(change_pct) * 0.8)
    return SeedItem(
        code=code,
        name=str(item.get("name") or code),
        market=market,
        source="capital_flow_anomaly",
        hint=f"{api_label} {direction}，rank={rank}",
        trigger_signals=signals,
        priority_score=round(min(100.0, score), 2),
        freshness=freshness,
        context_hint="资金面异常榜单补充来源，只代表资金变化显著，后续需核验价格结构和持续性。",
        extras={
            "metrics": {
                "rank": rank,
                "api_label": api_label,
                "net_inflow": net_inflow,
                "net_5d_inflow": net_5d,
                "large_net_inflow": large,
                "pct_change": change_pct,
            }
        },
    )


def _margin_financing_seed_from_item(
    item: Dict[str, Any],
    *,
    market: str,
    rank: int,
    freshness: str,
) -> Optional[SeedItem]:
    code = str(item.get("code") or _ts_code_to_symbol(item.get("ts_code")) or "").strip()
    if not code:
        return None
    financing_buy = _safe_float(item.get("financing_buy") or item.get("rzmre"))
    financing_balance = _safe_float(item.get("financing_balance") or item.get("rzye"))
    margin_balance = _safe_float(item.get("margin_balance") or item.get("rzrqye"))
    if financing_buy is None and financing_balance is None and margin_balance is None:
        return None
    if (financing_buy or 0.0) < 30_000_000 and (financing_balance or 0.0) < 300_000_000:
        return None
    signals = [
        _build_signal(
            dimension="capital",
            signal_type="margin_financing_buy",
            value=round(financing_buy or 0.0, 2),
            threshold=30_000_000,
            deviation=round((financing_buy or 0.0) / 100_000_000, 3),
            label="融资买入活跃",
        )
    ]
    if financing_balance is not None:
        signals.append(
            _build_signal(
                dimension="risk",
                signal_type="margin_financing_balance",
                value=round(financing_balance, 2),
                threshold=300_000_000,
                deviation=round(financing_balance / 100_000_000, 3),
                label="融资余额规模",
            )
        )
    score = 60.0 + min(18.0, (financing_buy or 0.0) / 100_000_000 * 5.0)
    score += min(8.0, (financing_balance or 0.0) / 1_000_000_000 * 2.0)
    score += max(0.0, 6.0 - rank * 0.3)
    return SeedItem(
        code=code,
        name=str(item.get("name") or code),
        market=market,
        source="margin_financing",
        hint=f"融资买入={round((financing_buy or 0.0) / 100_000_000, 2)}亿",
        trigger_signals=signals,
        priority_score=round(min(100.0, score), 2),
        freshness=freshness,
        context_hint="融资融券明细种子源，代表杠杆资金活跃；融资余额过高也可能是去杠杆风险。",
        extras={
            "metrics": {
                "rank": rank,
                "financing_buy": financing_buy,
                "financing_balance": financing_balance,
                "short_balance": _safe_float(item.get("short_balance") or item.get("rqye")),
                "margin_balance": margin_balance,
            }
        },
    )


def _block_trade_seed_from_item(
    item: Dict[str, Any],
    *,
    market: str,
    rank: int,
    freshness: str,
) -> Optional[SeedItem]:
    code = str(item.get("code") or _ts_code_to_symbol(item.get("ts_code")) or "").strip()
    if not code:
        return None
    amount = _safe_float(item.get("amount"))
    price = _safe_float(item.get("price"))
    if amount is None or amount < 30_000_000:
        return None
    buyer = str(item.get("buyer") or "").strip()
    seller = str(item.get("seller") or "").strip()
    signals = [
        _build_signal(
            dimension="capital",
            signal_type="block_trade_amount",
            value=round(amount, 2),
            threshold=30_000_000,
            deviation=round(amount / 100_000_000, 3),
            label="大宗交易放量",
        )
    ]
    score = 58.0 + min(18.0, amount / 100_000_000 * 4.0) + max(0.0, 6.0 - rank * 0.35)
    if buyer and seller and buyer != seller:
        score += 3.0
    return SeedItem(
        code=code,
        name=str(item.get("name") or code),
        market=market,
        source="block_trade",
        hint=f"大宗交易额={round(amount / 100_000_000, 2)}亿",
        trigger_signals=signals,
        priority_score=round(min(100.0, score), 2),
        freshness=freshness,
        context_hint="大宗交易种子源，可能代表机构换手、股东减持或接盘意愿；必须结合折溢价和后续走势判断方向。",
        extras={
            "metrics": {
                "rank": rank,
                "amount": amount,
                "price": price,
                "volume": _safe_float(item.get("volume") or item.get("vol")),
                "buyer": buyer,
                "seller": seller,
            }
        },
    )


def _dragon_tiger_seed_from_item(
    item: Dict[str, Any],
    *,
    market: str,
    rank: int,
    freshness: str,
) -> Optional[SeedItem]:
    code = str(item.get("code") or "").strip()
    if not code:
        return None
    amount = _safe_float(item.get("amount") or item.get("dragon_tiger_amount"))
    net_inflow = _safe_float(item.get("net_inflow"))
    turnover_rate = _safe_float(item.get("turnover_rate") or item.get("turnover_ratio"))
    if amount is None and net_inflow is None and turnover_rate is None:
        return None
    if amount is not None and amount < 20_000_000 and abs(net_inflow or 0.0) < 10_000_000:
        return None
    reason = str(item.get("reason") or "龙虎榜上榜").strip()
    signals = [
        _build_signal(
            dimension="attention",
            signal_type="dragon_tiger_listed",
            value=reason,
            threshold="listed",
            deviation=round((net_inflow or 0.0) / 100_000_000, 3) if net_inflow is not None else None,
            label="龙虎榜上榜",
        )
    ]
    if turnover_rate is not None:
        signals.append(
            _build_signal(
                dimension="capital",
                signal_type="dragon_tiger_turnover",
                value=round(turnover_rate, 2),
                threshold=5.0,
                deviation=round(turnover_rate - 5.0, 2),
                label="龙虎榜换手",
            )
        )
    score = 66.0 + max(0.0, 8.0 - rank * 0.5)
    if net_inflow is not None:
        score += min(12.0, abs(net_inflow) / 100_000_000 * 4.0)
    if turnover_rate is not None:
        score += min(8.0, turnover_rate * 0.4)
    return SeedItem(
        code=code,
        name=str(item.get("name") or code),
        market=market,
        source="dragon_tiger",
        hint=f"龙虎榜：{reason[:80]}",
        trigger_signals=signals,
        priority_score=round(min(100.0, score), 2),
        freshness=freshness,
        context_hint="龙虎榜只代表市场关注和交易异动，后续必须区分机构买入、游资博弈和出货风险。",
        extras={
            "metrics": {
                "rank": rank,
                "amount": amount,
                "net_inflow": net_inflow,
                "turnover_rate": turnover_rate,
                "reason": reason,
            }
        },
    )


def _valuation_liquidity_seed_from_item(
    item: Dict[str, Any],
    *,
    market: str,
    rank: int,
    freshness: str,
) -> Optional[SeedItem]:
    code = str(item.get("code") or _ts_code_to_symbol(item.get("ts_code")) or "").strip()
    if not code:
        return None
    turnover_rate = _safe_float(item.get("turnover_rate"))
    volume_ratio = _safe_float(item.get("volume_ratio"))
    pe = _safe_float(item.get("pe_ttm") or item.get("pe"))
    pb = _safe_float(item.get("pb"))
    circ_mv = _safe_float(item.get("circ_mv"))
    signals: List[Dict[str, Any]] = []
    if volume_ratio is not None and volume_ratio >= 1.8:
        signals.append(
            _build_signal(
                dimension="capital",
                signal_type="daily_basic_volume_ratio",
                value=round(volume_ratio, 2),
                threshold=1.8,
                deviation=round(volume_ratio - 1.8, 2),
                label="量比异常",
            )
        )
    if turnover_rate is not None and turnover_rate >= 5.0:
        signals.append(
            _build_signal(
                dimension="capital",
                signal_type="daily_basic_turnover_rate",
                value=round(turnover_rate, 2),
                threshold=5.0,
                deviation=round(turnover_rate - 5.0, 2),
                label="换手率异常",
            )
        )
    if pe is not None and pb is not None and 0 < pe <= 35 and 0 < pb <= 4 and turnover_rate is not None and turnover_rate >= 1.0:
        signals.append(
            _build_signal(
                dimension="fundamental",
                signal_type="valuation_liquidity_balance",
                value={"pe": pe, "pb": pb, "turnover_rate": turnover_rate},
                threshold={"pe": "<=35", "pb": "<=4", "turnover_rate": ">=1"},
                label="估值/流动性平衡",
            )
        )
    if not signals:
        return None
    score = 58.0 + max(0.0, 8.0 - rank * 0.15)
    if volume_ratio is not None:
        score += min(12.0, max(0.0, volume_ratio - 1.0) * 3.0)
    if turnover_rate is not None:
        score += min(10.0, turnover_rate * 0.7)
    if pe is not None and 0 < pe <= 35:
        score += max(0.0, min(8.0, (35 - pe) * 0.2))
    return SeedItem(
        code=code,
        name=str(item.get("name") or code),
        market=market,
        source="valuation_liquidity",
        hint="；".join(str(signal.get("label") or signal.get("signal_type")) for signal in signals[:3]),
        trigger_signals=signals,
        priority_score=round(min(100.0, score), 2),
        freshness=freshness,
        context_hint="daily_basic 日度估值/流动性补充来源，用于发现量比、换手或估值流动性同时改善的样本。",
        extras={
            "metrics": {
                "rank": rank,
                "turnover_rate": turnover_rate,
                "volume_ratio": volume_ratio,
                "pe": pe,
                "pb": pb,
                "circ_mv": circ_mv,
            }
        },
    )


def _ts_code_to_symbol(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    return text.split(".")[0].strip()


def _sector_theme_seed_from_item(
    item: Dict[str, Any],
    *,
    market: str,
    rank: int,
    freshness: str,
    source_label: str,
) -> Optional[SeedItem]:
    code = str(item.get("code") or _ts_code_to_symbol(item.get("ts_code")) or "").strip()
    name = str(item.get("name") or code).strip()
    bk_code = str(item.get("bk_code") or item.get("bkCode") or "").strip()
    bk_name = str(item.get("bk_name") or item.get("bkName") or item.get("plate_name") or "").strip()
    if not code and not bk_code:
        return None
    net_inflow = _safe_float(item.get("net_inflow") or item.get("main_net_inflow"))
    strength = _safe_float(item.get("strength"))
    inflow_days = _safe_float(item.get("inflow_days"))
    change_pct = _safe_float(item.get("change_ratio") or item.get("return_pct"))
    signals = [
        _build_signal(
            dimension="sector_theme",
            signal_type=source_label,
            value=bk_name or bk_code or "sector_theme",
            threshold="hot_sector",
            deviation=rank,
            label="热点板块/主题",
        )
    ]
    if net_inflow is not None:
        signals.append(
            _build_signal(
                dimension="capital",
                signal_type=f"{source_label}_net_inflow",
                value=round(net_inflow, 2),
                threshold=0,
                deviation=round(net_inflow / 100_000_000, 3),
                label="板块/龙头资金净流入",
            )
        )
    score = 64.0 + max(0.0, 8.0 - rank * 0.4)
    if strength is not None:
        score += min(14.0, max(0.0, strength) * 0.12)
    if net_inflow is not None:
        score += min(10.0, max(0.0, net_inflow) / 100_000_000 * 0.8)
    if change_pct is not None:
        score += min(6.0, max(0.0, change_pct) * 0.6)
    if code:
        hint = f"{bk_name or bk_code} 龙头股，rank={rank}"
        context_hint = "StockAPI 热点板块龙头股种子源，用于补充 sector_theme 直接个股候选。"
    else:
        code = f"SECTOR:{bk_code or bk_name}"
        name = bk_name or bk_code
        hint = f"热点板块 {name}，rank={rank}"
        context_hint = "StockAPI 热点板块种子源，只代表板块强度；后续需要从龙头股或成分股展开到个股。"
    return SeedItem(
        code=code,
        name=name or code,
        market=market,
        source="sector_theme",
        hint=hint,
        trigger_signals=signals,
        priority_score=round(min(100.0, score), 2),
        freshness=freshness,
        context_hint=context_hint,
        extras={
            "metrics": {
                "rank": rank,
                "bk_code": bk_code,
                "bk_name": bk_name,
                "net_inflow": net_inflow,
                "strength": strength,
                "inflow_days": inflow_days,
                "change_ratio": change_pct,
                "source_label": source_label,
            }
        },
    )


def _stockapi_event_seed_from_item(
    item: Dict[str, Any],
    *,
    market: str,
    rank: int,
    freshness: str,
    source: str,
) -> Optional[SeedItem]:
    code = str(item.get("code") or "").strip()
    if not code:
        return None
    event_name = str(item.get("event_name") or item.get("typeName") or "异动").strip()
    info = str(item.get("info") or "").strip()
    event_type = str(item.get("event_type") or item.get("type") or "").strip()
    if not event_name and not info:
        return None
    signal_type = "stockapi_news_momentum" if source == "news_momentum" else "stockapi_event_impact"
    score = 62.0 + max(0.0, 8.0 - rank * 0.08)
    if "封涨停" in event_name or "涨停" in event_name:
        score += 10.0
    elif "火箭" in event_name or "大笔买入" in event_name:
        score += 7.0
    elif "新高" in event_name:
        score += 5.0
    return SeedItem(
        code=code,
        name=str(item.get("name") or code),
        market=market,
        source=source,
        hint=f"{event_name} {info}".strip(),
        trigger_signals=[
            _build_signal(
                dimension="news_event",
                signal_type=signal_type,
                value={"event_type": event_type, "event_name": event_name, "info": info},
                threshold="intraday_change",
                deviation=rank,
                label=event_name or "异动事件",
            )
        ],
        priority_score=round(min(100.0, score), 2),
        freshness=freshness,
        context_hint="StockAPI 全量异动历史种子源，只代表盘中事件/消息动量，后续必须核验价格结构、资金和风险。",
        extras={
            "metrics": {
                "rank": rank,
                "event_type": event_type,
                "event_name": event_name,
                "info": info,
                "time": item.get("time"),
            }
        },
    )


def _news_theme_daily_seed_from_item(
    item: Dict[str, Any],
    *,
    market: str,
    rank: int,
    freshness: str,
    theme: Dict[str, Any],
    article: Dict[str, Any],
) -> Optional[SeedItem]:
    code = str(item.get("code") or "").strip()
    if not code:
        return None
    name = str(item.get("name") or code).strip()
    theme_name = str(theme.get("theme") or "").strip()
    polarity = str(theme.get("polarity") or "neutral").strip().lower()
    if polarity in {"negative", "deny_or_clarification"}:
        return None
    title = str(article.get("title") or "东方财富财经早餐").strip()
    link = str(article.get("link") or "").strip()
    evidence = str(theme.get("evidence") or "").strip()
    keywords = [
        str(keyword).strip()
        for keyword in (theme.get("keywords") or [])
        if str(keyword).strip()
    ]
    related_boards = [
        str(board).strip()
        for board in (theme.get("related_boards") or [])
        if str(board).strip()
    ]
    high_impact_terms = [
        str(term).strip()
        for term in (theme.get("high_impact_terms") or [])
        if str(term).strip()
    ]
    hint_theme = theme_name or "财经早餐"
    score = 66.0 + max(0.0, 8.0 - rank * 0.5)
    if polarity == "positive":
        score += 8.0
    elif polarity == "mixed":
        score += 3.0
    signals = [
        _build_signal(
            dimension="news_event",
            signal_type="eastmoney_cjzc_daily_concept_mapping",
            value={
                "theme": theme_name,
                "polarity": polarity,
                "directness": "concept_board",
                "keywords": keywords,
                "high_impact_terms": high_impact_terms,
                "related_boards": related_boards,
                "title": title,
                "link": link,
            },
            threshold="pre_market_daily",
            deviation=rank,
            label="盘前日报概念映射",
        )
    ]
    return SeedItem(
        code=code,
        name=name,
        market=market,
        source="news_theme_daily",
        hint=f"{hint_theme} 盘前日报概念映射: {name}",
        trigger_signals=signals,
        priority_score=round(min(100.0, score), 2),
        freshness=freshness,
        context_hint="东方财富财经早餐盘前主题种子源；仅代表日报主题与本地概念成分映射，后续必须核验业务相关性、价格结构和风险。",
        extras={
            "metrics": {
                "rank": rank,
                "theme": theme_name,
                "polarity": polarity,
                "directness": "concept_board",
                "evidence_section": "财经早餐",
                "matched_keywords": keywords,
                "high_impact_terms": high_impact_terms,
                "related_boards": related_boards,
                "source_url": link,
                "evidence": evidence[:240],
                "source_title": title,
                "mapping_role": item.get("role"),
            }
        },
    )


def _passes_hard_exclusion(seed: SeedItem) -> Tuple[bool, str]:
    code = str(seed.code or "").strip()
    if not re.fullmatch(r"\d{6}", code):
        return False, "invalid_a_share_code"
    if str(seed.market or "cn").strip().lower() == "cn":
        from src.agent.candidate_experts_v2.instruments import A_SHARE, classify_instrument

        instrument_type, _label = classify_instrument(code)
        if instrument_type != A_SHARE:
            # 可转债 / ETF / 基金 / 债券 / 回购 / B 股 不进入 A 股 seed pool。
            return False, f"non_stock_instrument:{instrument_type}"
    from dataclasses import replace as _dc_replace
    from src.agent.candidate_experts.filters import evaluate_hard_exclusion, resolve_candidate_exclusion_policy
    item_dict: Dict[str, Any] = {"code": code, "name": str(seed.name or "").strip(), "source": seed.source}
    if isinstance(seed.extras, dict) and isinstance(seed.extras.get("metrics"), dict):
        item_dict.update(seed.extras["metrics"])
    # Seed items use descriptive names, not official stock names — skip name-code match
    policy = _dc_replace(resolve_candidate_exclusion_policy(), enforce_name_code_match=False)
    reason = evaluate_hard_exclusion(item_dict, policy)
    if reason:
        return False, reason
    return True, ""


def _assemble_seed_pool(
    seeds_by_source: Dict[str, List[SeedItem]],
    *,
    total_limit: int,
    limit_per_source: int,
) -> List[SeedItem]:
    """Assemble the final seed pool with source diversity.

    User-provided watchlist symbols keep first priority.  Other usable sources
    receive a quota from the remaining total limit, then any remainder is
    assigned by source order and unfilled quota is redistributed.  This keeps
    the final 20-stock pool close to evenly sampled across live sources instead
    of letting early local buckets consume every slot.
    """

    result_pool: List[SeedItem] = []
    seen_codes: Dict[str, bool] = {}

    ordered_by_source: Dict[str, List[SeedItem]] = {}
    caps: Dict[str, int] = {}
    taken_by_source: Dict[str, int] = {}
    cursors: Dict[str, int] = {}

    for source in SEED_SOURCE_ORDER:
        cap = max(0, min(SEED_SOURCE_CAPS.get(source, limit_per_source), total_limit))
        caps[source] = cap
        taken_by_source[source] = 0
        cursors[source] = 0
        ordered_by_source[source] = sorted(
            seeds_by_source.get(source, []),
            key=lambda item: (-_safe_float(item.priority_score or 0.0) or 0.0, str(item.code or "")),
        )

    def _take_next_unique(source: str) -> Optional[SeedItem]:
        ordered = ordered_by_source.get(source, [])
        while cursors.get(source, 0) < len(ordered):
            idx = cursors.get(source, 0)
            cursors[source] = idx + 1
            item = ordered[idx]
            code = str(item.code or "").strip()
            if not code or code in seen_codes:
                continue
            seen_codes[code] = True
            taken_by_source[source] = taken_by_source.get(source, 0) + 1
            return item
        return None

    def _has_next_unique(source: str) -> bool:
        ordered = ordered_by_source.get(source, [])
        for item in ordered[cursors.get(source, 0) :]:
            code = str(item.code or "").strip()
            if code and code not in seen_codes:
                return True
        return False

    for source in ("user_watchlist",):
        while len(result_pool) < total_limit and taken_by_source.get(source, 0) < caps.get(source, 0):
            item = _take_next_unique(source)
            if item is None:
                break
            result_pool.append(item)

    quota_sources = [source for source in SEED_SOURCE_ORDER if source != "user_watchlist"]
    while len(result_pool) < total_limit:
        active_sources = [
            source
            for source in quota_sources
            if taken_by_source.get(source, 0) < caps.get(source, 0) and _has_next_unique(source)
        ]
        if not active_sources:
            break

        remaining_slots = total_limit - len(result_pool)
        order_rank = {source: index for index, source in enumerate(SEED_SOURCE_ORDER)}
        target_additions: Dict[str, int] = {source: 0 for source in active_sources}
        allocated = 0
        while allocated < remaining_slots:
            candidates = [
                source
                for source in active_sources
                if target_additions.get(source, 0) < max(0, caps.get(source, 0) - taken_by_source.get(source, 0))
            ]
            if not candidates:
                break
            source = max(
                candidates,
                key=lambda item: (
                    float(SEED_SOURCE_WEIGHTS.get(item, 1)) / float(target_additions.get(item, 0) + 1),
                    -order_rank.get(item, 999),
                ),
            )
            target_additions[source] = target_additions.get(source, 0) + 1
            allocated += 1

        progressed = False
        max_target = max(target_additions.values(), default=0)
        for pass_index in range(max_target):
            for source in active_sources:
                if len(result_pool) >= total_limit:
                    break
                if pass_index >= target_additions.get(source, 0):
                    continue
                item = _take_next_unique(source)
                if item is None:
                    continue
                result_pool.append(item)
                progressed = True
            if len(result_pool) >= total_limit:
                break
        if not progressed:
            if len(result_pool) >= total_limit:
                break
            break
    return result_pool


def _extract_payload_items(result: Dict[str, Any]) -> List[Dict[str, Any]]:
    for key in ("items", "candidates", "data", "rows"):
        value = result.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
    return []


def _seed_source_counts(seeds: Sequence[SeedItem]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for seed in seeds:
        source = str(seed.source or "unknown")
        counts[source] = counts.get(source, 0) + 1
    return counts


def _seed_log_preview(seeds: Sequence[SeedItem], *, limit: int = 12) -> List[Dict[str, Any]]:
    preview: List[Dict[str, Any]] = []
    for seed in list(seeds)[:limit]:
        preview.append(
            {
                "code": seed.code,
                "source": seed.source,
                "source_diagnostics": {
                    "priority_score": seed.priority_score,
                    "score_kind": "seed_recall_priority",
                    "note": "source-local recall diagnostic only; not comparable across seed sources",
                },
                "freshness": seed.freshness,
                "signals": [
                    str(signal.get("signal_type") or "")
                    for signal in (seed.trigger_signals or [])[:3]
                    if isinstance(signal, dict)
                ],
            }
        )
    return preview


def _log_seed_source_diagnostic(diagnostic: Dict[str, Any]) -> None:
    source = str(diagnostic.get("source") or "unknown")
    status = str(diagnostic.get("status") or "unknown")
    count = diagnostic.get("count", 0)
    error = str(diagnostic.get("error") or "")
    detail = {
        key: diagnostic.get(key)
        for key in ("trade_date", "latest_date", "latest_period", "updated_at", "db_path")
        if diagnostic.get(key) is not None
    }
    if status in {"failed", "error", "timeout", "unavailable"}:
        logger.warning(
            "seed pool source failed: source=%s status=%s count=%s error=%s detail=%s",
            source,
            status,
            count,
            error,
            detail,
        )
    else:
        logger.info(
            "seed pool source result: source=%s status=%s count=%s detail=%s",
            source,
            status,
            count,
            detail,
        )


def _build_seed_pool(
    *,
    market: str,
    seed_symbols: Sequence[str],
    tool_registry: Any,
    today: Optional[str] = None,
    limit_per_source: int = 15,
    total_limit: int = 40,
) -> List[SeedItem]:
    """Compatibility wrapper returning only seed items."""

    return _build_seed_pool_result(
        market=market,
        seed_symbols=seed_symbols,
        tool_registry=tool_registry,
        today=today,
        limit_per_source=limit_per_source,
        total_limit=total_limit,
    ).seeds


def _build_seed_pool_result(
    *,
    market: str,
    seed_symbols: Sequence[str],
    tool_registry: Any,
    today: Optional[str] = None,
    limit_per_source: int = 15,
    total_limit: int = SEED_BUILD_LIMIT,
    graph_evidence: Optional[Dict[str, Any]] = None,
) -> SeedPoolBuildResult:
    """Build the shared seed pool with deterministic local scan plus online supplements.

    Priority order (first occurrence of each code wins):
    1. User-provided seed_symbols → source="user_watchlist"
    2. Local price-volume anomaly scan → source="daily_screener"
    3. Online capital / theme / momentum supplements
    4. Daily limit-up + hot-rank online supplements
    5. AlphaSift quant candidates → source="alphasift" (weighted trunk source)
       Sequoia quant candidates  → source="sequoia"
    """
    seeds_by_source: Dict[str, List[SeedItem]] = {key: [] for key in SEED_SOURCE_CAPS}
    diagnostics: List[Dict[str, Any]] = []
    source_quality: Dict[str, Dict[str, Any]] = {}
    exclusion_counts: Dict[str, int] = {}
    local_hard_exclusion: Dict[str, Any] = {}
    market_regime: Dict[str, Any] = {}
    theme_payloads: Dict[str, Dict[str, Any]] = {}
    started = time.time()

    def _collect(item: SeedItem) -> None:
        code = str(item.code or "").strip()
        if not code:
            return
        keep, reason = _passes_hard_exclusion(item)
        if not keep:
            exclusion_counts[reason] = exclusion_counts.get(reason, 0) + 1
            return
        bucket = seeds_by_source.setdefault(item.source, [])
        if any(existing.code == code for existing in bucket):
            return
        bucket.append(item)

    user_seed_count = 0
    for seed in _to_seed_items(seed_symbols, market):
        before = len(seeds_by_source.get("user_watchlist", []))
        _collect(seed)
        after = len(seeds_by_source.get("user_watchlist", []))
        if after > before:
            user_seed_count += 1
    if seed_symbols:
        diagnostics.append(
            _source_diagnostic(
                "user_watchlist",
                "ok" if user_seed_count else "empty",
                count=user_seed_count,
                detail={"requested_count": len([symbol for symbol in seed_symbols if str(symbol or "").strip()])},
            )
        )
        source_quality["user_watchlist"] = _source_quality(
            "ok" if user_seed_count else "empty",
            freshness="request",
        )
    if user_seed_count >= max(1, int(total_limit or 1)):
        news_signal_diagnostic = _attach_news_signal_card_evidence(
            seeds_by_source,
            signal_date=today or "",
        )
        diagnostics.append(news_signal_diagnostic)
        source_quality["news_signal_cards"] = _source_quality(
            str(news_signal_diagnostic.get("status") or "unknown"),
            freshness=_format_stockapi_date(today),
            error=str(news_signal_diagnostic.get("error") or ""),
        )
        news_counter_diagnostic = _attach_news_counter_evidence(
            seeds_by_source,
            signal_date=today or "",
        )
        diagnostics.append(news_counter_diagnostic)
        source_quality["news_counter_evidence"] = _source_quality(
            str(news_counter_diagnostic.get("status") or "unknown"),
            freshness=_format_stockapi_date(today),
            error=str(news_counter_diagnostic.get("error") or ""),
        )
        graph_diagnostic = _attach_knowledge_graph_evidence(seeds_by_source, graph_evidence)
        diagnostics.append(graph_diagnostic)
        source_quality["knowledge_graph"] = _source_quality(
            str(graph_diagnostic.get("status") or "unknown"),
            freshness="temporal_graph",
            error=str(graph_diagnostic.get("error") or ""),
        )
        theme_momentum = build_theme_momentum_snapshot()
        _annotate_seed_buckets_with_theme(seeds_by_source, theme_momentum)
        result_pool = _assemble_seed_pool(
            seeds_by_source,
            total_limit=total_limit,
            limit_per_source=limit_per_source,
        )
        hard_exclusion = {
            "excluded_count": int(sum(exclusion_counts.values())),
            "post_source_excluded_count": sum(exclusion_counts.values()),
            "post_source_reasons": exclusion_counts,
            "local_universe": local_hard_exclusion,
        }
        logger.info(
            "seed pool built from user_watchlist only: total=%d hard_exclusion=%s elapsed_ms=%d preview=%s",
            len(result_pool),
            hard_exclusion,
            int((time.time() - started) * 1000),
            _seed_log_preview(result_pool),
        )
        return SeedPoolBuildResult(
            seeds=result_pool,
            diagnostics=diagnostics,
            hard_exclusion=hard_exclusion,
            source_quality=source_quality,
            total_limit=total_limit,
            market_regime=market_regime,
            theme_momentum=theme_momentum,
        )

    # Use the most recent trading day for limit-up/hot-rank so weekend/holiday
    # runs still fetch real data from the last session.
    try:
        from src.agent.tools.data_tools import _latest_tushare_trade_date
        trade_date = _latest_tushare_trade_date() or today or ""
    except Exception:
        trade_date = today or ""

    # --- Source 1: daily screener (replaces user_watchlist + local_price_volume) ---
    try:
        screener_seeds, screener_diag = _build_daily_screener_seeds(
            trade_date=trade_date,
            limit=limit_per_source,
        )
        for seed in screener_seeds:
            _collect(seed)
        diagnostics.append(screener_diag)
        _log_seed_source_diagnostic(screener_diag)
        source_quality["daily_screener"] = _source_quality(
            str(screener_diag.get("status") or "unknown"),
            freshness=str(screener_diag.get("trade_date") or trade_date or "latest"),
            error=str(screener_diag.get("error") or ""),
        )
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        logger.debug("seed pool: daily_screener failed: %s", exc)
        diagnostic = _source_diagnostic("daily_screener", "failed", error=message)
        diagnostics.append(diagnostic)
        _log_seed_source_diagnostic(diagnostic)
        source_quality["daily_screener"] = _source_quality("failed", error=message)

    # --- Source 3a: capital-flow anomaly rankings ---
    for tool_name, api_label in (
        ("get_tushare_moneyflow_dc", "moneyflow_dc"),
    ):
        try:
            result = _safe_tool_call_with_recent_trade_date(
                tool_registry,
                tool_name,
                trade_date=trade_date,
                stock_code="",
                limit=limit_per_source,
            )
            items = _extract_payload_items(result)
            accepted = 0
            for rank, item in enumerate(items, start=1):
                if not isinstance(item, dict):
                    continue
                seed = _capital_flow_seed_from_item(
                    item,
                    market=market,
                    api_label=api_label,
                    rank=rank,
                    freshness=str(result.get("trade_date") or trade_date or "latest_trade_date"),
                )
                if seed is None:
                    continue
                _collect(seed)
                accepted += 1
            status = str(result.get("status") or ("ok" if items else "empty")).lower()
            source_key = f"capital_flow_anomaly:{api_label}"
            diagnostic = _source_diagnostic(
                source_key,
                status,
                count=accepted,
                error=str(result.get("error") or ""),
                detail={"trade_date": result.get("trade_date") or trade_date, "raw_count": len(items)},
            )
            diagnostics.append(diagnostic)
            _log_seed_source_diagnostic(diagnostic)
            source_quality[source_key] = _source_quality(status, freshness=str(result.get("trade_date") or trade_date or "latest_trade_date"), error=str(result.get("error") or ""))
        except Exception as exc:
            message = f"{type(exc).__name__}: {exc}"
            source_key = f"capital_flow_anomaly:{api_label}"
            logger.debug("seed pool: %s failed: %s", source_key, exc)
            diagnostic = _source_diagnostic(source_key, "failed", error=message, detail={"trade_date": trade_date})
            diagnostics.append(diagnostic)
            _log_seed_source_diagnostic(diagnostic)
            source_quality[source_key] = _source_quality("failed", freshness=trade_date or "latest_trade_date", error=message)

    # --- Source 3c: margin financing detail ---
    try:
        result = _safe_tool_call_with_recent_trade_date(
            tool_registry,
            "get_tushare_margin_detail",
            trade_date=trade_date,
            stock_code="",
            limit=max(limit_per_source * 3, 30),
        )
        items = _extract_payload_items(result)
        accepted = 0
        for rank, item in enumerate(items, start=1):
            if not isinstance(item, dict):
                continue
            seed = _margin_financing_seed_from_item(
                item,
                market=market,
                rank=rank,
                freshness=str(result.get("trade_date") or trade_date or "latest_trade_date"),
            )
            if seed is None:
                continue
            _collect(seed)
            accepted += 1
        status = str(result.get("status") or ("ok" if items else "empty")).lower()
        diagnostic = _source_diagnostic(
            "margin_financing",
            status,
            count=accepted,
            error=str(result.get("error") or ""),
            detail={"trade_date": result.get("trade_date") or trade_date, "raw_count": len(items)},
        )
        diagnostics.append(diagnostic)
        _log_seed_source_diagnostic(diagnostic)
        source_quality["margin_financing"] = _source_quality(status, freshness=str(result.get("trade_date") or trade_date or "latest_trade_date"), error=str(result.get("error") or ""))
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        logger.debug("seed pool: margin_financing failed: %s", exc)
        diagnostic = _source_diagnostic("margin_financing", "failed", error=message, detail={"trade_date": trade_date})
        diagnostics.append(diagnostic)
        _log_seed_source_diagnostic(diagnostic)
        source_quality["margin_financing"] = _source_quality("failed", freshness=trade_date or "latest_trade_date", error=message)

    # --- Source 3d: block trades ---
    try:
        result = _safe_tool_call_with_recent_trade_date(
            tool_registry,
            "get_tushare_block_trade",
            trade_date=trade_date,
            stock_code="",
            limit=max(limit_per_source * 3, 30),
        )
        items = _extract_payload_items(result)
        accepted = 0
        for rank, item in enumerate(items, start=1):
            if not isinstance(item, dict):
                continue
            seed = _block_trade_seed_from_item(
                item,
                market=market,
                rank=rank,
                freshness=str(result.get("trade_date") or trade_date or "latest_trade_date"),
            )
            if seed is None:
                continue
            _collect(seed)
            accepted += 1
        status = str(result.get("status") or ("ok" if items else "empty")).lower()
        diagnostic = _source_diagnostic(
            "block_trade",
            status,
            count=accepted,
            error=str(result.get("error") or ""),
            detail={"trade_date": result.get("trade_date") or trade_date, "raw_count": len(items)},
        )
        diagnostics.append(diagnostic)
        _log_seed_source_diagnostic(diagnostic)
        source_quality["block_trade"] = _source_quality(status, freshness=str(result.get("trade_date") or trade_date or "latest_trade_date"), error=str(result.get("error") or ""))
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        logger.debug("seed pool: block_trade failed: %s", exc)
        diagnostic = _source_diagnostic("block_trade", "failed", error=message, detail={"trade_date": trade_date})
        diagnostics.append(diagnostic)
        _log_seed_source_diagnostic(diagnostic)
        source_quality["block_trade"] = _source_quality("failed", freshness=trade_date or "latest_trade_date", error=message)

    # --- Source 3e: dragon-tiger abnormal attention ---
    try:
        result = _safe_tool_call_with_recent_trade_date(
            tool_registry,
            "get_tushare_dragon_tiger_list",
            trade_date=trade_date,
            stock_code="",
            limit=limit_per_source,
        )
        items = _extract_payload_items(result)
        accepted = 0
        for rank, item in enumerate(items, start=1):
            if not isinstance(item, dict):
                continue
            seed = _dragon_tiger_seed_from_item(
                item,
                market=market,
                rank=rank,
                freshness=str(result.get("trade_date") or trade_date or "latest_trade_date"),
            )
            if seed is None:
                continue
            _collect(seed)
            accepted += 1
        status = str(result.get("status") or ("ok" if items else "empty")).lower()
        diagnostic = _source_diagnostic(
            "dragon_tiger",
            status,
            count=accepted,
            error=str(result.get("error") or ""),
            detail={"trade_date": result.get("trade_date") or trade_date, "raw_count": len(items)},
        )
        diagnostics.append(diagnostic)
        _log_seed_source_diagnostic(diagnostic)
        source_quality["dragon_tiger"] = _source_quality(status, freshness=str(result.get("trade_date") or trade_date or "latest_trade_date"), error=str(result.get("error") or ""))
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        logger.debug("seed pool: dragon_tiger failed: %s", exc)
        diagnostic = _source_diagnostic("dragon_tiger", "failed", error=message, detail={"trade_date": trade_date})
        diagnostics.append(diagnostic)
        _log_seed_source_diagnostic(diagnostic)
        source_quality["dragon_tiger"] = _source_quality("failed", freshness=trade_date or "latest_trade_date", error=message)

    # --- Source 3c: valuation/liquidity daily-basic anomaly ---
    try:
        result = _safe_tool_call_with_recent_trade_date(
            tool_registry,
            "get_tushare_daily_basic",
            stock_code="",
            trade_date=trade_date,
            limit=max(limit_per_source * 4, 40),
        )
        items = _extract_payload_items(result)
        accepted = 0
        for rank, item in enumerate(items, start=1):
            if not isinstance(item, dict):
                continue
            seed = _valuation_liquidity_seed_from_item(
                item,
                market=market,
                rank=rank,
                freshness=str(item.get("trade_date") or result.get("trade_date") or trade_date or "latest_trade_date"),
            )
            if seed is None:
                continue
            _collect(seed)
            accepted += 1
        status = str(result.get("status") or ("ok" if items else "empty")).lower()
        diagnostic = _source_diagnostic(
            "valuation_liquidity",
            status,
            count=accepted,
            error=str(result.get("error") or ""),
            detail={"trade_date": result.get("trade_date") or trade_date, "raw_count": len(items)},
        )
        diagnostics.append(diagnostic)
        _log_seed_source_diagnostic(diagnostic)
        source_quality["valuation_liquidity"] = _source_quality(status, freshness=str(result.get("trade_date") or trade_date or "latest_trade_date"), error=str(result.get("error") or ""))
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        logger.debug("seed pool: valuation_liquidity failed: %s", exc)
        diagnostic = _source_diagnostic("valuation_liquidity", "failed", error=message, detail={"trade_date": trade_date})
        diagnostics.append(diagnostic)
        _log_seed_source_diagnostic(diagnostic)
        source_quality["valuation_liquidity"] = _source_quality("failed", freshness=trade_date or "latest_trade_date", error=message)

    # --- Source 4: limit-up pool ---
    try:
        result = _safe_tool_call_with_recent_trade_date(
            tool_registry, "get_tushare_limit_list_d",
            trade_date=trade_date, limit=limit_per_source,
        )
        theme_payloads["limit_up_pool"] = result if isinstance(result, dict) else {}
        items = _extract_payload_items(result)
        for item in items:
            if not isinstance(item, dict):
                continue
            code = str(item.get("code") or "").strip()
            if not code:
                continue
            # Only include true limit-up (U), exclude limit-down (D)
            if str(item.get("limit_status") or "").upper() != "U":
                continue
            streak = item.get("limit_up_streak") or 1
            _collect(SeedItem(
                code=code,
                name=str(item.get("name") or code),
                market=market,
                source="limit_up_pool",
                hint=f"涨停,连板={streak}",
                trigger_signals=[
                    _build_signal(
                        dimension="technical",
                        signal_type="limit_up",
                        value="U",
                        threshold="U",
                        deviation=streak,
                        label="涨停/连板",
                    )
                ],
                priority_score=78.0 + min(float(_safe_float(streak) or 1.0), 5.0) * 2.0,
                freshness=str(item.get("trade_date") or result.get("trade_date") or trade_date or "latest_trade_date"),
                context_hint="涨停池在线来源，只代表短线关注度上升，后续必须核验流动性和可参与空间。",
                extras={
                    "metrics": {
                        "limit_up_streak": _safe_float(streak) or 1.0,
                        "bomb_num": _safe_float(item.get("bomb_num") or item.get("open_times") or item.get("open_num")),
                        "concepts": item.get("concepts"),
                        "industry": item.get("industry"),
                        "stock_reason": item.get("stock_reason") or item.get("reason"),
                        "plate_reason": item.get("plate_reason"),
                        "plate_name": item.get("plate_name"),
                        "ceiling_amount": item.get("ceiling_amount"),
                        "turnover_ratio": item.get("turnover_ratio") or item.get("turnover_rate"),
                    }
                },
            ))
        status = str(result.get("status") or ("ok" if items else "empty")).lower()
        diagnostic = _source_diagnostic("limit_up_pool", status, count=len(items), detail={"trade_date": result.get("trade_date") or trade_date})
        diagnostics.append(diagnostic)
        _log_seed_source_diagnostic(diagnostic)
        source_quality["limit_up_pool"] = _source_quality(status, freshness=str(result.get("trade_date") or trade_date or "latest_trade_date"), error=str(result.get("error") or ""))
    except Exception as exc:
        logger.debug("seed pool: limit_list_d failed: %s", exc)
        message = f"{type(exc).__name__}: {exc}"
        diagnostic = _source_diagnostic("limit_up_pool", "failed", error=message, detail={"trade_date": trade_date})
        diagnostics.append(diagnostic)
        _log_seed_source_diagnostic(diagnostic)
        source_quality["limit_up_pool"] = _source_quality("failed", freshness=trade_date or "latest_trade_date", error=message)

    # --- Source 3: hot-rank via StockAPI popularity rank ---
    try:
        result = _safe_tool_call(
            tool_registry, "get_stockapi_popularity_rank",
            limit=limit_per_source,
        )
        theme_payloads["popularity_rank"] = result if isinstance(result, dict) else {}
        items = _extract_payload_items(result)
        for item in items:
            if not isinstance(item, dict):
                continue
            code = str(item.get("code") or "").strip()
            if not code:
                continue
            rank = item.get("rank") or ""
            _collect(SeedItem(
                code=code,
                name=str(item.get("name") or code),
                market=market,
                source="hot_rank",
                hint=f"热榜rank={rank}",
                trigger_signals=[
                    _build_signal(
                        dimension="attention",
                        signal_type="hot_rank",
                        value=rank,
                        threshold=limit_per_source,
                        deviation=max(0, limit_per_source - int(_safe_float(rank) or limit_per_source)),
                        label="市场关注度",
                    )
                ],
                priority_score=72.0 + max(0.0, min(20.0, (limit_per_source - (_safe_float(rank) or limit_per_source)) * 1.2)),
                freshness=str(result.get("date") or "stockapi_latest"),
                context_hint="热榜在线来源，只代表关注度异常，不直接代表方向。",
                # 保留来源自带的概念/行业标签,供主题归属做"明确他主题"正证据。
                extras={
                    "metrics": {
                        "concepts": item.get("concepts"),
                        "industry": item.get("industry"),
                        "plate_name": item.get("plate_name"),
                    }
                },
            ))
        status = str(result.get("status") or ("ok" if items else "empty")).lower()
        diagnostic = _source_diagnostic(
            "hot_rank",
            status,
            count=len(items),
            error="; ".join(str(err) for err in (result.get("errors") or []) if err) if isinstance(result.get("errors"), list) else str(result.get("error") or ""),
            detail={"provider": "stockapi:renQi"},
        )
        diagnostics.append(diagnostic)
        _log_seed_source_diagnostic(diagnostic)
        source_quality["hot_rank"] = _source_quality(status, freshness=str(result.get("date") or "stockapi_latest"), error=str(result.get("error") or ""))
    except Exception as exc:
        logger.debug("seed pool: hot_rank failed: %s", exc)
        message = f"{type(exc).__name__}: {exc}"
        diagnostic = _source_diagnostic("hot_rank", "failed", error=message, detail={"provider": "stockapi:renQi"})
        diagnostics.append(diagnostic)
        _log_seed_source_diagnostic(diagnostic)
        source_quality["hot_rank"] = _source_quality("failed", freshness="stockapi_latest", error=message)

    # --- Source 3f: StockAPI sector-theme seeds ---
    try:
        stockapi_date = _format_stockapi_date(trade_date)
        sectors_result = _safe_tool_call(
            tool_registry,
            "get_stockapi_hot_sectors",
            date=stockapi_date,
            limit=max(3, min(limit_per_source, 10)),
        )
        theme_payloads["hot_sectors"] = sectors_result if isinstance(sectors_result, dict) else {}
        leaders_result = _safe_tool_call(
            tool_registry,
            "get_stockapi_hot_sector_leaders",
            date=stockapi_date,
            limit=limit_per_source,
        )
        theme_payloads["hot_sector_leaders"] = leaders_result if isinstance(leaders_result, dict) else {}
        leaders = _extract_payload_items(leaders_result)
        accepted = 0
        for rank, item in enumerate(leaders, start=1):
            if not isinstance(item, dict):
                continue
            seed = _sector_theme_seed_from_item(
                item,
                market=market,
                rank=rank,
                freshness=str(leaders_result.get("date") or stockapi_date),
                source_label="stockapi_hot_sector_leader",
            )
            if seed is None:
                continue
            _collect(seed)
            accepted += 1

        # If the direct leader endpoint is unavailable, expand the top sectors
        # through existing StockAPI bkList constituents and keep the leading
        # constituents as sector_theme seeds.
        if accepted == 0:
            sectors = sectors_result.get("sectors") if isinstance(sectors_result.get("sectors"), list) else []
            for sector_rank, sector in enumerate(sectors[:3], start=1):
                if not isinstance(sector, dict):
                    continue
                bk_code = str(sector.get("bk_code") or "").strip()
                if not bk_code:
                    continue
                constituent_result = _safe_tool_call(
                    tool_registry,
                    "get_stockapi_sector_constituents",
                    bk_code=bk_code,
                    page_no=1,
                    page_size=max(3, min(limit_per_source, 10)),
                )
                for item in _extract_payload_items(constituent_result)[: max(1, limit_per_source - accepted)]:
                    if not isinstance(item, dict):
                        continue
                    merged_item = {
                        **item,
                        "bk_code": bk_code,
                        "bk_name": sector.get("bk_name"),
                        "net_inflow": item.get("main_net_inflow") or sector.get("net_inflow"),
                        "strength": sector.get("strength"),
                    }
                    seed = _sector_theme_seed_from_item(
                        merged_item,
                        market=market,
                        rank=accepted + sector_rank,
                        freshness=str(sectors_result.get("date") or stockapi_date),
                        source_label="stockapi_hot_sector_constituent",
                    )
                    if seed is None:
                        continue
                    _collect(seed)
                    accepted += 1
                    if accepted >= limit_per_source:
                        break
                if accepted >= limit_per_source:
                    break

        status = "ok" if accepted else str(leaders_result.get("status") or sectors_result.get("status") or "empty").lower()
        error = "; ".join(
            str(err)
            for err in [
                *((leaders_result.get("errors") or []) if isinstance(leaders_result.get("errors"), list) else []),
                *((sectors_result.get("errors") or []) if isinstance(sectors_result.get("errors"), list) else []),
            ]
            if err
        )
        diagnostic = _source_diagnostic(
            "sector_theme",
            status,
            count=accepted,
            error=error,
            detail={
                "date": stockapi_date,
                "sector_count": len(sectors_result.get("sectors") or []) if isinstance(sectors_result.get("sectors"), list) else 0,
                "leader_raw_count": len(leaders),
            },
        )
        diagnostics.append(diagnostic)
        _log_seed_source_diagnostic(diagnostic)
        source_quality["sector_theme"] = _source_quality(status, freshness=stockapi_date, error=error)
    except Exception as exc:
        logger.debug("seed pool: sector_theme failed: %s", exc)
        message = f"{type(exc).__name__}: {exc}"
        diagnostic = _source_diagnostic("sector_theme", "failed", error=message, detail={"trade_date": trade_date})
        diagnostics.append(diagnostic)
        _log_seed_source_diagnostic(diagnostic)
        source_quality["sector_theme"] = _source_quality("failed", freshness=trade_date or "latest_trade_date", error=message)

    # --- Source 3f: Eastmoney pre-market daily news themes ---
    try:
        target_date = _format_stockapi_date(today or trade_date)
        result = _safe_tool_call(
            tool_registry,
            "get_eastmoney_cjzc_daily",
            target_date=target_date,
            allow_previous=False,
        )
        requested_target_date = str(result.get("requested_target_date") or target_date)
        effective_target_date = str(result.get("target_date") or result.get("trade_date") or target_date)
        themes = result.get("themes") if isinstance(result.get("themes"), list) else []
        accepted = 0
        rank = 0
        for theme in themes:
            if not isinstance(theme, dict):
                continue
            polarity = str(theme.get("polarity") or "").lower()
            if polarity in {"negative", "deny_or_clarification"}:
                continue
            mapped_stocks = theme.get("mapped_stocks") if isinstance(theme.get("mapped_stocks"), list) else []
            per_theme = 0
            for item in mapped_stocks:
                if not isinstance(item, dict):
                    continue
                rank += 1
                seed = _news_theme_daily_seed_from_item(
                    item,
                    market=market,
                    rank=rank,
                    freshness=str(result.get("matched_publish_date") or effective_target_date),
                    theme=theme,
                    article=result,
                )
                if seed is None:
                    continue
                _collect(seed)
                accepted += 1
                per_theme += 1
                if accepted >= limit_per_source or per_theme >= 2:
                    break
            if accepted >= limit_per_source:
                break
        status = "ok" if accepted else str(result.get("status") or ("partial" if themes else "empty")).lower()
        error = "; ".join(str(err) for err in (result.get("errors") or []) if err) if isinstance(result.get("errors"), list) else str(result.get("error") or "")
        diagnostic = _source_diagnostic(
            "news_theme_daily",
            status,
            count=accepted,
            error=error,
            detail={
                "requested_target_date": requested_target_date,
                "target_date": effective_target_date,
                "target_date_rule": result.get("target_date_rule"),
                "matched_publish_date": result.get("matched_publish_date"),
                "theme_count": len(themes),
                "mapped_stock_count": sum(
                    len(theme.get("mapped_stocks") or [])
                    for theme in themes
                    if isinstance(theme, dict) and isinstance(theme.get("mapped_stocks"), list)
                ),
                "company_event_count": len(result.get("company_events") or []) if isinstance(result.get("company_events"), list) else 0,
                "session": result.get("session"),
                "link": result.get("link"),
                "article_fetch_status": result.get("article_fetch_status"),
                "article_text_length": result.get("article_text_length"),
            },
        )
        diagnostics.append(diagnostic)
        _log_seed_source_diagnostic(diagnostic)
        source_quality["news_theme_daily"] = _source_quality(
            status,
            freshness=str(result.get("matched_publish_date") or effective_target_date),
            error=error,
        )
    except Exception as exc:
        logger.debug("seed pool: news_theme_daily failed: %s", exc)
        message = f"{type(exc).__name__}: {exc}"
        diagnostic = _source_diagnostic("news_theme_daily", "failed", error=message, detail={"trade_date": trade_date})
        diagnostics.append(diagnostic)
        _log_seed_source_diagnostic(diagnostic)
        source_quality["news_theme_daily"] = _source_quality("failed", freshness=trade_date or "latest_trade_date", error=message)

    # --- Source 4a: AlphaSift ---
    try:
        from src.agent.candidate_providers.alphasift_provider import AlphaSiftCandidateProvider
        alpha_result = AlphaSiftCandidateProvider().discover(limit=limit_per_source)
        alpha_candidates = alpha_result.get("candidates") or []
        for cand in alpha_result.get("candidates") or []:
            if not isinstance(cand, dict):
                continue
            seed = _seed_from_candidate(
                cand,
                market=market,
                source="alphasift",
                fallback_hint="AlphaSift YAML 多因子策略命中",
                default_dimension="technical",
                default_signal_type="alphasift_strategy",
            )
            if seed is not None:
                _collect(seed)
        status = str(alpha_result.get("status") or ("ok" if alpha_candidates else "empty")).lower()
        diagnostic = _source_diagnostic(
            "alphasift",
            status,
            count=len(alpha_candidates),
            error=str(alpha_result.get("error") or ""),
            detail={"latest_date": alpha_result.get("latest_date"), "db_path": alpha_result.get("db_path")},
        )
        diagnostics.append(diagnostic)
        _log_seed_source_diagnostic(diagnostic)
        source_quality["alphasift"] = _source_quality(status, freshness=str(alpha_result.get("latest_date") or "latest_local"), error=str(alpha_result.get("error") or ""))
    except Exception as exc:
        logger.debug("seed pool: alphasift failed: %s", exc)
        message = f"{type(exc).__name__}: {exc}"
        diagnostic = _source_diagnostic("alphasift", "failed", error=message)
        diagnostics.append(diagnostic)
        _log_seed_source_diagnostic(diagnostic)
        source_quality["alphasift"] = _source_quality("failed", error=message)

    # --- Source 4b: Sequoia ---
    try:
        from src.agent.candidate_providers.sequoia_provider import SequoiaCandidateProvider
        seq_result = SequoiaCandidateProvider().discover(limit=limit_per_source)
        seq_candidates = seq_result.get("candidates") or []
        for cand in seq_result.get("candidates") or []:
            if not isinstance(cand, dict):
                continue
            seed = _seed_from_candidate(
                cand,
                market=market,
                source="sequoia",
                fallback_hint="Sequoia 量化形态策略命中",
                default_dimension="technical",
                default_signal_type="sequoia_strategy",
            )
            if seed is not None:
                _collect(seed)
        status = str(seq_result.get("status") or ("ok" if seq_candidates else "empty")).lower()
        diagnostic = _source_diagnostic(
            "sequoia",
            status,
            count=len(seq_candidates),
            error=str(seq_result.get("error") or ""),
            detail={"latest_date": seq_result.get("latest_date"), "db_path": seq_result.get("db_path")},
        )
        diagnostics.append(diagnostic)
        _log_seed_source_diagnostic(diagnostic)
        source_quality["sequoia"] = _source_quality(status, freshness=str(seq_result.get("latest_date") or "latest_local"), error=str(seq_result.get("error") or ""))
    except Exception as exc:
        logger.debug("seed pool: sequoia failed: %s", exc)
        message = f"{type(exc).__name__}: {exc}"
        diagnostic = _source_diagnostic("sequoia", "failed", error=message)
        diagnostics.append(diagnostic)
        _log_seed_source_diagnostic(diagnostic)
        source_quality["sequoia"] = _source_quality("failed", error=message)

    # --- Source 5: deterministic auto candidates as richness supplement ---
    # This reuses the broader existing L1 discovery stack as a best-effort sector
    # supplement, but event/news/fundamental buckets are intentionally not admitted
    # into this committee seed builder because their historical precision was low.
    try:
        result = _safe_tool_call(
            tool_registry,
            "discover_watchlist_candidates",
            market=market,
            seed_symbols=[],
            limit=min(24, max(8, limit_per_source)),
            candidate_source="auto",
        )
        auto_candidates = result.get("candidates") if isinstance(result.get("candidates"), list) else []
        auto_steps = result.get("discovery_steps") if isinstance(result.get("discovery_steps"), list) else []
        auto_bucket_counts = {"sector_theme": 0}
        supplement_count = 0
        for cand in auto_candidates:
            if not isinstance(cand, dict):
                continue
            raw_source = str(cand.get("source") or cand.get("candidate_source") or "").strip()
            if raw_source.startswith("sector"):
                source = "sector_theme"
                default_dimension = "sector_theme"
                signal_type = "sector_theme"
            elif raw_source.startswith("alphasift"):
                source = "alphasift"
                default_dimension = "technical"
                signal_type = "alphasift_strategy"
            elif raw_source.startswith("sequoia"):
                source = "sequoia"
                default_dimension = "technical"
                signal_type = "sequoia_strategy"
            else:
                continue
            seed = _seed_from_candidate(
                cand,
                market=market,
                source=source,
                fallback_hint=str(cand.get("reason") or "discover_watchlist_candidates auto supplement"),
                default_dimension=default_dimension,
                default_signal_type=signal_type,
                freshness=str(cand.get("latest_date") or "online_or_cached"),
            )
            if seed is None:
                continue
            seed.extras["supplement_source"] = raw_source
            _collect(seed)
            auto_bucket_counts[source] = auto_bucket_counts.get(source, 0) + 1
            supplement_count += 1
        status = str(result.get("status") or ("ok" if auto_candidates else "empty")).lower()
        diagnostic = _source_diagnostic(
            "discover_watchlist_candidates_auto",
            status,
            count=supplement_count,
            error=str(result.get("error") or ""),
        )
        diagnostics.append(diagnostic)
        _log_seed_source_diagnostic(diagnostic)
        source_quality["discover_watchlist_candidates_auto"] = _source_quality(
            status,
            freshness="online_or_cached",
            error=str(result.get("error") or ""),
        )
        for bucket in ("sector_theme",):
            if bucket in source_quality:
                continue
            bucket_steps: List[Dict[str, Any]] = []
            for step in auto_steps:
                if not isinstance(step, dict):
                    continue
                step_source = str(step.get("source") or "")
                if bucket == "sector_theme" and step_source in {"get_sector_rankings", "sector_constituents"}:
                    bucket_steps.append(step)
                elif step_source == bucket:
                    bucket_steps.append(step)
            bucket_count = int(auto_bucket_counts.get(bucket, 0))
            step_statuses = [str(step.get("status") or "").lower() for step in bucket_steps]
            if bucket_count > 0:
                bucket_status = "ok"
            elif any(status == "failed" for status in step_statuses):
                bucket_status = "failed"
            elif any(status in {"partial", "timeout"} for status in step_statuses):
                bucket_status = "partial"
            else:
                bucket_status = "empty"
            bucket_error = "; ".join(str(step.get("error") or "") for step in bucket_steps if step.get("error"))
            diagnostic = _source_diagnostic(
                bucket,
                bucket_status,
                count=bucket_count,
                error=bucket_error,
                detail={"via": "discover_watchlist_candidates_auto", "step_count": len(bucket_steps)},
            )
            diagnostics.append(diagnostic)
            _log_seed_source_diagnostic(diagnostic)
            source_quality[bucket] = _source_quality(bucket_status, freshness="online_or_cached", error=bucket_error)
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        logger.debug("seed pool: discover_watchlist_candidates_auto failed: %s", exc)
        diagnostic = _source_diagnostic("discover_watchlist_candidates_auto", "failed", error=message)
        diagnostics.append(diagnostic)
        _log_seed_source_diagnostic(diagnostic)
        source_quality["discover_watchlist_candidates_auto"] = _source_quality("failed", freshness="online_or_cached", error=message)

    news_signal_diagnostic = _attach_news_signal_card_evidence(
        seeds_by_source,
        signal_date=today or trade_date,
    )
    diagnostics.append(news_signal_diagnostic)
    source_quality["news_signal_cards"] = _source_quality(
        str(news_signal_diagnostic.get("status") or "unknown"),
        freshness=_format_stockapi_date(today or trade_date),
        error=str(news_signal_diagnostic.get("error") or ""),
    )
    news_counter_diagnostic = _attach_news_counter_evidence(
        seeds_by_source,
        signal_date=today or trade_date,
    )
    diagnostics.append(news_counter_diagnostic)
    source_quality["news_counter_evidence"] = _source_quality(
        str(news_counter_diagnostic.get("status") or "unknown"),
        freshness=_format_stockapi_date(today or trade_date),
        error=str(news_counter_diagnostic.get("error") or ""),
    )
    graph_diagnostic = _attach_knowledge_graph_evidence(seeds_by_source, graph_evidence)
    diagnostics.append(graph_diagnostic)
    source_quality["knowledge_graph"] = _source_quality(
        str(graph_diagnostic.get("status") or "unknown"),
        freshness="temporal_graph",
        error=str(graph_diagnostic.get("error") or ""),
    )

    theme_momentum = build_theme_momentum_snapshot(
        hot_sectors=theme_payloads.get("hot_sectors"),
        limit_up_pool=theme_payloads.get("limit_up_pool"),
        hot_sector_leaders=theme_payloads.get("hot_sector_leaders"),
        popularity_rank=theme_payloads.get("popularity_rank"),
    )
    diagnostics.append(
        _source_diagnostic(
            "theme_momentum_snapshot",
            str(theme_momentum.get("data_quality") or "unknown"),
            count=int((theme_momentum.get("matched_counts") or {}).get("total") or 0),
            detail={
                "theme": theme_momentum.get("theme"),
                "regime": theme_momentum.get("regime"),
                "confidence": theme_momentum.get("confidence"),
                "source_status": theme_momentum.get("source_status"),
            },
        )
    )
    source_quality["theme_momentum_snapshot"] = _source_quality(
        "ok" if theme_momentum.get("regime") not in {None, "", "unknown"} else "partial",
        freshness=trade_date or today or "latest_trade_date",
    )
    _annotate_seed_buckets_with_theme(seeds_by_source, theme_momentum)

    for source, bucket in list(seeds_by_source.items()):
        seeds_by_source[source] = _dedupe_by_code(bucket)

    trunk_diagnostic = _strategy_trunk_health_diagnostic(seeds_by_source, source_quality)
    diagnostics.append(trunk_diagnostic)
    _log_seed_source_diagnostic(trunk_diagnostic)
    source_quality["strategy_trunk_health"] = _source_quality(
        str(trunk_diagnostic.get("status") or "unknown"),
        freshness="latest_local",
        error=str(trunk_diagnostic.get("error") or ""),
    )

    result_pool = _assemble_seed_pool(
        seeds_by_source,
        total_limit=total_limit,
        limit_per_source=limit_per_source,
    )
    source_counts = {}
    for item in result_pool:
        source_counts[item.source] = source_counts.get(item.source, 0) + 1
    hard_exclusion = {
        "excluded_count": int(sum(exclusion_counts.values())) + int(local_hard_exclusion.get("excluded_symbols") or 0),
        "post_source_excluded_count": sum(exclusion_counts.values()),
        "post_source_reasons": exclusion_counts,
        "local_universe": local_hard_exclusion,
    }
    logger.info(
        "seed pool built: total=%d sources=%s hard_exclusion=%s elapsed_ms=%d preview=%s",
        len(result_pool),
        source_counts,
        hard_exclusion,
        int((time.time() - started) * 1000),
        _seed_log_preview(result_pool),
    )
    return SeedPoolBuildResult(
        seeds=result_pool,
        diagnostics=diagnostics,
        hard_exclusion=hard_exclusion,
        source_quality=source_quality,
        total_limit=total_limit,
        market_regime=market_regime,
        theme_momentum=theme_momentum,
    )

def _build_daily_screener_seeds(*, trade_date: str, limit: int) -> Tuple[List[SeedItem], Dict[str, Any]]:
    """Post-close screener — SQLite-first, Tushare as lightweight supplement.

    Execution order (to minimise network calls):
    1. Load last 22 trading days from local SQLite for ALL A-shares (fast, offline).
    2. Apply pct_chg / volume_ratio / 3-day volume trend / MA5/10/20 filters entirely
       from SQLite data.  volume_ratio is approximated as today's volume divided by
       the 5-day average of the previous 5 sessions.
    3. If Tushare token is available, call daily_basic ONLY for the stocks that
       survived step 2 (typically ≤100 stocks) to get turnover_rate_f and circ_mv,
       then apply the remaining two filters.  If the call fails, skip those two
       filters and return the step-2 results with a warning.
    4. Tushare index_daily (000001.SH) is still used for the market-regime check
       (relax upper bound to 7% if Shanghai Composite up >10%).

    Filter criteria:
    1. Daily gain 3%–5% (7% if Shanghai Composite pct_chg > 10%)
    2. Volume ratio (量比) > 1  — computed from SQLite volume history
    3. Volume rising 3 consecutive trading days (including today)
    4. MA5, MA10, MA20 all trending upward (today > yesterday)
    5. Free-float turnover rate 5%–12%  — from Tushare daily_basic (optional)
    6. Circulating market cap 50亿–700亿  — from Tushare daily_basic (optional)
    """
    import os
    import sqlite3
    from pathlib import Path

    import pandas as pd

    SOURCE = "daily_screener"

    if not trade_date:
        return [], _source_diagnostic(SOURCE, "unavailable", error="trade_date not resolved")

    # ── Step 1: open local SQLite DB ──────────────────────────────────────────
    db_path = (
        os.getenv("SEQUOIA_CANDIDATE_DB_PATH")
        or os.getenv("ALPHASIFT_CANDIDATE_DB_PATH")
        or "vendor/Sequoia-X/data/sequoia_v2.db"
    )
    path = Path(db_path).expanduser()
    if not path.exists():
        return [], _source_diagnostic(SOURCE, "unavailable", error=f"stock_daily DB not found: {path}")

    try:
        with sqlite3.connect(str(path)) as conn:
            # Determine the cutoff date for the last 22 distinct trading sessions
            cutoff_row = conn.execute(
                "SELECT MIN(date) FROM (SELECT DISTINCT date FROM stock_daily ORDER BY date DESC LIMIT 22)"
            ).fetchone()
            cutoff = cutoff_row[0] if cutoff_row and cutoff_row[0] else None
            if not cutoff:
                return [], _source_diagnostic(SOURCE, "empty", detail={"reason": "stock_daily has fewer than 22 trading days"})

            hist_df = pd.read_sql(
                "SELECT symbol, date, close, volume FROM stock_daily WHERE date >= ? ORDER BY symbol, date",
                conn,
                params=[cutoff],
            )
    except Exception as exc:
        return [], _source_diagnostic(SOURCE, "failed", error=f"SQLite read error: {exc}")

    if hist_df.empty:
        return [], _source_diagnostic(SOURCE, "empty", detail={"reason": "stock_daily returned no rows"})

    for col in ("close", "volume"):
        hist_df[col] = pd.to_numeric(hist_df[col], errors="coerce")
    hist_df = hist_df.dropna(subset=["symbol", "date", "close", "volume"])
    hist_df = hist_df[hist_df["volume"] > 0]
    hist_df = hist_df.sort_values(["symbol", "date"])

    total_symbols = hist_df["symbol"].nunique()

    # ── Step 2: market regime check (Tushare index_daily, tiny call) ─────────
    upper_pct = 5.0
    try:
        from data_provider.tushare_client import get_tushare_token, query_tushare_api
        if get_tushare_token():
            idx_df = query_tushare_api(
                "index_daily",
                {"ts_code": "000001.SH", "trade_date": trade_date.replace("-", "")},
                "ts_code,trade_date,pct_chg",
                timeout=8,
            )
            if idx_df is not None and not idx_df.empty:
                sh_pct = float(pd.to_numeric(idx_df.iloc[0].get("pct_chg"), errors="coerce") or 0)
                if sh_pct > 10.0:
                    upper_pct = 7.0
    except Exception:
        pass

    # ── Step 3: SQLite-based filters (pct_chg, volume_ratio, volume trend, MA) ─
    pre_filter_candidates: List[Dict] = []

    for symbol, group in hist_df.groupby("symbol", sort=False):
        symbol = str(symbol)
        grp = group.reset_index(drop=True)

        # need at least 22 bars: MA20 (20) + 1 prev day + 1 today
        if len(grp) < 22:
            continue

        closes = grp["close"].to_numpy(dtype=float)
        volumes = grp["volume"].to_numpy(dtype=float)

        prev_close = closes[-2]
        today_close = closes[-1]
        if prev_close <= 0:
            continue

        # Filter 1: daily gain 3%–upper_pct
        pct_chg = (today_close - prev_close) / prev_close * 100.0
        if not (3.0 <= pct_chg <= upper_pct):
            continue

        # Filter 2: volume_ratio > 1  (today / 5-session average of prior 5 days)
        if len(volumes) < 6:
            continue
        avg_vol_5d = float(volumes[-6:-1].mean())
        vr = float(volumes[-1]) / avg_vol_5d if avg_vol_5d > 0 else 0.0
        if vr <= 1.0:
            continue

        # Filter 3: volume rising 3 consecutive days including today
        if not (volumes[-3] < volumes[-2] < volumes[-1]):
            continue

        # Filter 4: MA5/10/20 all upward
        ma5_t  = float(closes[-5:].mean())
        ma5_p  = float(closes[-6:-1].mean())
        ma10_t = float(closes[-10:].mean())
        ma10_p = float(closes[-11:-1].mean())
        ma20_t = float(closes[-20:].mean())
        ma20_p = float(closes[-21:-1].mean())
        if not (ma5_t > ma5_p and ma10_t > ma10_p and ma20_t > ma20_p):
            continue

        pre_filter_candidates.append({
            "symbol": symbol,
            "pct_chg": pct_chg,
            "volume_ratio": vr,
            "ma5_t": ma5_t, "ma5_p": ma5_p,
            "ma10_t": ma10_t, "ma10_p": ma10_p,
            "ma20_t": ma20_t, "ma20_p": ma20_p,
            "prev_close": prev_close,
        })

    if not pre_filter_candidates:
        return [], _source_diagnostic(
            SOURCE, "empty",
            detail={"trade_date": trade_date, "upper_pct": upper_pct,
                    "scanned_symbols": total_symbols, "reason": "no stocks passed SQLite filters"},
        )

    # ── Step 4: optional Tushare supplement — turnover_rate_f + circ_mv ──────
    # Call daily_basic only for the small set that passed SQLite filters
    tushare_lookup: Dict[str, Dict[str, float]] = {}
    tushare_used = False
    tushare_warning = ""

    pre_symbols = [c["symbol"] for c in pre_filter_candidates]
    pre_ts_codes = ",".join(
        (s + ".SH" if s.startswith(("6", "9")) else s + ".SZ") for s in pre_symbols
    )
    try:
        from data_provider.tushare_client import get_tushare_token, query_tushare_api
        if get_tushare_token():
            basic_df = query_tushare_api(
                "daily_basic",
                {"trade_date": trade_date.replace("-", ""), "ts_code": pre_ts_codes},
                "ts_code,turnover_rate_f,circ_mv",
                timeout=15,
            )
            if basic_df is not None and not basic_df.empty:
                for col in ("turnover_rate_f", "circ_mv"):
                    basic_df[col] = pd.to_numeric(basic_df[col], errors="coerce")
                basic_df["symbol"] = basic_df["ts_code"].astype(str).str.split(".").str[0]
                tushare_lookup = (
                    basic_df.set_index("symbol")[["turnover_rate_f", "circ_mv"]]
                    .to_dict("index")
                )
                tushare_used = True
    except Exception as exc:
        tushare_warning = f"daily_basic supplement skipped: {exc}"

    # ── Step 5: build SeedItems, apply turnover/circ_mv if Tushare data present ─
    seeds: List[SeedItem] = []

    for cand in pre_filter_candidates:
        symbol = cand["symbol"]
        pct_chg = cand["pct_chg"]
        vr = cand["volume_ratio"]
        prev_close = cand["prev_close"]
        ma5_t, ma5_p = cand["ma5_t"], cand["ma5_p"]
        ma10_t, ma10_p = cand["ma10_t"], cand["ma10_p"]
        ma20_t, ma20_p = cand["ma20_t"], cand["ma20_p"]

        info = tushare_lookup.get(symbol, {})
        tr = _safe_float(info.get("turnover_rate_f")) or 0.0
        circ_mv_wan = _safe_float(info.get("circ_mv")) or 0.0
        circ_yi = circ_mv_wan / 10_000.0  # 万元 → 亿元

        # Filter 5+6: only applied when Tushare data is available
        if tushare_used and symbol in tushare_lookup:
            if not (5.0 <= tr <= 12.0):
                continue
            if not (500_000.0 <= circ_mv_wan <= 7_000_000.0):  # 50亿–700亿 in 万元
                continue

        score = 50.0
        score += (pct_chg - 3.0) / max(upper_pct - 3.0, 1.0) * 10.0
        score += min(10.0, (vr - 1.0) * 4.0)
        if tushare_used and 7.0 <= tr <= 9.0:
            score += 5.0
        ma_slope = (ma5_t - ma5_p) / prev_close * 100
        score += min(5.0, ma_slope * 10)

        hint_parts = [f"涨幅{pct_chg:.1f}%", f"量比{vr:.1f}"]
        if tushare_used and symbol in tushare_lookup:
            hint_parts += [f"换手{tr:.1f}%", f"流通{circ_yi:.0f}亿"]
        hint_parts += ["均线多头", "量能连升3日"]

        seeds.append(
            SeedItem(
                code=symbol,
                name="",
                market="cn",
                source=SOURCE,  # type: ignore[arg-type]
                hint=" ".join(hint_parts),
                trigger_signals=[{
                    "signal_type": "daily_screener",
                    "pct_chg": round(pct_chg, 2),
                    "volume_ratio": round(vr, 2),
                    "turnover_rate_f": round(tr, 2) if tushare_used else None,
                    "circ_mv_yi": round(circ_yi, 1) if tushare_used else None,
                    "ma5_slope": round(ma5_t - ma5_p, 4),
                    "ma10_slope": round(ma10_t - ma10_p, 4),
                    "ma20_slope": round(ma20_t - ma20_p, 4),
                    "vol_rising_3d": True,
                    "upper_pct_limit": upper_pct,
                    "tushare_supplement": tushare_used,
                }],
                priority_score=round(min(100.0, score), 2),
                freshness=trade_date,
            )
        )

    seeds.sort(key=lambda x: (-(_safe_float(x.priority_score or 0) or 0.0), str(x.code)))
    selected = seeds[: max(1, int(limit))]

    diag_detail: Dict[str, Any] = {
        "trade_date": trade_date,
        "upper_pct_limit": upper_pct,
        "scanned_symbols": total_symbols,
        "sqlite_passed": len(pre_filter_candidates),
        "passed_all_filters": len(seeds),
        "tushare_supplement": tushare_used,
        "db_path": str(path),
    }
    if tushare_warning:
        diag_detail["tushare_warning"] = tushare_warning

    return selected, _source_diagnostic(
        SOURCE,
        "ok" if selected else "empty",
        count=len(selected),
        detail=diag_detail,
    )


def _build_local_price_volume_seeds(*, limit: int) -> Tuple[List[SeedItem], Dict[str, Any]]:
    import os
    import sqlite3
    from pathlib import Path

    import pandas as pd

    db_path = (
        os.getenv("SEQUOIA_CANDIDATE_DB_PATH")
        or os.getenv("ALPHASIFT_CANDIDATE_DB_PATH")
        or "vendor/Sequoia-X/data/sequoia_v2.db"
    )
    path = Path(db_path).expanduser()
    if not path.exists():
        return [], _source_diagnostic(
            "local_price_volume",
            "unavailable",
            error=f"stock_daily DB not found: {path}",
            detail={"db_path": str(path)},
        )

    with sqlite3.connect(str(path)) as conn:
        df = pd.read_sql(
            "SELECT symbol, date, open, high, low, close, volume, turnover FROM stock_daily",
            conn,
        )
    if df.empty:
        return [], _source_diagnostic("local_price_volume", "empty", detail={"db_path": str(path)})

    df["symbol"] = df["symbol"].astype(str).str.strip()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    for col in ("open", "high", "low", "close", "volume", "turnover"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=["symbol", "date", "open", "high", "low", "close", "volume"])
    df = df[df["symbol"].str.fullmatch(r"\d{6}", na=False)]
    df = df[df["volume"].fillna(0) > 0]
    if df.empty:
        return [], _source_diagnostic("local_price_volume", "empty", detail={"db_path": str(path)})
    df = df.sort_values(["symbol", "date"])
    latest_date = str(df["date"].max().date()) if not df.empty else ""
    market_regime = _infer_market_regime_from_daily_df(df)

    seeds: List[SeedItem] = []
    scanned = 0
    excluded_counts: Dict[str, int] = {}
    for symbol, group in df.groupby("symbol", sort=False):
        exclusion_reason = _local_daily_hard_exclusion_reason(str(symbol), group.reset_index(drop=True))
        if exclusion_reason:
            excluded_counts[exclusion_reason] = excluded_counts.get(exclusion_reason, 0) + 1
            continue
        scanned += 1
        seed = _local_price_volume_seed_from_bars(
            str(symbol),
            group.reset_index(drop=True),
            market_regime=market_regime,
        )
        if seed is not None:
            seeds.append(seed)

    seeds.sort(key=lambda item: (-(_safe_float(item.priority_score or 0.0) or 0.0), str(item.code)))
    selected = seeds[: max(1, int(limit))]
    return selected, _source_diagnostic(
        "local_price_volume",
        "ok" if selected else "empty",
        count=len(selected),
        detail={
            "universe_symbols": int(df["symbol"].nunique()),
            "scanned_symbols": scanned,
            "excluded_symbols": sum(excluded_counts.values()),
            "exclusion_reasons": excluded_counts,
            "matched_symbols": len(seeds),
            "latest_date": latest_date,
            "db_path": str(path),
            "market_regime": market_regime,
        },
    )


def _local_daily_hard_exclusion_reason(symbol: str, df: Any) -> str:
    if len(df) < LOCAL_HARD_EXCLUSION_MIN_TRADING_DAYS:
        return "new_listing_or_insufficient_history"
    recent20 = df.tail(20)
    if recent20.empty:
        return "insufficient_recent_bars"
    close = _safe_float(recent20.iloc[-1].get("close"))
    volume = _safe_float(recent20.iloc[-1].get("volume"))
    if close is None or close <= 0 or volume is None or volume <= 0:
        return "suspended_or_no_trade"
    avg_turnover = _safe_float(recent20["turnover"].mean()) if "turnover" in recent20 else None
    if avg_turnover is not None and avg_turnover > 0 and avg_turnover < LOCAL_HARD_EXCLUSION_MIN_AVG_TURNOVER:
        return "low_liquidity"
    if _has_consecutive_one_word_limits(df.tail(5)):
        return "consecutive_one_word_limit"
    return ""


def _has_consecutive_one_word_limits(df: Any) -> bool:
    if len(df) < 3:
        return False
    limit_like = 0
    ordered = df.reset_index(drop=True)
    for index in range(1, len(ordered)):
        row = ordered.iloc[index]
        prev_close = _safe_float(ordered.iloc[index - 1].get("close"))
        close = _safe_float(row.get("close"))
        high = _safe_float(row.get("high"))
        low = _safe_float(row.get("low"))
        if prev_close is None or prev_close <= 0 or close is None or high is None or low is None:
            continue
        pct = (close - prev_close) / prev_close * 100.0
        one_word = abs(high - low) / prev_close < 0.003
        if one_word and abs(pct) >= 9.5:
            limit_like += 1
    return limit_like >= 3


def _infer_market_regime_from_daily_df(df: Any) -> Dict[str, Any]:
    try:
        latest_dates = sorted(df["date"].dropna().unique())[-5:]
        if not latest_dates:
            return {"regime": "unknown", "method": "local_daily_breadth"}
        recent = df[df["date"].isin(latest_dates)].copy()
        recent = recent.sort_values(["symbol", "date"])
        recent["prev_close"] = recent.groupby("symbol")["close"].shift(1)
        recent["pct"] = (recent["close"] - recent["prev_close"]) / recent["prev_close"] * 100.0
        valid = recent.dropna(subset=["pct"])
        up_ratio = float((valid["pct"] > 0).mean()) if not valid.empty else 0.0
        avg_abs_pct = float(valid["pct"].abs().mean()) if not valid.empty else 0.0
        if up_ratio >= 0.58:
            regime = "bullish"
        elif up_ratio <= 0.42:
            regime = "bearish"
        elif avg_abs_pct <= 1.8:
            regime = "range_bound"
        else:
            regime = "neutral"
        return {
            "regime": regime,
            "method": "local_daily_breadth",
            "lookback_days": len(latest_dates),
            "up_ratio": round(up_ratio, 3),
            "avg_abs_pct": round(avg_abs_pct, 3),
        }
    except Exception as exc:
        return {"regime": "unknown", "method": "local_daily_breadth", "error": str(exc)}


def _local_price_volume_seed_from_bars(symbol: str, df: Any, *, market_regime: Optional[Dict[str, Any]] = None) -> Optional[SeedItem]:
    last = df.iloc[-1]
    prev = df.iloc[-2]
    window120 = df.tail(120)
    window60 = df.tail(60)
    window20 = df.tail(20)
    if window60.empty or window20.empty:
        return None

    close = _safe_float(last.get("close"))
    prev_close = _safe_float(prev.get("close"))
    high20 = _safe_float(window20.iloc[:-1]["high"].max()) if len(window20) > 1 else None
    high60 = _safe_float(window60.iloc[:-1]["high"].max()) if len(window60) > 1 else None
    high120 = _safe_float(window120["high"].max())
    low120 = _safe_float(window120["low"].min())
    volume = _safe_float(last.get("volume"))
    vol_ma20 = _safe_float(window20.iloc[:-1]["volume"].mean()) if len(window20) > 1 else None
    turnover = _safe_float(last.get("turnover"))
    turnover_ma20 = _safe_float(window20.iloc[:-1]["turnover"].mean()) if len(window20) > 1 else None
    high = _safe_float(last.get("high"))
    low = _safe_float(last.get("low"))
    ma20 = _safe_float(window20["close"].mean())
    ma60 = _safe_float(window60["close"].mean())
    prev_ma20 = _safe_float(window20.iloc[:-1]["close"].mean()) if len(window20) > 1 else None
    prev_ma60_window = window60.iloc[:-1].tail(60)
    prev_ma60 = _safe_float(prev_ma60_window["close"].mean()) if len(prev_ma60_window) > 1 else None
    range20 = None
    if high is not None and low is not None:
        ranges = (window20["high"] - window20["low"]) / window20["close"].replace(0, math.nan)
        range20 = _safe_float(ranges.mean() * 100)
    if close is None or prev_close is None or prev_close <= 0 or volume is None or vol_ma20 is None or vol_ma20 <= 0:
        return None

    change_pct = (close - prev_close) / prev_close * 100
    volume_ratio = volume / vol_ma20
    turnover_ratio = turnover / turnover_ma20 if turnover is not None and turnover_ma20 and turnover_ma20 > 0 else None
    amplitude = (high - low) / prev_close * 100 if high is not None and low is not None else None
    position120 = None
    if high120 is not None and low120 is not None and high120 > low120:
        position120 = (close - low120) / (high120 - low120)

    signals: List[Dict[str, Any]] = []
    if high20 is not None and close > high20 and volume_ratio >= 1.4:
        signals.append(
            _build_signal(
                dimension="technical",
                signal_type="volume_breakout_20d",
                value=round(close, 3),
                threshold=round(high20, 3),
                deviation=round(volume_ratio, 2),
                label="20日放量突破",
            )
        )
    if high60 is not None and close > high60:
        signals.append(
            _build_signal(
                dimension="technical",
                signal_type="price_breakout_60d",
                value=round(close, 3),
                threshold=round(high60, 3),
                deviation=round((close - high60) / high60 * 100, 2) if high60 else None,
                label="60日价格突破",
            )
        )
    if volume_ratio >= 2.0 and abs(change_pct) >= 2.0:
        signals.append(
            _build_signal(
                dimension="capital",
                signal_type="volume_surge",
                value=round(volume_ratio, 2),
                threshold=2.0,
                deviation=round(change_pct, 2),
                label="量能突增",
            )
        )
    if turnover_ratio is not None and turnover_ratio >= 1.8:
        signals.append(
            _build_signal(
                dimension="capital",
                signal_type="turnover_surge",
                value=round(turnover_ratio, 2),
                threshold=1.8,
                deviation=round((turnover or 0.0) - (turnover_ma20 or 0.0), 2),
                label="成交额突增",
            )
        )
    if ma20 is not None and ma60 is not None and prev_ma20 is not None and prev_ma60 is not None:
        if prev_ma20 <= prev_ma60 and ma20 > ma60:
            signals.append(
                _build_signal(
                    dimension="technical",
                    signal_type="ma20_ma60_golden_cross",
                    value=round(ma20, 3),
                    threshold=round(ma60, 3),
                    deviation=round((ma20 - ma60) / ma60 * 100, 2) if ma60 else None,
                    label="MA20/MA60 金叉",
                )
            )
        elif prev_ma20 >= prev_ma60 and ma20 < ma60:
            signals.append(
                _build_signal(
                    dimension="technical",
                    signal_type="ma20_ma60_death_cross",
                    value=round(ma20, 3),
                    threshold=round(ma60, 3),
                    deviation=round((ma20 - ma60) / ma60 * 100, 2) if ma60 else None,
                    label="MA20/MA60 死叉",
                )
            )
    if len(window20) >= 20:
        recent5_vol = _safe_float(window20.tail(5)["volume"].mean())
        recent5_amp = _safe_float(((window20.tail(5)["high"] - window20.tail(5)["low"]) / window20.tail(5)["close"].replace(0, math.nan) * 100).mean())
        prior15_amp = _safe_float(((window20.head(15)["high"] - window20.head(15)["low"]) / window20.head(15)["close"].replace(0, math.nan) * 100).mean())
        if recent5_vol is not None and vol_ma20 and recent5_amp is not None and prior15_amp is not None:
            if recent5_vol <= vol_ma20 * 0.65 and recent5_amp <= max(2.5, prior15_amp * 0.65):
                signals.append(
                    _build_signal(
                        dimension="technical",
                        signal_type="low_volume_coiling",
                        value=round(recent5_vol / vol_ma20, 2),
                        threshold=0.65,
                        deviation=round(recent5_amp, 2),
                        label="缩量蓄势",
                    )
                )
    if position120 is not None and position120 <= 0.45 and 0.5 <= change_pct <= 5.5 and volume_ratio >= 1.2:
        signals.append(
            _build_signal(
                dimension="technical",
                signal_type="low_base_turn_attempt",
                value=round(position120, 3),
                threshold=0.45,
                deviation=round(change_pct, 2),
                label="低位转强尝试",
            )
        )
    if amplitude is not None and amplitude >= 7.0 and volume_ratio >= 1.5:
        signals.append(
            _build_signal(
                dimension="technical",
                signal_type="intraday_volatility_expansion",
                value=round(amplitude, 2),
                threshold=7.0,
                deviation=round(volume_ratio, 2),
                label="波动扩张",
            )
        )
    if abs(change_pct) >= 1.5 and high is not None and low is not None:
        prev_high = _safe_float(prev.get("high"))
        prev_low = _safe_float(prev.get("low"))
        if prev_high is not None and low > prev_high * 1.005:
            signals.append(
                _build_signal(
                    dimension="news_event",
                    signal_type="gap_up",
                    value=round((low - prev_high) / prev_high * 100, 2),
                    threshold=1.5,
                    deviation=round(volume_ratio, 2),
                    label="跳空高开缺口",
                )
            )
        elif prev_low is not None and high < prev_low * 0.995:
            signals.append(
                _build_signal(
                    dimension="news_event",
                    signal_type="gap_down",
                    value=round((high - prev_low) / prev_low * 100, 2),
                    threshold=-1.5,
                    deviation=round(volume_ratio, 2),
                    label="跳空低开缺口",
                )
            )

    if not signals:
        return None

    dimension_count = len({signal.get("dimension") for signal in signals})
    raw_score = 58.0 + min(18.0, max(0.0, volume_ratio - 1.0) * 5.0) + min(12.0, abs(change_pct) * 1.2)
    if dimension_count >= 2:
        raw_score += 8.0
    if dimension_count >= 3:
        raw_score += 5.0
    if position120 is not None and position120 <= 0.45:
        raw_score += 4.0
    if turnover is not None and turnover >= 100_000_000:
        raw_score += 3.0
    regime = str((market_regime or {}).get("regime") or "")
    if regime == "bullish" and any(signal.get("signal_type") in {"volume_breakout_20d", "price_breakout_60d"} for signal in signals):
        raw_score += 3.0
    elif regime == "bearish" and change_pct > 0 and any(signal.get("signal_type") in {"low_base_turn_attempt", "low_volume_coiling"} for signal in signals):
        raw_score += 4.0
    elif regime == "range_bound" and any(signal.get("signal_type") in {"low_volume_coiling", "intraday_volatility_expansion"} for signal in signals):
        raw_score += 3.0
    priority_score = _compress_seed_priority_score(raw_score)
    hint = "；".join(str(signal.get("label") or signal.get("signal_type")) for signal in signals[:4])
    metrics = {
        "change_pct": round(change_pct, 3),
        "volume_ratio": round(volume_ratio, 3),
        "turnover_ratio": round(turnover_ratio, 3) if turnover_ratio is not None else None,
        "turnover": turnover,
        "position_120d": round(position120, 3) if position120 is not None else None,
        "amplitude_pct": round(amplitude, 3) if amplitude is not None else None,
        "market_regime": regime or "unknown",
        "priority_score_raw": round(raw_score, 3),
        "priority_score": priority_score,
        "score_kind": "seed_recall_priority",
    }
    return SeedItem(
        code=symbol,
        name=symbol,
        market="cn",
        source="local_price_volume",
        hint=hint,
        trigger_signals=signals,
        priority_score=priority_score,
        freshness=str(last.get("date").date()) if hasattr(last.get("date"), "date") else str(last.get("date") or "latest_local"),
        context_hint="本地日线全市场价量异常扫描命中，不依赖在线接口。",
        extras={"metrics": metrics},
    )


def _extract_worth(raw_item: Dict[str, Any]) -> bool:
    """从 LLM 返回的 decision 字典中提取 keep/reject 意图。

    接受常见变体字段名，避免因 LLM 返回 decision/accept/keep 等非标准 key
    而静默把所有种子判为 reject。字段全缺时默认保留（宁可多不少）。
    """
    for key in ("worth_deep_analysis", "decision", "accept", "keep", "include", "selected"):
        val = raw_item.get(key)
        if val is None:
            continue
        if isinstance(val, bool):
            return val
        if isinstance(val, (int, float)):
            return bool(val)
        if isinstance(val, str):
            return val.strip().lower() in ("true", "yes", "keep", "accept", "1", "include", "selected")
    return True  # 字段全缺默认保留


def _seed_for_gate(seed: SeedItem) -> Dict[str, Any]:
    dimensions = sorted(
        {
            str(signal.get("dimension") or "")
            for signal in (seed.trigger_signals or [])
            if isinstance(signal, dict) and str(signal.get("dimension") or "").strip()
        }
    )
    return {
        "code": seed.code,
        "name": seed.name,
        "source": seed.source,
        "hint": seed.hint,
        "priority_score": seed.priority_score,
        "freshness": seed.freshness,
        "dimensions": dimensions,
        "trigger_signals": (seed.trigger_signals or [])[:5],
        "context_hint": seed.context_hint,
    }


def _extract_json_object(text: str) -> Dict[str, Any]:
    raw = str(text or "").strip()
    if not raw:
        return {}
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, flags=re.DOTALL)
    if fenced:
        raw = fenced.group(1).strip()
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        start = raw.find("{")
        end = raw.rfind("}")
        if start >= 0 and end > start:
            parsed = json.loads(raw[start : end + 1])
            return parsed if isinstance(parsed, dict) else {}
    return {}

def _humanize_signal_detail(signal: Dict[str, Any]) -> str:
    """Convert structured signal {value, threshold, deviation} into readable Chinese text."""
    sig_type = str(signal.get("signal_type") or "")
    v = signal.get("value")
    t = signal.get("threshold")
    d = signal.get("deviation")
    label = str(signal.get("label") or "")

    def _fmt(x: Any, decimals: int = 2) -> str:
        if x is None:
            return "--"
        if isinstance(x, dict):
            return ";".join(f"{k}={v}" for k, v in list(x.items())[:4])
        try:
            return f"{float(x):,.{decimals}f}"
        except (TypeError, ValueError):
            return str(x)

    def _yi(x: Any) -> str:
        if x is None:
            return "--"
        if isinstance(x, dict):
            return ";".join(f"{k}={v}" for k, v in list(x.items())[:4])
        try:
            return f"{float(x) / 1e8:.2f}亿"
        except (TypeError, ValueError):
            return str(x)

    if sig_type == "volume_breakout_20d":
        return f"收盘价 {_fmt(v)} 突破 20 日高点 {_fmt(t)}，量比 {_fmt(d, 1)}"
    if sig_type == "price_breakout_60d":
        return f"收盘价 {_fmt(v)} 突破 60 日高点 {_fmt(t)}（涨幅 {_fmt(d, 1)}%）"
    if sig_type == "volume_surge":
        return f"量比 {_fmt(v, 1)} 倍（阈值 {_fmt(t, 1)}），涨跌幅 {_fmt(d, 1)}%"
    if sig_type == "turnover_surge":
        return f"成交额达到 20 日均值 {_fmt(v, 1)} 倍（阈值 {_fmt(t, 1)}），超出 {_yi(d)}"
    if sig_type == "intraday_volatility_expansion":
        return f"日内振幅 {_fmt(v, 1)}%（阈值 {_fmt(t, 1)}%），量比 {_fmt(d, 1)}"
    if sig_type == "gap_up":
        return f"跳空缺口 {_fmt(v, 1)}%（阈值 {_fmt(t, 1)}%），量比 {_fmt(d, 1)}"
    if sig_type == "gap_down":
        return f"向下跳空 {_fmt(v, 1)}%（阈值 {_fmt(t, 1)}%），量比 {_fmt(d, 1)}"
    if sig_type == "ma20_ma60_golden_cross":
        return f"MA20（{_fmt(v)}）上穿 MA60（{_fmt(t)}），偏离 {_fmt(d, 1)}%"
    if sig_type == "ma20_ma60_death_cross":
        return f"MA20（{_fmt(v)}）下穿 MA60（{_fmt(t)}），偏离 {_fmt(d, 1)}%"
    if sig_type == "low_volume_coiling":
        return f"近 5 日成交量仅为 20 日均量的 {_fmt(v, 0)}%，振幅收窄至 {_fmt(d, 1)}%"
    if sig_type == "low_base_turn_attempt":
        return f"120 日区间位置 {_fmt(v, 0)}%（低于 45%），涨幅 {_fmt(d, 1)}%，量比 ≥1.2"
    if sig_type == "low_base_structure":
        return f"低位结构评分 {_fmt(v, 1)}（阈值 {_fmt(t, 1)}）"
    if sig_type == "turnover_repair":
        return f"换手修复信号：当前 {_fmt(v, 1)}（阈值 {_fmt(t, 1)}）"
    if sig_type == "limit_up":
        return f"涨停，涨幅 {_fmt(v, 1)}%"
    if sig_type == "hot_rank":
        return f"热度排名第 {_fmt(v, 0)}"
    if "net_inflow" in sig_type:
        direction = "流入" if (v or 0) >= 0 else "流出"
        return f"主力资金净{direction} {_yi(v)}（阈值 {_yi(t)}）"
    if "turnover" in sig_type and "rate" not in sig_type:
        return f"成交额 {_yi(v)}"
    if "northbound" in sig_type:
        return f"北向资金 {_yi(v)}"
    if "margin_financing" in sig_type:
        return f"融资余额 {_yi(v)}"
    if "block_trade" in sig_type:
        return f"大宗交易 {_yi(v)}"
    if "dragon_tiger" in sig_type:
        if "turnover" in sig_type:
            return f"龙虎榜成交额 {_yi(v)}"
        return f"登上龙虎榜"
    if "daily_basic_volume_ratio" in sig_type:
        return f"量比 {_fmt(v, 1)}（阈值 {_fmt(t, 1)}）"
    if "daily_basic_turnover_rate" in sig_type:
        return f"换手率 {_fmt(v, 1)}%（阈值 {_fmt(t, 1)}%）"
    if "valuation_liquidity_balance" in sig_type:
        if isinstance(v, dict):
            pe_s = f"PE={_fmt(v.get('pe'), 1)}" if v.get("pe") is not None else ""
            pb_s = f"PB={_fmt(v.get('pb'), 2)}" if v.get("pb") is not None else ""
            tr_s = f"换手={_fmt(v.get('turnover_rate'), 2)}%" if v.get("turnover_rate") is not None else ""
            return "；".join(s for s in [pe_s, pb_s, tr_s] if s) or "估值/流动性平衡"
        return f"估值流动性平衡分 {_fmt(v, 1)}"
    if "growth_quality_value" in sig_type:
        if isinstance(v, dict):
            rg = v.get("revenue_growth")
            pg = v.get("profit_growth")
            parts_g = []
            if rg is not None:
                parts_g.append(f"营收增速={_fmt(rg, 1)}%")
            if pg is not None:
                parts_g.append(f"利润增速={_fmt(pg, 1)}%")
            return "；".join(parts_g) if parts_g else "成长改善"
        return f"成长质量评分 {_fmt(v, 1)}（阈值 {_fmt(t, 1)}）"
    if v is not None and isinstance(v, str):
        return str(v)
    parts = []
    if v is not None:
        parts.append(f"当前值 {_fmt(v)}")
    if t is not None:
        parts.append(f"阈值 {_fmt(t)}")
    if d is not None:
        parts.append(f"偏离 {_fmt(d)}")
    return "；".join(parts) if parts else (label or "暂无详情")


def _seed_to_candidate_payload(seed: SeedItem) -> Dict[str, Any]:
    dimensions: List[Dict[str, Any]] = []
    for signal in seed.trigger_signals or []:
        if not isinstance(signal, dict):
            continue
        dimension = str(signal.get("dimension") or "strategy").strip() or "strategy"
        label = str(signal.get("label") or signal.get("signal_type") or dimension).strip()
        detail = _humanize_signal_detail(signal)
        dimensions.append({
            "dimension": dimension,
            "label": label,
            "detail": detail,
        })
    recall_sources = seed.extras.get("recall_sources") if isinstance(seed.extras, dict) else None
    metrics = dict(seed.extras.get("metrics", {}) if isinstance(seed.extras, dict) else {})
    theme_profile = (
        seed.theme_profile
        if isinstance(getattr(seed, "theme_profile", None), dict)
        else (seed.extras.get("theme_profile") if isinstance(seed.extras, dict) else None)
    )
    source_diagnostics = dict(metrics.get("source_diagnostics") or {})
    source_diagnostics.update({
        "source": seed.source,
        "priority_score": seed.priority_score,
        "priority_score_raw": metrics.pop("priority_score_raw", None),
        "score_kind": metrics.pop("score_kind", "seed_recall_priority"),
        "note": "source-local recall diagnostic only; not comparable across seed sources",
    })
    metrics.pop("priority_score", None)
    metrics["source_diagnostics"] = {key: value for key, value in source_diagnostics.items() if value is not None}
    return {
        "code": seed.code,
        "name": seed.name or seed.code,
        "market": seed.market,
        "source": seed.source,
        "candidate_source": "llm_expert_committee_seed_pool",
        "reason": seed.context_hint or seed.hint,
        "reason_dimensions": dimensions[:8],
        "recall_sources": list(recall_sources or [seed.source]),
        "matched_strategies": seed.extras.get("matched_strategies", []) if isinstance(seed.extras, dict) else [],
        "strategy_tags": seed.extras.get("strategy_tags", []) if isinstance(seed.extras, dict) else [],
        "trigger_signals": seed.trigger_signals,
        "freshness": seed.freshness,
        "context_hint": seed.context_hint,
        "theme_profile": theme_profile if isinstance(theme_profile, dict) else None,
        "metrics": metrics,
        "seed_gate": seed.extras.get("seed_gate") if isinstance(seed.extras, dict) else None,
    }


def _build_low_base_structure_seeds(*, limit: int) -> List[SeedItem]:
    import os
    import sqlite3
    from pathlib import Path

    import pandas as pd

    db_path = (
        os.getenv("SEQUOIA_CANDIDATE_DB_PATH")
        or os.getenv("ALPHASIFT_CANDIDATE_DB_PATH")
        or "vendor/Sequoia-X/data/sequoia_v2.db"
    )
    path = Path(db_path).expanduser()
    if not path.exists():
        return []

    with sqlite3.connect(str(path)) as conn:
        df = pd.read_sql(
            "SELECT symbol, date, open, high, low, close, volume, turnover FROM stock_daily",
            conn,
        )
    if df.empty:
        return []

    df["symbol"] = df["symbol"].astype(str).str.strip()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    for col in ("open", "high", "low", "close", "volume", "turnover"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=["symbol", "date", "open", "high", "low", "close"])
    df = df[df["symbol"].str.fullmatch(r"\d{6}", na=False)]
    df = df.sort_values(["symbol", "date"])

    seeds: List[SeedItem] = []
    for symbol, group in df.groupby("symbol", sort=False):
        if len(group) < 80:
            continue
        seed = _low_base_seed_from_bars(str(symbol), group.reset_index(drop=True))
        if seed is not None:
            seeds.append(seed)
        if len(seeds) >= max(1, int(limit)):
            break
    return seeds


def _low_base_seed_from_bars(symbol: str, df: Any) -> Optional[SeedItem]:
    last = df.iloc[-1]
    window120 = df.tail(120)
    window60 = df.tail(60)
    window30 = df.tail(30)
    window20 = df.tail(20)
    if window120.empty or window60.empty or window30.empty or window20.empty:
        return None

    current_close = _safe_float(last["close"])
    high120 = _safe_float(window120["high"].max())
    low120 = _safe_float(window120["low"].min())
    if current_close is None or high120 is None or low120 is None or high120 <= low120:
        return None

    relative_position = (current_close - low120) / (high120 - low120)
    if relative_position > 0.65:
        return None

    prior_high = _safe_float(window60.iloc[:-1]["high"].max()) if len(window60) > 1 else None
    if prior_high is None or prior_high <= 0:
        return None

    test_threshold = prior_high * 0.985
    attack_days = window20[window20["high"] >= test_threshold]
    if len(attack_days) < 2:
        return None

    retreat_pct = (
        (attack_days["high"] - attack_days["close"]).abs() / attack_days["high"].replace(0, math.nan) * 100
    ).fillna(999)
    if (retreat_pct > 5.0).sum() >= len(attack_days):
        return None

    turnover_mean = _safe_float(window20["turnover"].mean())
    latest_turnover = _safe_float(last.get("turnover"))
    if turnover_mean is None or latest_turnover is None or latest_turnover < turnover_mean * 0.8:
        return None

    hint = (
        f"120日位置={relative_position:.2f}；"
        f"近20日试探压力位{len(attack_days)}次；"
        f"前高≈{prior_high:.2f}"
    )
    return SeedItem(
        code=symbol,
        name=symbol,
        market="cn",
        source="low_base_structure",
        hint=hint,
        trigger_signals=[
            _build_signal(
                dimension="technical",
                signal_type="low_base_structure",
                value=round(relative_position, 3),
                threshold=0.65,
                deviation=len(attack_days),
                label="低位结构试探",
            ),
            _build_signal(
                dimension="capital",
                signal_type="turnover_repair",
                value=round(latest_turnover, 2) if latest_turnover is not None else None,
                threshold=round(turnover_mean * 0.8, 2) if turnover_mean is not None else None,
                deviation=round(latest_turnover / turnover_mean, 2) if turnover_mean and latest_turnover is not None else None,
                label="量能修复",
            ),
        ],
        priority_score=74.0 + min(10.0, len(attack_days) * 2.0) + max(0.0, (0.65 - relative_position) * 10.0),
        freshness=str(last.get("date").date()) if hasattr(last.get("date"), "date") else str(last.get("date") or "latest_local"),
        context_hint="低位结构扫描命中，用于保障 early_turn 专家看到低位启动样本。",
        extras={
            "metrics": {
                "position_120d": round(relative_position, 3),
                "attack_days_20d": int(len(attack_days)),
                "prior_high": round(prior_high, 3),
                "turnover_ratio": round(latest_turnover / turnover_mean, 3) if turnover_mean and latest_turnover is not None else None,
            }
        },
    )


def run_committee_discovery(
    *,
    market: str,
    seed_symbols: Sequence[str],
    limit: int,
    tool_registry: Any,
    llm_adapter: Any,
    today: Optional[str] = None,
    deterministic_fn: Optional[Callable[..., Dict[str, Any]]] = None,  # kept for test injection; not used in production
    tool_decls: Optional[Sequence[Dict[str, Any]]] = None,
    overall_timeout_s: float = CommitteeOverallTimeoutSeconds,
    prebuilt_seeds: Optional[Sequence[SeedItem]] = None,
    seed_pool_result: Optional[SeedPoolBuildResult] = None,
    enable_seed_gate: bool = True,
    seed_fact_tools: Optional[Sequence[str]] = None,
    seed_fact_max_workers: int = 12,
    seed_fact_tool_timeout_seconds: float = 30.0,
    per_seed_timeout_budget_s: Optional[float] = None,
    desk_row_concurrency: int = 3,
    momentum_gain5d_gate_enabled: bool = False,
    veto_gate_enabled: bool = False,
    veto_enforce_liquidity: bool = False,
    veto_violent_outflow_threshold: Optional[float] = None,
    veto_breakdown_accel_threshold: Optional[float] = None,
    sector_flow_enabled: bool = False,
    sector_flow_cache_dir: Optional[str] = None,
    counter_evidence_veto_enabled: bool = False,
    valuation_fact_enabled: bool = False,
    valuation_cache_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Run the LLM expert committee and return a discover-compatible payload.

    Args:
        market: Market code (currently only "cn" is fully supported).
        seed_symbols: User-provided seed codes; used only if prebuilt_seeds is None.
        limit: Unused in LLM-only mode; kept for API compatibility.
        tool_registry: Tool registry (dict[str, callable]) compatible with BaseExpert.
        llm_adapter: Either an ``LLMCallable``-shaped function or an object
            with ``.chat(messages, tools=...)``.
        today: Optional ``YYYYMMDD`` date string passed to the capital expert
            prompt for trading-date binding.
        deterministic_fn: Deprecated; kept only for test injection compatibility.
            No longer called in the production path.
        tool_decls: OpenAI-style tool declarations passed to the LLM. When
            omitted, an empty list is used (the LLM will not be able to
            invoke tools — useful for tests).
        overall_timeout_s: Soft wall-clock budget for the LLM expert.
        prebuilt_seeds: Pre-built seed pool (SeedItem list). When provided,
            seed_symbols is ignored. Use this to pass a multi-source seed pool
            built by the caller before entering committee mode.
        seed_pool_result: Optional rich seed-pool build result carrying source
            diagnostics and quality metadata. Prefer this over prebuilt_seeds.
        enable_seed_gate: Whether to run the no-tool LLM noise gate before
            dimension experts. Gate failure falls back to deterministic seeds.
        momentum_gain5d_gate_enabled: Legacy A/B switch. When False (default),
            ``gain_5d`` is a FactSheet fact and does not gate momentum-desk entry.
        veto_gate_enabled: Wire the deterministic red-line veto before desks.
            Default False keeps the pre-wiring candidate flow unchanged.
        veto_enforce_liquidity: Treat ``liquidity_ok is False`` as a red line
            when the veto gate is enabled. Default False matches the conservative
            ``veto_gate`` contract (liquidity never vetoes by default).
        veto_violent_outflow_threshold / veto_breakdown_accel_threshold: Optional
            FactSheet soft red-line thresholds; ``None`` keeps them inert.
        counter_evidence_veto_enabled: When True, candidates whose typed
            counter-evidence is ``veto_eligible`` are removed after allocation.
            Default False = record-only (facts enter payload, ranking untouched).
        valuation_fact_enabled: Attach FAC-03 valuation percentile facts after
            allocation (display only; never enters desks, ranking or vetoes).
            Default False keeps the flow byte-identical.
        valuation_cache_dir: Local ``factor_eval_cache`` directory; empty uses
            ``data/factor_eval_cache``. Missing files stay ``None`` (no network).
    """

    started = time.time()
    market_value = (market or "cn").strip().lower() or "cn"

    # Keep the deterministic shared seed pool as provenance only. The three
    # thesis desks are the candidate gate; if they do not produce candidates,
    # downstream stages must see a real failure instead of a seed fallback.
    deterministic_payload: Dict[str, Any] = {
        "status": "ok",
        "market": market_value,
        "candidates": [],
        "candidate_count": 0,
        "candidate_source": "llm_expert_committee",
        "discovery_steps": [],
        "next_required_tools": [],
    }

    build_result: Optional[SeedPoolBuildResult] = seed_pool_result
    if build_result is not None:
        seeds = list(build_result.seeds)
    elif prebuilt_seeds is not None:
        seeds = list(prebuilt_seeds)
    else:
        seeds = _to_seed_items(seed_symbols, market_value)
    summary_total_limit = int(
        getattr(build_result, "total_limit", None)
        or len(seeds)
        or limit
        or SEED_BUILD_LIMIT
    )
    deterministic_payload["seed_pool_summary"] = _seed_pool_summary(seeds, total_limit=summary_total_limit)
    if build_result is not None:
        deterministic_payload["seed_pool_diagnostics"] = build_result.diagnostics
        deterministic_payload["seed_pool_hard_exclusion"] = build_result.hard_exclusion
        deterministic_payload["seed_source_quality"] = build_result.source_quality
        deterministic_payload["seed_market_regime"] = build_result.market_regime
        deterministic_payload["theme_momentum"] = build_result.theme_momentum
    deterministic_payload["candidates"] = []
    deterministic_payload["candidate_count"] = 0
    logger.info(
        "committee discovery seeds prepared: count=%d sources=%s build_diagnostics=%d preview=%s",
        len(seeds),
        _seed_source_counts(seeds),
        len(build_result.diagnostics) if build_result is not None else 0,
        _seed_log_preview(seeds),
    )

    prompt_variables: Dict[str, Any] = {
        "seed_codes": ",".join(item.code for item in seeds),
    }
    if today:
        prompt_variables["today"] = today

    try:
        llm_callable = _coerce_llm_callable(llm_adapter)
        budget_remaining = max(0.0, overall_timeout_s - (time.time() - started))
        if budget_remaining <= 0:
            raise TimeoutError("committee overall_timeout_s exhausted before experts ran")

        regime = build_result.market_regime if build_result is not None else "unknown"
        thesis_result = run_thesis_desk_committee(
            market=market_value,
            seed_symbols=[],
            tool_registry=tool_registry,
            llm_adapter=llm_callable,
            regime=regime,
            today=today,
            tool_decls=tool_decls,
            overall_timeout_s=budget_remaining,
            seed_pool_result=build_result,
            prebuilt_seeds=seeds if build_result is None else None,
            seed_fact_tools=seed_fact_tools,
            seed_fact_max_workers=seed_fact_max_workers,
            seed_fact_tool_timeout_seconds=seed_fact_tool_timeout_seconds,
            per_seed_timeout_budget_s=per_seed_timeout_budget_s,
            desk_row_concurrency=desk_row_concurrency,
            momentum_gain5d_gate_enabled=momentum_gain5d_gate_enabled,
            veto_gate_enabled=veto_gate_enabled,
            veto_enforce_liquidity=veto_enforce_liquidity,
            veto_violent_outflow_threshold=veto_violent_outflow_threshold,
            veto_breakdown_accel_threshold=veto_breakdown_accel_threshold,
            sector_flow_enabled=sector_flow_enabled,
            sector_flow_cache_dir=sector_flow_cache_dir,
            valuation_fact_enabled=valuation_fact_enabled,
            valuation_cache_dir=valuation_cache_dir,
            counter_evidence_veto_enabled=counter_evidence_veto_enabled,
        )
        # Merge thesis result into payload while preserving seed-pool diagnostics.
        # Empty desk output is a hard candidate-discovery failure, not permission
        # to promote raw seeds into L1 candidates.
        thesis_candidates = thesis_result.get("candidates")
        if not isinstance(thesis_candidates, list):
            thesis_candidates = []
        _SKIP_MERGE = {"market", "status", "candidates", "candidate_count"}
        for k, v in thesis_result.items():
            if k not in _SKIP_MERGE:
                deterministic_payload[k] = v
        if thesis_candidates:
            deterministic_payload["candidates"] = thesis_candidates
            deterministic_payload["candidate_count"] = len(thesis_candidates)
            if thesis_result.get("status") in {"partial", "failed"}:
                deterministic_payload["status"] = str(thesis_result.get("status"))
        else:
            deterministic_payload["candidates"] = []
            deterministic_payload["candidate_count"] = 0
            deterministic_payload["status"] = "failed"
            deterministic_payload["discovery_steps"] = [
                *(deterministic_payload.get("discovery_steps") or []),
                {
                    "source": "thesis_desk_committee",
                    "status": "failed",
                    "dimension": "committee",
                    "error": "thesis_desk_committee returned no candidates",
                    "fallback": False,
                },
            ]
            deterministic_payload["llm_expert_committee"] = {
                "status": "failed",
                "seed_count": len(seeds),
                "candidate_count": 0,
                "degraded": False,
                "dimensions_covered": [],
                "delegate": "thesis_desk_committee",
                "error": "thesis_desk_committee returned no candidates",
                "fallback": False,
            }
            deterministic_payload["thesis_desk_committee"] = {
                "status": "failed",
                "candidate_count": 0,
                "degraded": False,
                "diagnostics": thesis_result.get("thesis_desk_diagnostics") or [],
                "recall_total_in": thesis_result.get("recall_total_in"),
                "recall_total_kept": thesis_result.get("recall_total_kept"),
                "elapsed_ms": thesis_result.get("thesis_desk_committee_elapsed_ms"),
                "error": "thesis_desk_committee returned no candidates",
                "fallback": False,
            }
            deterministic_payload["candidate_source"] = "llm_expert_committee"
            deterministic_payload["committee_elapsed_ms"] = int((time.time() - started) * 1000)
            return deterministic_payload
        # Backward-compat key so callers checking "llm_expert_committee" still see a result
        deterministic_payload["llm_expert_committee"] = {
            "status": thesis_result.get("status", "ok"),
            "seed_count": len(seeds),
            "candidate_count": len(thesis_candidates),
            "degraded": bool(thesis_result.get("degraded")) or thesis_result.get("status") == "partial",
            "dimensions_covered": [
                "early_turn_desk",
                "momentum_desk",
                "quality_repair_desk",
                "theme_catalyst_desk",
            ],
            "delegate": "thesis_desk_committee",
            "partial_errors": thesis_result.get("partial_errors") or [],
        }
        deterministic_payload["thesis_desk_committee"] = {
            "status": thesis_result.get("status", "ok"),
            "candidate_count": len(thesis_candidates),
            "degraded": bool(thesis_result.get("degraded")) or thesis_result.get("status") == "partial",
            "diagnostics": thesis_result.get("thesis_desk_diagnostics") or [],
            "recall_total_in": thesis_result.get("recall_total_in"),
            "recall_total_kept": thesis_result.get("recall_total_kept"),
            "elapsed_ms": thesis_result.get("thesis_desk_committee_elapsed_ms"),
            "partial_errors": thesis_result.get("partial_errors") or [],
        }
        deterministic_payload["candidate_source"] = "llm_expert_committee"
    except Exception as exc:
        tb = traceback.format_exc()
        logger.warning("committee failed before packet merge: %s\n%s", exc, tb)
        steps = deterministic_payload.get("discovery_steps") or []
        deterministic_payload["discovery_steps"] = [
            *steps,
            {
                "source": "llm_expert_committee",
                "status": "failed",
                "dimension": "committee",
                "error": str(exc),
                "traceback": tb,
            },
        ]
        deterministic_payload["llm_expert_committee"] = {
            "status": "failed",
            "error": str(exc),
            "traceback": tb,
            "dimensions_covered": [],
        }
        deterministic_payload["thesis_desk_committee"] = {
            "status": "failed",
            "error": str(exc),
            "traceback": tb,
            "candidate_count": 0,
            "diagnostics": [],
        }
        deterministic_payload["candidate_source"] = "llm_expert_committee"
        deterministic_payload["status"] = "failed"
        deterministic_payload["candidates"] = []
        deterministic_payload["candidate_count"] = 0

    deterministic_payload["committee_elapsed_ms"] = int((time.time() - started) * 1000)
    return deterministic_payload


def run_thesis_desk_committee(
    *,
    market: str,
    seed_symbols: Sequence[str],
    tool_registry: Any,
    llm_adapter: Any,
    regime: Any = "unknown",
    today: Optional[str] = None,
    tool_decls: Optional[Sequence[Dict[str, Any]]] = None,
    overall_timeout_s: float = CommitteeOverallTimeoutSeconds,
    prebuilt_seeds: Optional[Sequence[SeedItem]] = None,
    seed_pool_result: Optional[SeedPoolBuildResult] = None,
    coarse_cap: int = 120,
    total_slots: int = 8,
    pick_top_n: int = 5,
    desk_fallback_supplement_n: int = 10,
    allocation_json: Optional[str] = None,
    backfill_rules_json: Optional[str] = None,
    backfill_max: int = 3,
    seed_fact_tools: Optional[Sequence[str]] = None,
    seed_fact_max_workers: int = 12,
    seed_fact_tool_timeout_seconds: float = 30.0,
    per_seed_timeout_budget_s: Optional[float] = None,
    desk_row_concurrency: int = 3,
    momentum_gain5d_gate_enabled: bool = False,
    veto_gate_enabled: bool = False,
    veto_enforce_liquidity: bool = False,
    veto_violent_outflow_threshold: Optional[float] = None,
    veto_breakdown_accel_threshold: Optional[float] = None,
    sector_flow_enabled: bool = False,
    sector_flow_cache_dir: Optional[str] = None,
    valuation_fact_enabled: bool = False,
    valuation_cache_dir: Optional[str] = None,
    counter_evidence_veto_enabled: bool = False,
) -> Dict[str, Any]:
    """Run P4 thesis-desk committee and return a discover-compatible payload.

    Flow: build_recall_pool → [EarlyTurn|Momentum|QualityRepair|ThemeCatalyst] desks
    (parallel) → aggregate_desk_picks → allocate_slots → payload.

    The returned dict has the same top-level shape as run_committee_discovery
    but carries candidate_source="thesis_desk_committee".
    """
    from src.agent.candidate_experts_v2.aggregator import (
        aggregate_desk_picks,
        allocate_slots,
        _parse_allocation,
    )
    from src.agent.candidate_experts_v2.experts.early_turn_desk import EarlyTurnDeskExpert
    from src.agent.candidate_experts_v2.experts.momentum_desk import MomentumDeskExpert
    from src.agent.candidate_experts_v2.experts.quality_repair_desk import QualityRepairDeskExpert
    from src.agent.candidate_experts_v2.experts.theme_catalyst_desk import ThemeCatalystDeskExpert
    from src.agent.candidate_experts_v2.recall import build_recall_pool
    from src.agent.candidate_experts_v2.seed_facts import (
        build_seed_fact_packets_parallel,
        compact_seed_fact_packets_for_model,
        summarize_seed_fact_packets,
    )

    started = time.time()
    market_value = (market or "cn").strip().lower() or "cn"
    regime_key = _market_regime_key(regime)
    tdecls = list(tool_decls or [])

    payload: Dict[str, Any] = {
        "status": "ok",
        "market": market_value,
        "candidates": [],
        "candidate_count": 0,
        "candidate_source": "thesis_desk_committee",
        "discovery_steps": [],
        "next_required_tools": [],
    }

    # ── Step 1: build recall pool ────────────────────────────────────────
    build_result: Optional[SeedPoolBuildResult] = seed_pool_result
    seed_symbols_list = list(seed_symbols or [])
    try:
        recall_result = build_recall_pool(
            market=market_value,
            seed_symbols=seed_symbols_list,
            tool_registry=tool_registry,
            today=today,
            coarse_cap=coarse_cap,
            prebuilt_pool=build_result,
            violent_outflow_threshold=veto_violent_outflow_threshold,
            breakdown_accel_threshold=veto_breakdown_accel_threshold,
            hard_risk_allow_online=True,
        )
        rows: List[FeatureRow] = recall_result.rows
        payload["recall_diagnostics"] = recall_result.diagnostics
        payload["recall_sources"] = recall_result.sources
        payload["recall_total_in"] = recall_result.total_in
        payload["recall_total_kept"] = recall_result.total_kept

        from src.agent.candidate_experts_v2.hard_risk import summarize_hard_risk

        hard_risk_summary = summarize_hard_risk([row.fact_sheet for row in rows])
        payload["hard_risk_summary"] = hard_risk_summary
    except Exception as exc:
        tb = traceback.format_exc()
        logger.warning("thesis_desk_committee: recall failed: %s\n%s", exc, tb)
        payload["status"] = "failed"
        payload["error"] = f"recall failed: {exc}"
        payload["traceback"] = tb
        payload["thesis_desk_committee_elapsed_ms"] = int((time.time() - started) * 1000)
        return payload

    if not rows:
        logger.warning("thesis_desk_committee: recall pool empty")
        payload["status"] = "failed"
        payload["error"] = "recall pool empty"
        payload["thesis_desk_committee_elapsed_ms"] = int((time.time() - started) * 1000)
        return payload

    # ── Step 2: build shared seed facts before desks ─────────────────────
    seed_fact_packets = build_seed_fact_packets_parallel(
        rows,
        tool_registry=tool_registry,
        tools=seed_fact_tools,
        max_workers=seed_fact_max_workers,
        tool_timeout_seconds=seed_fact_tool_timeout_seconds,
    )
    packet_by_code = {packet.code: packet for packet in seed_fact_packets}
    for row in rows:
        row.seed_fact = packet_by_code.get(row.code)
    seed_fact_summary = summarize_seed_fact_packets(seed_fact_packets)
    payload["seed_fact_summary"] = seed_fact_summary
    payload["seed_fact_packets"] = compact_seed_fact_packets_for_model(
        seed_fact_packets,
        limit=len(seed_fact_packets),
    )
    payload["discovery_steps"].append(
        {
            "source": "seed_facts",
            "status": "ok" if seed_fact_summary.get("ok") else "partial",
            "dimension": "pre_desk_facts",
            "total": seed_fact_summary.get("total"),
            "ok": seed_fact_summary.get("ok"),
            "partial": seed_fact_summary.get("partial"),
            "failed": seed_fact_summary.get("failed"),
            "elapsed_ms": seed_fact_summary.get("elapsed_ms"),
            "packets_ref": "seed_facts.json",
        }
    )

    # ── Step 2.5: deterministic red-line veto (default off) ──────────────
    vetoed_rows: List[Dict[str, Any]] = []
    if veto_gate_enabled:
        from src.agent.candidate_experts_v2.veto_gate import apply_veto

        rows, vetoed_rows = apply_veto(
            rows,
            enabled=True,
            enforce_liquidity=veto_enforce_liquidity,
        )
        payload["recall_total_after_veto"] = len(rows)
        payload["discovery_steps"].append(
            {
                "source": "veto_gate",
                "status": "ok",
                "dimension": "pre_desk_veto",
                "enabled": True,
                "enforce_liquidity": bool(veto_enforce_liquidity),
                "vetoed": len(vetoed_rows),
                "kept": len(rows),
            }
        )
        payload["veto"] = {
            "enabled": True,
            "enforce_liquidity": bool(veto_enforce_liquidity),
            "vetoed_count": len(vetoed_rows),
            "vetoed": vetoed_rows,
        }
        if not rows:
            logger.warning("thesis_desk_committee: all candidates vetoed")
            payload["status"] = "failed"
            payload["error"] = "all candidates vetoed"
            payload["thesis_desk_committee_elapsed_ms"] = int((time.time() - started) * 1000)
            return payload
    else:
        payload["veto"] = {
            "enabled": False,
            "enforce_liquidity": bool(veto_enforce_liquidity),
            "vetoed_count": 0,
            "vetoed": [],
        }

    # ── Step 3: run desks in parallel ────────────────────────────────────
    try:
        llm_callable = _coerce_llm_callable(llm_adapter)
    except Exception as exc:
        tb = traceback.format_exc()
        logger.warning("thesis_desk_committee: llm_adapter coerce failed: %s\n%s", exc, tb)
        payload["status"] = "failed"
        payload["error"] = f"llm coerce failed: {exc}"
        payload["traceback"] = tb
        payload["thesis_desk_committee_elapsed_ms"] = int((time.time() - started) * 1000)
        return payload

    prompt_variables: Dict[str, Any] = {}
    if today:
        prompt_variables["today"] = today

    try:
        early_turn_desk = EarlyTurnDeskExpert(
            tool_registry=tool_registry,
            tool_decls=tdecls,
            llm=llm_callable,
            prompt_variables=prompt_variables,
            fallback_supplement_n=desk_fallback_supplement_n,
        )
        momentum_desk = MomentumDeskExpert(
            tool_registry=tool_registry,
            tool_decls=tdecls,
            llm=llm_callable,
            prompt_variables=prompt_variables,
            fallback_supplement_n=desk_fallback_supplement_n,
            gain_5d_gate_enabled=momentum_gain5d_gate_enabled,
        )
        quality_repair_desk = QualityRepairDeskExpert(
            tool_registry=tool_registry,
            tool_decls=tdecls,
            llm=llm_callable,
            prompt_variables=prompt_variables,
            fallback_supplement_n=desk_fallback_supplement_n,
        )
        theme_catalyst_desk = ThemeCatalystDeskExpert(
            tool_registry=tool_registry,
            tool_decls=tdecls,
            llm=llm_callable,
            prompt_variables=prompt_variables,
            fallback_supplement_n=desk_fallback_supplement_n,
        )
    except Exception as exc:
        tb = traceback.format_exc()
        logger.warning("thesis_desk_committee: desk init failed: %s\n%s", exc, tb)
        payload["status"] = "failed"
        payload["error"] = f"desk init failed: {exc}"
        payload["traceback"] = tb
        payload["thesis_desk_diagnostics"] = [
            {
                "desk": "all",
                "status": "failed",
                "errors": [str(exc)],
            }
        ]
        payload["thesis_desk_committee_elapsed_ms"] = int((time.time() - started) * 1000)
        payload["discovery_steps"].append(
            {
                "source": "thesis_desk_committee",
                "status": "failed",
                "dimension": "desk_init",
                "error": str(exc),
            }
        )
        return payload

    budget = max(10.0, overall_timeout_s - (time.time() - started))
    desk_deadline_s = time.time() + max(1.0, budget - 1.0)
    # Each row can require: first LLM turn -> several data tools -> final JSON
    # turn.  Dividing the shared desk budget by the full recall pool made small
    # desks inherit the 32-row pool size and produced opaque ~100s single-row
    # timeouts even in development traces.  Keep a generous per-row ceiling while
    # the shared desk_deadline_s still bounds the whole committee run.
    configured_per_seed_timeout = float(per_seed_timeout_budget_s or 300.0)
    effective_per_seed_timeout_s = max(
        60.0,
        min(configured_per_seed_timeout, max(240.0, (budget - 5.0) / max(1, len(rows)))),
    )
    active_allocation = _parse_allocation(allocation_json, regime_key)
    if regime_key in {"risk_off", "panic", "trending_down"}:
        active_allocation["momentum_desk"] = 0

    desk_tasks: Dict[str, Any] = {
        "early_turn_desk": lambda: early_turn_desk.run_desk(
            rows,
            market=market_value,
            regime=regime_key,
            deadline_s=desk_deadline_s,
            per_seed_timeout_s=effective_per_seed_timeout_s,
            row_concurrency=desk_row_concurrency,
        ),
        "momentum_desk": lambda: momentum_desk.run_desk(
            rows,
            market=market_value,
            regime=regime_key,
            deadline_s=desk_deadline_s,
            per_seed_timeout_s=effective_per_seed_timeout_s,
            row_concurrency=desk_row_concurrency,
        ),
        "quality_repair_desk": lambda: quality_repair_desk.run_desk(
            rows,
            market=market_value,
            regime=regime_key,
            deadline_s=desk_deadline_s,
            per_seed_timeout_s=effective_per_seed_timeout_s,
            row_concurrency=desk_row_concurrency,
        ),
        "theme_catalyst_desk": lambda: theme_catalyst_desk.run_desk(
            rows,
            market=market_value,
            regime=regime_key,
            deadline_s=desk_deadline_s,
            per_seed_timeout_s=effective_per_seed_timeout_s,
            row_concurrency=desk_row_concurrency,
        ),
    }
    skipped_desk_packets: List[ExpertPacketV2] = []
    for desk_key in list(desk_tasks.keys()):
        if int(active_allocation.get(desk_key, 0)) > 0:
            continue
        del desk_tasks[desk_key]
        skipped_desk_packets.append(
            ExpertPacketV2(
                expert=desk_key,
                dimension=desk_key,
                status="empty",
                seed_summary=SeedSummaryV2(seed_count=0),
                candidates=[],
                rejected=[],
                diagnostics=[
                    {
                        "source": "desk_allocation",
                        "status": "skipped_zero_quota",
                        "regime": regime_key,
                    }
                ],
            )
        )

    desk_packets = [
        *skipped_desk_packets,
        *run_experts_parallel(
            desk_tasks,
            per_expert_timeout_s=budget * 0.8,
            overall_timeout_s=budget,
        ),
    ]
    payload["thesis_desk_packets"] = [
        _compact_desk_packet_for_trace(packet)
        for packet in desk_packets
    ]
    failed_packets = [
        packet for packet in desk_packets
        if packet.status in {"failed", "timeout", "unavailable"}
    ]
    failed_packet_errors: List[str] = []
    for packet in failed_packets:
        failed_packet_errors.extend([str(err) for err in (packet.errors or []) if err])
    has_candidate_outputs = any(packet.candidates for packet in desk_packets)
    if failed_packets and not has_candidate_outputs:
        negative_reasons = _build_negative_conclusion_reasons(
            rows=rows,
            desk_packets=desk_packets,
        )
        payload["status"] = "failed"
        payload["error"] = "thesis desk timeout or failure"
        payload["negative_conclusion_reasons"] = negative_reasons
        payload["thesis_desk_diagnostics"] = [
            {
                "desk": packet.expert,
                "status": packet.status,
                "errors": list(packet.errors or []),
                "warnings": list(packet.data_quality.warnings or []),
                "diagnostics": list(packet.diagnostics or []),
            }
            for packet in desk_packets
        ]
        payload["thesis_desk_committee_elapsed_ms"] = int((time.time() - started) * 1000)
        payload["discovery_steps"].append(
            {
                "source": "thesis_desk_committee",
                "status": "failed",
                "dimension": "committee",
                "error": "; ".join(failed_packet_errors) or "thesis desk timeout or failure",
                "negative_reason_count": len(negative_reasons),
            }
        )
        return payload
    if failed_packets:
        negative_reasons = _build_negative_conclusion_reasons(
            rows=rows,
            desk_packets=desk_packets,
        )
        payload["status"] = "partial"
        payload["degraded"] = True
        payload["partial_errors"] = failed_packet_errors
        payload["negative_conclusion_reasons"] = negative_reasons
        payload["discovery_steps"].append(
            {
                "source": "thesis_desk_committee",
                "status": "partial",
                "dimension": "committee",
                "error": "; ".join(failed_packet_errors) or "one or more thesis desks failed",
                "degraded": True,
                "negative_reason_count": len(negative_reasons),
            }
        )

    # ── Step 3: aggregate + allocate ─────────────────────────────────────
    try:
        agg_pool = aggregate_desk_picks(desk_packets, rows)
        agg_pool.regime = regime_key
        final_candidates: List[AggregatedCandidate] = allocate_slots(
            agg_pool,
            regime_key,
            total=total_slots,
            allocation_json=allocation_json,
            backfill_rules_json=backfill_rules_json,
            backfill_max=backfill_max,
            pick_top_n=pick_top_n,
        )
    except Exception as exc:
        tb = traceback.format_exc()
        logger.warning("thesis_desk_committee: aggregation failed: %s\n%s", exc, tb)
        payload["status"] = "failed"
        payload["error"] = f"aggregation failed: {exc}"
        payload["traceback"] = tb
        steps = payload.get("discovery_steps") or []
        payload["discovery_steps"] = [
            *steps,
            {
                "source": "thesis_desk_committee",
                "status": "failed",
                "dimension": "aggregate_allocate",
                "error": str(exc),
                "traceback": tb,
            },
        ]
        payload["thesis_desk_committee_elapsed_ms"] = int((time.time() - started) * 1000)
        return payload

    # ── Step 3.5: sector-flow observation (display only, never re-ranks) ─
    # Attached AFTER allocate_slots so it can never influence order or picks.
    sector_flow_summary: Dict[str, Any] = {"enabled": False}
    if sector_flow_enabled and final_candidates:
        from src.agent.candidate_experts_v2.sector_flow import attach_sector_flow

        sector_flow_summary = attach_sector_flow(
            final_candidates,
            as_of_date=_format_stockapi_date(today) if today else None,
            enabled=True,
            cache_dir=sector_flow_cache_dir or None,
        )

    # ── Step 3.6: valuation observation (FAC-03, display only) ───────────
    # Attached AFTER allocate_slots so it can never influence order or picks.
    valuation_summary: Dict[str, Any] = {"enabled": False}
    if valuation_fact_enabled and final_candidates:
        from src.agent.candidate_experts_v2.valuation_fact import (
            attach_valuation_facts,
        )

        valuation_summary = attach_valuation_facts(
            final_candidates,
            as_of_date=_format_stockapi_date(today) if today else None,
            enabled=True,
            cache_dir=valuation_cache_dir or None,
        )

    # ── Step 4: convert to payload-compatible candidate dicts ────────────
    candidate_dicts: List[Dict[str, Any]] = []
    rows_by_code: Dict[str, Any] = {str(row.code): row for row in rows}
    for ac in final_candidates:
        all_evidence = [
            {"tool": ev.tool, "summary": ev.summary, "metrics": ev.metrics}
            for evs in ac.evidence_by_desk.values()
            for ev in evs
        ]
        primary_stance = (ac.stance_by_desk or {}).get(ac.primary_desk)
        if not primary_stance and ac.stance_by_desk:
            # No stance for primary desk → fall back to the strongest desk stance.
            primary_stance = max(
                ac.stance_by_desk.values(),
                key=lambda s: _STANCE_RANK.get(str(s), 0),
            )
        d: Dict[str, Any] = {
            "code": ac.code,
            "name": ac.name,
            "market": ac.market,
            "stance": str(primary_stance or "support"),
            "stance_by_desk": dict(ac.stance_by_desk or {}),
            "setup_type": ac.setup_type,
            "reason": ac.reason,
            "confidence": ac.confidence,
            "primary_desk": ac.primary_desk,
            "desks": ac.desks,
            "multi_desk_conviction": ac.multi_desk_conviction,
            "conflict_flags": ac.conflict_flags,
            "llm_expert_evidence": {
                desk: [{"tool": ev.tool, "summary": ev.summary} for ev in evs]
                for desk, evs in ac.evidence_by_desk.items()
            },
            "risks": [
                {
                    "type": r.type,
                    "summary": r.summary,
                    "severity": r.severity,
                    "source": r.source,
                    "as_of": r.as_of,
                    "reason": r.reason or r.summary,
                }
                for r in ac.risks
            ],
            "candidate_source": "thesis_desk_committee",
            "valid_until": "next_trading_day",
        }
        if sector_flow_enabled:
            from src.agent.candidate_experts_v2.sector_flow import serialize_for_display

            sector_flow = serialize_for_display(
                getattr(getattr(ac, "fact_sheet", None), "sector_flow", None)
            )
            if sector_flow:
                d["sector_flow"] = sector_flow
        if valuation_fact_enabled:
            from src.agent.candidate_experts_v2.valuation_fact import (
                serialize_for_display as serialize_valuation,
            )

            valuation = serialize_valuation(
                getattr(getattr(ac, "fact_sheet", None), "valuation", None)
            )
            if valuation:
                d["valuation"] = valuation
        # FAC-05: display-only theme provenance; never participates in ranking.
        row = rows_by_code.get(str(ac.code))
        theme_profile = getattr(row, "theme_profile", None) if row is not None else None
        if isinstance(theme_profile, dict):
            attribution = theme_profile.get("theme_attribution")
            if isinstance(attribution, dict):
                d["theme_attribution"] = attribution
        candidate_dicts.append(d)

    # ── Step 4: typed counter-evidence (record-only by default) ─────────
    # Attached AFTER allocation so it can never re-rank. With the veto switch
    # off (default) every candidate is kept; facts only enter the payload.
    from src.agent.candidate_experts_v2.counter_evidence import (
        COUNTER_EVIDENCE_TYPES,
        ANY_TYPE_VETO_SEVERITY,
        VETO_TYPES,
        VETO_TYPE_SEVERITY,
        attach_counter_evidence,
    )

    candidate_dicts, counter_summary = attach_counter_evidence(
        candidate_dicts,
        rows,
        veto_enabled=counter_evidence_veto_enabled,
    )
    payload["counter_evidence_summary"] = counter_summary
    payload["counter_evidence_policy"] = {
        "mode": "veto" if counter_evidence_veto_enabled else "record_only",
        "veto_enabled": bool(counter_evidence_veto_enabled),
        "types": list(COUNTER_EVIDENCE_TYPES),
        "veto_types": list(VETO_TYPES),
        "veto_type_severity": VETO_TYPE_SEVERITY,
        "any_type_veto_severity": ANY_TYPE_VETO_SEVERITY,
        "applies_penalty": False,
        "affects_ranking": False,
    }
    payload["discovery_steps"].append(
        {
            "source": "counter_evidence",
            "status": "ok",
            "dimension": "post_allocation_observation",
            "policy": "veto" if counter_evidence_veto_enabled else "record_only",
            "triggered_candidates": counter_summary.get("triggered_candidates"),
            "veto_eligible_count": counter_summary.get("veto_eligible_count"),
            "vetoed": len(counter_summary.get("vetoed") or []),
        }
    )
    if counter_evidence_veto_enabled:
        removed_codes = {str(item.get("code")) for item in counter_summary.get("vetoed") or []}
        if removed_codes:
            final_candidates = [cand for cand in final_candidates if cand.code not in removed_codes]

    payload["candidates"] = candidate_dicts
    payload["candidate_count"] = len(candidate_dicts)
    payload["sector_flow_summary"] = sector_flow_summary
    payload["valuation_summary"] = valuation_summary
    negative_reasons = _build_negative_conclusion_reasons(
        rows=rows,
        desk_packets=desk_packets,
        final_candidates=final_candidates,
    )
    payload["negative_conclusion_reasons"] = negative_reasons
    payload["status"] = "partial" if failed_packets else payload.get("status", "ok")
    payload["degraded"] = bool(failed_packets)
    if failed_packets:
        payload["error"] = "partial thesis desk failure"
        payload["partial_errors"] = failed_packet_errors
    payload["regime"] = regime
    payload["thesis_desk_diagnostics"] = agg_pool.diagnostics
    payload["thesis_desk_committee_elapsed_ms"] = int((time.time() - started) * 1000)
    payload["discovery_steps"].append(
        {
            "source": "thesis_desk_committee",
            "status": payload.get("status") or "ok",
            "dimension": "negative_reason_summary",
            "negative_reason_count": len(negative_reasons),
        }
    )
    return payload


__all__ = [
    "run_committee_discovery",
    "run_thesis_desk_committee",
    "CommitteeOverallTimeoutSeconds",
    "SeedPoolBuildResult",
    "SeedGateResult",
    "_build_seed_pool",
    "_build_seed_pool_result",
]
