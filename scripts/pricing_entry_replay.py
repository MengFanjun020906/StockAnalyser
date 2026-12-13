"""Read-only, matched-window A-share entry replay."""
import argparse
import hashlib
import json
import sqlite3
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from datetime import date
from pathlib import Path
from statistics import mean, median

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.agent.pricing.entry_shadow import PARAMS, replay_entries  # noqa: E402
from src.agent.pricing.backtest import _normalize_bars  # noqa: E402
from src.agent.pricing.snapshot import PricePlanSnapshotBuilder  # noqa: E402
from src.services.sequoia_price_rebaser import resolve_amount_volume_cash_price_rebase  # noqa: E402


def summarize(samples):
    summary = {}
    for variant in "ABCDEFGHI":
        if samples and variant not in samples[0]["entries"]:
            continue
        rows = [sample["entries"][variant] for sample in samples]
        returns = [row["net_return_pct"] for row in rows if row.get("net_return_pct") is not None]
        gaps = [row["gap_pct"] for row in rows if row["selected"]]
        resolved = [row for row in rows if row.get("evaluation_status") == "evaluated"
                    and row.get("outcome") != "UNRESOLVED"]
        fills = sum(bool(row.get("filled_at")) for row in resolved)
        summary[variant] = {
            "samples": len(rows), "selected": len(gaps),
            "extra_setup": sum(bool(row.get("extra_setup")) for row in rows),
            "below_minimum_at_low": sum(bool(row.get("below_minimum_at_low")) for row in rows),
            "distinct_touches": len({
                (sample["symbol"], row["touched_at"])
                for sample, row in zip(samples, rows) if row.get("touched_at")
            }),
            "median_gap_pct": round(median(gaps), 3) if gaps else None,
            "resolved_signals": len(resolved),
            "historical_fill_pct": round(100 * fills / len(resolved), 2) if resolved else None,
            **{key: sum(bool(row.get(key + "_at")) for row in rows)
               for key in ("touched", "confirmed", "filled")},
            "missed_after_rally": sum(
                row["selected"] and row.get("evaluation_status") == "evaluated"
                and not row.get("filled_at") and sample["five_day_return_pct"] >= 3
                for sample, row in zip(samples, rows)
            ),
            "closed": len(returns),
            "wins": sum(value > 0 for value in returns),
            "worst_net_pct": min(returns, default=None),
            "distinct_fills": len({
                (sample["symbol"], row["filled_at"])
                for sample, row in zip(samples, rows) if row.get("filled_at")
            }),
            "mean_net_pct": round(mean(returns), 4) if returns else None,
            "median_net_pct": round(median(returns), 4) if returns else None,
            "exit_reasons": Counter(row["exit_reason"] for row in rows
                                    if row.get("net_return_pct") is not None),
            "outcomes": Counter(row.get("outcome") or row.get("unevaluable_reason") or "none" for row in rows),
            "diagnostics": Counter(reason for row in rows for reason in row["diagnostics"]),
        }
    return summary


def run(db, symbols, windows, stride, sessions=()):
    if sessions:
        windows = 1
    history = PARAMS.daily_evaluation_bars + PARAMS.daily_warmup_bars
    horizon = PARAMS.confirmation_valid_trading_days + PARAMS.order_valid_trading_days + 30
    samples = []
    skipped = Counter()
    for symbol in sorted(set(symbols)):
        session_filter = ""
        params = [symbol]
        if sessions:
            index = int(hashlib.sha256(("session:" + symbol).encode()).hexdigest(), 16) % len(sessions)
            cutoff = sessions[index]
            session_filter = " AND date <= ?"
            params.append(cutoff)
        params.append(history if sessions else history + horizon + (windows - 1) * stride)
        frame = pd.read_sql_query(
            "SELECT date,open,high,low,close,volume,amount FROM stock_daily "
            "WHERE code=?" + session_filter + " ORDER BY date DESC LIMIT ?", db, params=params,
        ).iloc[::-1].reset_index(drop=True)
        if sessions:
            if frame.empty or frame.iloc[-1]["date"] != cutoff:
                skipped["missing_session"] += 1
                continue
            future = pd.read_sql_query(
                "SELECT date,open,high,low,close,volume,amount FROM stock_daily "
                "WHERE code=? AND date>? ORDER BY date LIMIT ?", db, params=(symbol, cutoff, horizon),
            )
            if len(future) != horizon:
                skipped["short_forward"] += 1
                continue
            frame = pd.concat([frame, future], ignore_index=True)
        for offset in range(0, windows * stride, stride):
            end = len(frame) - horizon - offset
            if end < history:
                skipped["short_history"] += 1
                continue
            window = frame.iloc[end-history:end+horizon]
            if (window.isna().any().any()
                    or len(_normalize_bars(window.to_dict("records"))) != history + horizon):
                skipped["invalid_bars"] += 1
                continue
            past = frame.iloc[end-history:end].copy()
            session = date.fromisoformat(past.iloc[-1]["date"])
            builder = PricePlanSnapshotBuilder(
                history_loader=lambda *args, **kwargs: (past, "stock_daily"),
                chip_loader=lambda *args, **kwargs: None, fallback_to_network=False,
            )
            snapshot = builder.build(symbol, as_of=session)
            if snapshot.actual_as_of_session != session:
                skipped["session_mismatch"] += 1
                continue
            forward = frame.iloc[end:end+horizon].to_dict("records")
            scales = [resolve_amount_volume_cash_price_rebase(rows)
                      for rows in (past.to_dict("records"), forward)]
            if any(not scale or scale.adjusted or "unstable" in scale.basis for scale in scales):
                skipped["unverified_cash"] += 1
                continue
            if any(bar["volume"] <= 0 for bar in forward):
                skipped["suspended"] += 1
                continue
            samples.append({
                "symbol": symbol, "session": str(session),
                "window_end": str(forward[-1]["date"]),
                "five_day_return_pct": (forward[4]["close"] / float(snapshot.last_cash_price) - 1) * 100,
                "entries": replay_entries(snapshot, forward),
            })
    return {"summary": summarize(samples), "skipped": skipped, "samples": samples}


