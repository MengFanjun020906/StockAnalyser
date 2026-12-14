# -*- coding: utf-8 -*-
"""Read-only market dashboard endpoints (CN index display)."""

from __future__ import annotations

import logging
from typing import Any, Dict

from fastapi import APIRouter, HTTPException

from api.v1.schemas.common import ErrorResponse
from src.services.market_index_service import build_index_dashboard

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get(
    "/indices/dashboard",
    responses={500: {"model": ErrorResponse}},
    summary="Get realtime + intraday + daily data for the three CN indices",
)
def get_index_dashboard() -> Dict[str, Any]:
    try:
        return build_index_dashboard()
    except Exception as exc:  # noqa: BLE001 - endpoint-level safety net
        logger.error("Get index dashboard failed: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=500,
            detail={"error": "internal_error", "message": f"Get index dashboard failed: {str(exc)}"},
        )
