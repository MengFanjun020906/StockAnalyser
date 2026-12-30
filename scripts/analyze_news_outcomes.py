"""Read-only summary of news signals available before the simulated open."""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from datetime import datetime, time
from pathlib import Path
from statistics import mean, median

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.services.news_event_foundation import normalize_code  # noqa: E402
from src.services.news_signal_outcome_service import DATASET_VERSION  # noqa: E402
from src.storage import (  # noqa: E402
    DatabaseManager, NewsExtractedEvent, NewsSignalCard, NewsSignalOutcome, RawNewsEpisode,
)


def _stats(samples):
    returns = [v for _, v in samples]
    days = defaultdict(list)
    for day, value in samples:
        days[day].append(value)
    return {
        "n": len(samples), "days": len(days),
        "first": str(min(days)), "last": str(max(days)),
        "mean_pct": round(mean(returns), 3), "median_pct": round(median(returns), 3),
        "positive_pct": round(100 * mean(v > 0 for v in returns), 1),
        "equal_day_pct": round(mean(mean(v) for v in days.values()), 3),
    }


def summarize(rows):
    """Pick one card per entry session and symbol, without consulting future returns."""
    picks = {}
    for r in rows:
        cutoff = datetime.combine(r.entry_date, time(9, 30))
        stamps = [r.created_at, r.published_at, r.ingested_at]
        if not all(stamps) or max(stamps) >= cutoff:
            continue
        if r.updated_at and r.updated_at >= cutoff:
            continue  # Current score may be a revision unavailable at entry.
        if r.status != "active" or r.mapping_status != "mapped":
            continue
        try:
            companies = json.loads(r.company_impacts_json or "[]")
        except ValueError:
            continue
        matches = [
            item for item in companies if isinstance(item, dict)
            and normalize_code(item.get("symbol") or item.get("code")) == r.stock_code
        ]
        directions = {item.get("direction") for item in matches}
        if not directions:
            continue
        key = (r.horizon, r.entry_date, r.stock_code)
        rank = (r.signal_score or 0, r.card_id)
        if key not in picks or rank > picks[key][0]:
            picks[key] = (rank, r, directions, matches)
    groups = defaultdict(list)
    for (window, day, _), ((score, _), r, directions, matches) in picks.items():
        labels = ["all", "score70+" if score >= 70 else "score50-70" if score >= 50 else "score<50"]
        if len(directions) == 1 and directions <= {"benefit", "harm"}:
            direction = next(iter(directions))
            labels.extend([direction, f"{direction}_{day:%Y-%m}"])
            if direction == "benefit":
                labels.append("benefit70+" if score >= 70 else "benefit<70")
                # A diagnostic for today's static evidence thresholds only.
                # Historical ranking, user feedback and gating times may differ.
                if (score >= 50 and r.evidence_grade != "speculative" and (r.mapping_confidence or 0) >= 0.65
                        and any(float(i.get("confidence") or 0) >= 0.65 for i in matches)):
                    labels.append("benefit_quality")
        for label in labels:
            groups[f"{window}d_{label}"].append((day, r.excess_return_pct))
    return {label: _stats(samples) for label, samples in sorted(groups.items())}


def report(db):
    o, e, c, raw = NewsSignalOutcome, NewsExtractedEvent, NewsSignalCard, RawNewsEpisode
    query = (
        select(o.horizon, o.entry_date, o.stock_code, o.excess_return_pct, c.card_id,
               c.signal_score, c.status, c.mapping_status, c.created_at, c.updated_at,
               c.evidence_grade, c.mapping_confidence,
               c.company_impacts_json, raw.published_at, raw.ingested_at)
        .select_from(o).join(e, o.event_id == e.event_id).join(c, o.card_id == c.card_id)
        .join(raw, e.raw_episode_id == raw.episode_id)
        .where(o.dataset_version == DATASET_VERSION, o.data_status == "settled",
               o.benchmark_code == "000985.CSI", o.cost_bps == 20, o.excess_return_pct.is_not(None))
    )
    with db.get_session() as session:
        return summarize(session.execute(query))


if __name__ == "__main__":
    print(json.dumps(report(DatabaseManager.get_instance()), ensure_ascii=False, indent=2))
