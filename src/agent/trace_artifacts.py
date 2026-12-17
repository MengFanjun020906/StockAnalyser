# -*- coding: utf-8 -*-
"""Agent Trace artifact layout shared by the API layer and the scheduler.

The Web ``链路追踪`` page lists ``agent_traces/<YYYYMMDD-HHMMSS>-trace-<session>/``
directories and reads a small, tolerant set of files (``request.json`` /
``summary.json`` / ``final.md`` / ``events.ndjson`` / ``stock_selection.json``).

Interactive runs write those files from ``api/v1/endpoints/agent.py``.  Scheduled
runs have no HTTP request, so :class:`ScheduledTraceWriter` produces the same
layout here — one module owns the directory naming so the two writers can never
drift apart.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

# The API resolves the session id back out of the directory name with this shape.
_DIR_NAME_PATTERN = re.compile(r"^\d{8}-\d{6}-(trace-.+)$")


def trace_root(config: Any = None) -> Path:
    """Return the directory that holds every trace artifact run."""

    if config is None:
        from src.config import get_config

        config = get_config()
    database_path = str(getattr(config, "database_path", "") or "").strip()
    base = Path(database_path).expanduser().resolve().parent if database_path else Path("data").resolve()
    return base / "agent_traces"


def safe_session_suffix(session_id: str) -> str:
    return "".join(ch if ch.isalnum() or ch in ("-", "_") else "-" for ch in str(session_id or "")).strip("-")


def session_dir_name(session_id: str) -> str:
    """Timestamped directory name; ``session_id`` must start with ``trace-``."""

    suffix = safe_session_suffix(session_id)
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return f"{timestamp}-{suffix or uuid.uuid4().hex}"


def session_id_from_dir(path: Path) -> Optional[str]:
    match = _DIR_NAME_PATTERN.match(Path(path).name)
    return match.group(1) if match else None


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


class ScheduledTraceWriter:
    """Write one trace artifact run for a scheduler-driven Agent call.

    The payload set is the minimum the dashboard needs to list and open a run;
    everything is best-effort so a broken artifact never fails the daily task.
    """

    def __init__(
        self,
        *,
        session_id: str,
        message: str,
        config: Any = None,
        source: str = "schedule",
        account_id: Optional[str] = None,
        stock_code: Optional[str] = None,
        analysis_mode: str = "planning_execute",
    ) -> None:
        normalized = str(session_id or "").strip() or f"trace-{uuid.uuid4().hex}"
        # The page only lists ``trace-*`` sessions, so never drop the prefix.
        self.session_id = normalized if normalized.startswith("trace-") else f"trace-{normalized}"
        self.message = str(message or "")
        self.config = config
        self.source = source
        self.account_id = account_id
        self.stock_code = stock_code
        self.analysis_mode = analysis_mode
        self.path: Optional[Path] = None
        self._started_at: Optional[datetime] = None
        self._seq = 0

    # ------------------------------------------------------------------
    def start(self) -> Optional[Path]:
        try:
            self.path = trace_root(self.config) / session_dir_name(self.session_id)
            self.path.mkdir(parents=True, exist_ok=True)
            self._started_at = datetime.now()
            write_json(
                self.path / "request.json",
                {
                    "session_id": self.session_id,
                    "message": self.message,
                    "stock_code": self.stock_code,
                    "account_id": self.account_id,
                    "analysis_mode": self.analysis_mode,
                    "report_language": "zh",
                    "source": self.source,
                    "created_at": self._started_at.isoformat(timespec="seconds"),
                },
            )
            write_json(
                self.path / "context.json",
                {
                    "context": {"session_id": self.session_id, "source": self.source},
                    "context_summary": {"source": self.source, "trigger": "scheduler"},
                },
            )
            (self.path / "events.ndjson").write_text("", encoding="utf-8")
            self.append_event({"type": "run_started", "source": self.source})
        except Exception as exc:  # noqa: BLE001 - trace is diagnostic only
            logger.warning("[TraceArtifacts] 初始化 trace 产物失败: %s", exc, exc_info=True)
            self.path = None
        return self.path

    def append_event(self, event: Dict[str, Any]) -> None:
        if self.path is None:
            return
        try:
            self._seq += 1
            payload = {
                "seq": self._seq,
                "ts": datetime.now().isoformat(timespec="seconds"),
                **event,
            }
            with (self.path / "events.ndjson").open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
        except Exception as exc:  # noqa: BLE001 - trace is diagnostic only
            logger.debug("[TraceArtifacts] 写入事件失败: %s", exc)

    def finish(
        self,
        *,
        success: bool,
        content: str = "",
        stock_selection: Optional[Dict[str, Any]] = None,
        error: Optional[str] = None,
        provider: str = "",
        model: str = "",
        total_steps: int = 0,
        total_tokens: int = 0,
    ) -> Optional[Path]:
        if self.path is None:
            return None
        try:
            if content:
                (self.path / "final.md").write_text(content, encoding="utf-8")
            if isinstance(stock_selection, dict) and stock_selection:
                # Paper trading ingests this file; keep it identical to UI runs.
                write_json(self.path / "stock_selection.json", stock_selection)
            finished_at = datetime.now()
            write_json(
                self.path / "summary.json",
                {
                    "session_id": self.session_id,
                    "source": self.source,
                    "success": bool(success),
                    "error": error,
                    "total_steps": int(total_steps or 0),
                    "total_tokens": int(total_tokens or 0),
                    "provider": str(provider or ""),
                    "model": str(model or ""),
                    "duration_ms": (
                        int((finished_at - self._started_at).total_seconds() * 1000)
                        if self._started_at
                        else None
                    ),
                    "finished_at": finished_at.astimezone().isoformat(timespec="seconds"),
                },
            )
            self.append_event(
                {"type": "run_finished", "success": bool(success), "error": error}
            )
        except Exception as exc:  # noqa: BLE001 - trace is diagnostic only
            logger.warning("[TraceArtifacts] 收尾 trace 产物失败: %s", exc, exc_info=True)
        return self.path


__all__ = [
    "ScheduledTraceWriter",
    "safe_session_suffix",
    "session_dir_name",
    "session_id_from_dir",
    "trace_root",
    "write_json",
]
