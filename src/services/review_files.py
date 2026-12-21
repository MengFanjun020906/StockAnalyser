"""Shared snapshots for the web reader and the scheduled review worker."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile


def state_path() -> Path:
    return Path("data/agent_reviews/automatic_reviews.json")


def read_state(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_review_rows(path: Path, rows) -> None:
    """A manual rebuild and a scheduled run must never share a temporary file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False)
    tmp = Path(fh.name)
    try:
        with fh:
            for row in rows:
                fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True, default=str) + "\n")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def review_metadata(path: Path, stage: str) -> dict:
    state = read_state(path.parent / state_path().name)
    step = state.get("steps", {}).get(stage, {})
    status = step.get("status")
    if stage == "entry" and status == "ok" and state.get("steps", {}).get("minute", {}).get("status") != "ok":
        status = "minute_pending"
    return {
        "updated_at": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat() if path.is_file() else None,
        "auto_session": state.get("session"),
        "auto_status": status,
    }
