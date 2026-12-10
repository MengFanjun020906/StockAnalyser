#!/usr/bin/env python3
"""Refresh the index benchmark CSV cache used by seed-pool quality evaluation.

The seed-quality preflight reads ``data/factor_eval_cache/benchmark_*.csv`` and
refuses to substitute another index. Daily stock/index sync writes the Sequoia
DB, not this cache, so this step keeps the exact benchmark (default
``000985.CSI``) fresh.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.backtest.factor_eval.data import (  # noqa: E402
    TushareEvaluationSource,
    default_benchmark_cache_dir,
)


def _parse_date(value: str) -> date:
    text = str(value or "").strip().replace("-", "")
    if len(text) != 8 or not text.isdigit():
        raise argparse.ArgumentTypeError(f"invalid date: {value!r}")
    return date(int(text[:4]), int(text[4:6]), int(text[6:]))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--code", default="000985.CSI", help="qualified index code")
    parser.add_argument("--days", type=int, default=30, help="lookback calendar days")
    parser.add_argument("--end", type=_parse_date, default=date.today(), help="inclusive end date")
    args = parser.parse_args()

    start = args.end - timedelta(days=max(1, args.days))
    cache_dir = default_benchmark_cache_dir()
    try:
        source = TushareEvaluationSource(cache_dir=cache_dir)
        frame = source.load_benchmark(
            args.code,
            start.strftime("%Y%m%d"),
            args.end.strftime("%Y%m%d"),
        )
    except Exception as exc:
        print(f"benchmark cache sync failed for {args.code}: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    dates = sorted(str(value) for value in frame.get("trade_date", []))
    if not dates:
        print(f"benchmark cache sync returned no rows for {args.code}", file=sys.stderr)
        return 1
    print(
        f"benchmark cache ready: {args.code} rows={len(frame)} "
        f"range={dates[0]}..{dates[-1]} dir={cache_dir}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
