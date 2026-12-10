# -*- coding: utf-8 -*-
"""Paper-trading shadow-book endpoints.

Every ``GET`` is a read-only projection of the isolated ``a.db`` / ``b.db``
ledgers.  The single ``POST /settle`` exists so the dashboard can bootstrap a
fresh server without SSH: it replays the same settlement the 18:00 background
task runs, and is still idempotent per session date.
"""

from __future__ import annotations

import logging
import threading
from datetime import date
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from api.v1.schemas.common import ErrorResponse
from src.services.paper_trading_dashboard_service import (
    PaperTradingDashboardService,
    update_risk_config,
)

logger = logging.getLogger(__name__)

router = APIRouter()

_SETTLE_LOCK = threading.Lock()


class RiskConfigUpdate(BaseModel):
    """Risk knobs persisted into the server `.env`; 0 disables each guard."""

    position_cap_pct: float = Field(0.0, ge=0.0, le=100.0, description="单票仓位硬上限（%）")
    max_drawdown_pct: float = Field(0.0, ge=0.0, le=100.0, description="组合最大回撤阈值（%）")


def _internal_error(message: str, exc: Exception) -> HTTPException:
    logger.error("%s: %s", message, exc, exc_info=True)
    return HTTPException(
        status_code=500,
        detail={"error": "internal_error", "message": f"{message}: {str(exc)}"},
    )


@router.get("/books", responses={500: {"model": ErrorResponse}}, summary="List paper-trading books")
def list_books() -> Dict[str, Any]:
    try:
        return PaperTradingDashboardService().books()
    except Exception as exc:
        raise _internal_error("List paper-trading books failed", exc)


@router.get("/overview", responses={500: {"model": ErrorResponse}}, summary="Get paper-trading account overview")
def get_overview(
    book: str = Query("A", description="Book id: A (AI action driven) or B (price-first)"),
) -> Dict[str, Any]:
    try:
        return PaperTradingDashboardService().overview(book)
    except Exception as exc:
        raise _internal_error("Get paper-trading overview failed", exc)


@router.get("/positions", responses={500: {"model": ErrorResponse}}, summary="List paper-trading positions")
def get_positions(
    book: str = Query("A", description="Book id: A or B"),
) -> Dict[str, Any]:
    try:
        return PaperTradingDashboardService().positions(book)
    except Exception as exc:
        raise _internal_error("Get paper-trading positions failed", exc)


@router.get("/nav", responses={500: {"model": ErrorResponse}}, summary="Get paper-trading NAV curve")
def get_nav(
    book: str = Query("A", description="Book id: A or B"),
) -> Dict[str, Any]:
    try:
        return PaperTradingDashboardService().nav(book)
    except Exception as exc:
        raise _internal_error("Get paper-trading NAV failed", exc)


@router.get("/trades", responses={500: {"model": ErrorResponse}}, summary="List recent paper-trading trades")
def get_trades(
    book: str = Query("A", description="Book id: A or B"),
    limit: int = Query(100, ge=1, le=500),
) -> Dict[str, Any]:
    try:
        return PaperTradingDashboardService().trades(book, limit=limit)
    except Exception as exc:
        raise _internal_error("Get paper-trading trades failed", exc)


@router.get("/decisions", responses={500: {"model": ErrorResponse}}, summary="List paper-trading decisions")
def get_decisions(
    book: str = Query("A", description="Book id: A or B"),
) -> Dict[str, Any]:
    try:
        return PaperTradingDashboardService().decisions(book)
    except Exception as exc:
        raise _internal_error("Get paper-trading decisions failed", exc)


@router.get(
    "/risk-config",
    responses={500: {"model": ErrorResponse}},
    summary="Get paper-trading risk settings",
)
def get_risk_config() -> Dict[str, Any]:
    try:
        return PaperTradingDashboardService().risk_config()
    except Exception as exc:
        raise _internal_error("Get paper-trading risk config failed", exc)


@router.put(
    "/risk-config",
    responses={400: {"model": ErrorResponse}, 500: {"model": ErrorResponse}},
    summary="Update paper-trading risk settings (writes the server .env)",
)
def put_risk_config(payload: RiskConfigUpdate) -> Dict[str, Any]:
    try:
        return update_risk_config(
            position_cap_pct=payload.position_cap_pct,
            max_drawdown_pct=payload.max_drawdown_pct,
        )
    except Exception as exc:
        raise _internal_error("Update paper-trading risk config failed", exc)


@router.post(
    "/settle",
    responses={409: {"model": ErrorResponse}, 500: {"model": ErrorResponse}},
    summary="Run one settlement session for both books (same as the 18:00 background task)",
)
def trigger_settlement(
    as_of: Optional[date] = Query(None, description="结算日；留空取最近一个已完成交易日"),
) -> Dict[str, Any]:
    """Bootstrap a fresh server without SSH; idempotent per session date."""

    from src.agent.paper_trading.runner import (
        STATUS_DISABLED,
        STATUS_NO_BAR,
        run_paper_books,
    )

    if not _SETTLE_LOCK.acquire(blocking=False):
        raise HTTPException(
            status_code=409,
            detail={"error": "settle_busy", "message": "已有结算任务在执行，请稍后再试"},
        )
    try:
        result = run_paper_books(as_of=as_of, write_report=False)
    except Exception as exc:
        raise _internal_error("Trigger paper-trading settlement failed", exc)
    finally:
        _SETTLE_LOCK.release()

    books = result.get("books") or {}
    statuses = {book: (payload or {}).get("status") for book, payload in books.items()}
    status = result.get("status")

    if status == STATUS_DISABLED:
        message = "模拟盘未启用：请先设置 AGENT_PAPER_TRADING_ENABLED=true 并重启服务"
    elif statuses and all(value == STATUS_NO_BAR for value in statuses.values()):
        message = f"本地缺少 {result.get('as_of')} 的日线数据，暂时无法结算"
    else:
        message = f"已完成结算：{result.get('as_of')}"

    return {
        "status": status,
        "as_of": result.get("as_of"),
        "books": statuses,
        "message": message,
    }
