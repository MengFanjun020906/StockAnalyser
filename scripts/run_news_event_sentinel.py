"""独立消息哨兵进程（服务器部署用）。

哨兵原本只在 ``main.py --schedule`` 的后台任务里运行。服务器上可以把
它拆成独立容器/进程，避免 analyzer 重启或长任务影响告警时效。

进程是否启用由“是否运行本进程”决定，不再读取
``NEWS_EVENT_SENTINEL_ENABLED``；同一份 ``.env`` 下请给 analyzer 显式
设置 ``NEWS_EVENT_SENTINEL_ENABLED=false``，避免重复推送。

示例：
    python scripts/run_news_event_sentinel.py
    python scripts/run_news_event_sentinel.py --once
"""

from __future__ import annotations

import argparse
import logging
import signal
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import get_config
from src.services.news_event_sentinel import NewsEventSentinel, _is_in_active_windows

logger = logging.getLogger(__name__)

_STOP = False


def _handle_stop(signum: int, _frame: Any) -> None:
    global _STOP
    logger.info("收到退出信号 %s，当前轮结束后停止", signum)
    _STOP = True


def _interval_seconds(config: Any) -> int:
    minutes = int(getattr(config, "news_event_sentinel_interval_minutes", 30) or 30)
    return max(5, min(minutes, 120)) * 60


def _next_sleep(interval: int, windows: str, now: datetime) -> float:
    """Wake on the first active minute instead of oversleeping the morning selection."""
    start = now.replace(second=0, microsecond=0)
    for minute in range(1, interval // 60 + 1):
        candidate = start + timedelta(minutes=minute)
        if _is_in_active_windows(candidate, windows):
            return (candidate - now).total_seconds()
    return interval


def run(
    *,
    once: bool = False,
    max_iterations: Optional[int] = None,
    sentinel: Any = None,
    sleep: Any = time.sleep,
) -> int:
    """循环执行哨兵；``max_iterations`` 仅用于测试。"""

    config = get_config()
    worker = sentinel or NewsEventSentinel(config=config)
    interval = _interval_seconds(config)
    iterations = 0
    while not _STOP:
        result = worker.run_once()
        status = str((result or {}).get("status") or "unknown")
        logger.info(
            "[NewsEventSentinel] status=%s triggered=%s cooldown=%s cards=%s",
            status,
            (result or {}).get("triggered", 0),
            (result or {}).get("suppressed_by_cooldown", 0),
            (result or {}).get("cards_scanned", 0),
        )
        iterations += 1
        if once or (max_iterations is not None and iterations >= max_iterations):
            break
        if status == "skipped_inactive_window":
            windows = getattr(config, "news_event_sentinel_active_windows", "08:00-02:30")
            sleep(_next_sleep(interval, windows, datetime.now()))
        else:
            sleep(interval)
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="独立消息哨兵进程")
    parser.add_argument("--once", action="store_true", help="只执行一轮后退出")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)
    return run(once=args.once)


if __name__ == "__main__":
    raise SystemExit(main())