def _batch(job):
    uri, symbols, windows, stride, sessions = job
    with closing(sqlite3.connect(uri, uri=True)) as db:
        return run(db, symbols, windows, stride, sessions)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=ROOT / "data/stock_analysis.db")
    universe = parser.add_mutually_exclusive_group()
    universe.add_argument("--symbols", nargs="+")
    universe.add_argument("--sample-size", type=int)
    parser.add_argument("--sample-offset", type=int, default=0)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--windows", type=int, default=12)
    parser.add_argument("--stride", type=int, default=5)
    parser.add_argument("--sessions", nargs="+", type=date.fromisoformat,
                        help="Assign one fixed date per symbol, overriding --windows and --stride.")
    parser.add_argument("--details", action="store_true")
    args = parser.parse_args()
    sessions = sorted({str(day) for day in args.sessions or []})
    if sessions:
        args.windows = 1
    if args.sample_offset < 0 or (args.sample_offset and not args.sample_size):
        parser.error("non-negative sample offset requires --sample-size")
    if min(args.windows, args.stride, args.workers) < 1 or (args.sample_size is not None and args.sample_size < 1):
        parser.error("windows, stride, workers and sample size must be positive")
    uri = args.db.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        if args.sample_size:
            codes = [row[0] for row in db.execute(
                "SELECT DISTINCT code FROM stock_daily WHERE length(code)=6 AND substr(code,1,1) IN ('0','3','6')"
            )]
            ordered = sorted(codes, key=lambda code: hashlib.sha256(code.encode()).digest())
            symbols = ordered[args.sample_offset:args.sample_offset + args.sample_size]
            if not symbols:
                parser.error("empty sample at this offset")
        else:
            symbols = args.symbols or [row[0] for row in db.execute("SELECT DISTINCT symbol FROM trade_plan_artifacts")]
        symbols = sorted(set(symbols))
        workers = min(len(symbols), args.workers)
        if workers <= 1:
            output = run(db, symbols, args.windows, args.stride, sessions)
        else:
            jobs = [(uri, symbols[index::workers], args.windows, args.stride, sessions) for index in range(workers)]
            with ProcessPoolExecutor(max_workers=workers) as pool:
                batches = list(pool.map(_batch, jobs))
            samples = [sample for batch in batches for sample in batch["samples"]]
            samples.sort(key=lambda sample: (sample["symbol"], -date.fromisoformat(sample["session"]).toordinal()))
            output = {"samples": samples, "summary": summarize(samples),
                      "skipped": sum((batch["skipped"] for batch in batches), Counter())}
        output["universe"] = {"symbols": symbols, "sessions": sessions, "windows": args.windows, "stride": args.stride,
                              "sample_size": args.sample_size, "sample_offset": args.sample_offset}
        output["reviews_all_plans"] = [
            dict(status=status, conclusion=conclusion, records=count)
            for status, conclusion, count in db.execute(
                "SELECT review_status,conclusion,count(*) FROM plan_review_artifacts GROUP BY 1,2"
            )
        ]
    if not args.details:
        output.pop("samples")
    print(json.dumps(output, ensure_ascii=False, default=str, indent=2))


if __name__ == "__main__":
    main()
