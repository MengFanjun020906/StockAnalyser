"""Read-only A-share diagnostics. No model calls, notifications or account writes."""
import argparse
import json
import re
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from statistics import mean
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.featured_execution import metrics
from scripts.selection_alpha_replay import (
    BENCHMARK, PARAMS, _prices, _read, local_index, outcome, replay, reports, session_for,
)
from src.agent.pricing.anchors import calculate_atr
from src.backtest.selection_experiments import execution_arms, paired, score_error, screening
from src.backtest.selection_opening import opening_diagnosis


class Market:
    def __init__(self, db, index):
        self.db = db
        self.index = index
        self.days = sorted(index)
        self.starts = {str(day): i for i, day in enumerate(self.days)}
        self.cache = {}

    def prices(self, code):
        if code not in self.cache:
            self.cache[code] = _prices(self.db, code, self.days[0], self.days[-1])
        return self.cache[code]

    def evaluate(self, code, entry, horizon):
        i = self.starts[entry]
        if i + horizon > len(self.days):
            return None
        start, end = self.days[i], self.days[i + horizon - 1]
        row, error = outcome(self.prices(code), self.index, start, end)
        if error:
            return None
        return dict(end=str(end), **row)

    def execution(self, code, entry):
        i = self.starts[entry]
        if i + 2 > len(self.days):
            return None, "immature"
        prices = self.prices(code)
        history = [prices[d] for d in self.days[:i] if d in prices][-21:]
        if len(history) < 21 or self.days[i - 1] not in prices:
            return None, "short_history"
        if not self.evaluate(code, entry, 2):
            return None, "invalid_endpoints"
        window = history + [prices[day] for day in self.days[i:i+2]]
        if any(not all(x and x > 0 for x in bar) or not bar[2] <= min(bar[0], bar[3])
               or max(bar[0], bar[3]) > bar[1] for bar in window):
            return None, "invalid_bar"
        # Mirror the paper book's unadjusted trailing history. Translate future bars
        # into the signal session's units only, as in featured_execution.simulate.
        data = []
        for j, bar in enumerate(window):
            ratio = Decimal(1) if j < 21 else Decimal(str(bar[-1])) / Decimal(str(history[-1][-1]))
            data.append({key: Decimal(str(value)) * ratio
                         for key, value in zip(("open", "high", "low", "close"), bar)})
        past = [SimpleNamespace(**bar) for bar in data[:-2]]
        atr = calculate_atr(past, PARAMS.atr_period)
        previous = past[-1].close
        if atr <= 0 or previous <= atr:
            return None, "invalid_volatility"
        rising = previous > mean(b.close for b in past[-20:]) and previous > past[-21].close
        bars = [dict(bar, date=day) for bar, day in zip(data[-2:], self.days[i:i+2])]
        grid = execution_arms(bars, previous, atr, rising)
        return dict(code=code, day=entry, grid=grid, entry=entry, end=str(bars[-1]["date"]),
                    previous=float(previous), atr=float(atr), rising=rising,
                    factor_changed=len({bar[-1] for bar in window}) > 1,
                    values={k: v["net"] for k, v in grid.items()},
                    arms={k: (v.get("entry"), v.get("exit")) for k, v in grid.items()}), None


def execution(records, market):
    picks = sorted({(r["entry"], c) for r in records for c in r.get("featured", [])})
    samples, skipped = [], []
    for day, code in picks:
        sample, reason = market.execution(code, day)
        if reason:
            skipped.append([day, code, reason])
        else:
            samples.append(sample)
    comparisons = [("C", "B"), ("E", "B"), ("E", "C"), ("E_stop", "C_stop")]
    comparisons.extend((k + "_stop", k) for k in "BCE")
    stable = [row for row in samples if not row["factor_changed"]]
    return dict(samples=samples, skipped=skipped,
                unchanged_factor={k: metrics(stable, k) for k in samples[0]["grid"]} if samples else {},
                summary={k: metrics(samples, k) for k in samples[0]["grid"]} if samples else {},
                comparisons={a + "_minus_" + b: paired(samples, a, b) for a, b in comparisons})


def single_reviews(root, market):
    """Measure only the hypothetical open, keeping the recorded risk gate separate."""
    counts, transitions, blocked = Counter(), Counter(), {}
    for path in sorted(root.glob("*/risk_gate.json")):
        folder = path.parent
        if (folder / "stock_selection.json").exists():
            continue
        counts["files"] += 1
        try:
            summary = _read(folder / "summary.json")
            if summary.get("success") is not True:
                counts["unsuccessful"] += 1
                continue
            gate = _read(path) or {}
            risk = gate.get("risk_gate") or {}
            before, after = risk.get("original_action"), risk.get("allowed_action")
            code = str((gate.get("trade_plan") or {}).get("symbol", ""))
            if not before or not after or not re.fullmatch("[0-9]{6}", code):
                counts["missing_action_or_non_cn"] += 1
                continue
            transitions[f"{before}->{after}"] += 1
            if before != "open" or after == "open":
                continue
            window = session_for(folder, summary, market.days)
            if not window:
                counts["uncovered_block"] += 1
                continue
            day = str(window[1])
            item = blocked.setdefault((day, code), dict(entry=day, code=code, traces=[]))
            item["traces"].append(folder.name)
            item["outcomes"] = {str(n): market.evaluate(code, day, n) for n in (2, 5, 10)}
        except (ValueError, TypeError, AttributeError, OSError):
            counts["invalid"] += 1
    return dict(counts=counts, transitions=transitions, blocked=list(blocked.values()))


def run(data):
    index = local_index(data)
    if not index:
        raise ValueError("缺少本地中证全指行情")
    root, audit, counts = data / "agent_traces", [], Counter()
    days = sorted(index)
    traces = list(reports(root, counts, days, audit))
    with closing(sqlite3.connect((data / "stock_analysis.db").as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("ATTACH DATABASE ? AS factors", ((data / "adj_factors.db").as_uri() + "?mode=ro",))
        market = Market(db, index)
        selection = replay(db, traces, index, price_loader=market.prices)
        ranking = {str(n): screening(audit, lambda code, entry: market.evaluate(code, entry, n))
                   for n in (2, 5, 10, 20)}
        trades = execution(audit, market)
        singles = single_reviews(root, market)
    errors = Counter(score_error(row) or "ok" for r in audit for row in r.get("scores", []))
    eligible_errors = Counter(score_error(row) or "ok" for r in audit for row in r.get("scores", [])
                              if row.get("screening_result") in ("deep_dive", "monitor"))
    changes = Counter(f"{r['before_review']}->{r['action']}" for r in audit
                      if r.get("before_review") and r.get("action"))
    return dict(version=2, opening=opening_diagnosis(audit), benchmark=BENCHMARK, index_end=str(max(index)), counts=counts, audit=audit,
                score_quality=errors, eligible_quality=eligible_errors, decisions=changes, selection=selection, ranking=ranking,
                execution=trades, singles=singles)


def _number(value):
    if value is None:
        return "—"
    return "0.00" if round(value, 2) == 0 else f"{value:+.2f}"


def opening_section(result):
    review = result["opening"]
    counts = Counter(review["counts"])
    scheduled = [r for r in result["audit"] if r.get("scheduled")]
    failed = [r for r in scheduled if r["status"] == "unsuccessful"]
    hidden = [r for r in failed if r.get("outer_success") and r.get("selection_failed")]
    complete = [r for r in scheduled if r.get("opening") and r.get("action")]
    note = []
    if scheduled:
        note = ["", f"定时选股共 {len(scheduled)} 份，其中 {len(complete)} 份成功且裁决明确，"
                f"可用现金缺失 {sum(r['opening']['cash'] == 'missing' for r in complete)} 份。"
                f"另有 {len(failed)} 份未成功，其中 {len(hidden)} 份外层任务成功但选股失败。"
                "运行失败不计为正常等待。"]
    if not counts["total"]:
        return ["", "没有可信的裁决前记录，无法分析立即开仓。", *note]
    deep = Counter(review["deep_actions"])
    modes = Counter(review["pricing_modes"])
    lines = [
        "", "### 裁决前的样本构成", "",
        "|选股提示词版本|有独立定价阶段|报告数|盘中|现金为正|深挖提过开仓|组合立即开仓|",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for cohort in review["cohorts"]:
        prompt = "未记录" if cohort["prompt"] == "unversioned" else cohort["prompt"]
        lines.append(f"|{prompt}|{'有' if cohort['pricing'] else '无'}|{cohort['reports']}|"
                     f"{cohort['intraday']}|{cohort['cash_positive']}|{cohort['deep_open']}|{cohort['pre_open']}|")
    lines.extend([
        "", f"按上海时间，{counts['session_closed']} 份在非交易时段，{counts['session_intraday']} 份在盘中，"
        f"{counts['session_unknown']} 份无法确定。{counts['directory']} 份采用目录启动时间估计，"
        "跨越开盘、午休、收盘的任务可能错分。提示词版本不能确定完整代码版本。",
        "", f"可用现金缺失 {counts['cash_missing']} 份，非正 {counts['cash_nonpositive']} 份，"
        f"无效 {counts['cash_invalid']} 份。非交易时段且未记录正现金 {counts['both']} 份。盘中且现金为正的有 {len(review['candidates'])} 份。"
        "这只检查两项必要背景，不代表有交易权限。",
        "", f"深挖共 {sum(deep.values())} 条个股意见，其中 {deep['open']} 条建议开仓。"
        f"定价环节有 {sum(modes.values())} 个可唯一匹配的选中情景，"
        f"{modes['immediate_open']} 个立即开仓，{modes['conditional_open']} 个条件开仓。"
        "两个环节覆盖的标的数和版本不同。",
        "", "### 固定市场输入，对比开仓限制", "",
        f"按 2026 年 5 月 31 日版本的市场规则，{counts['legacy_blocks']} 份会阻止假设的立即开仓，"
        f"现行规则为 {counts['current_blocks']} 份。两版判断不同的有 {counts['changed']} 份，"
        f"缺市场输入 {counts['market_unknown']} 份。这里只替换市场规则，未重跑模型，也不代表历史实际拦截数。",
    ])
    if counts["raw_known"]:
        lines.append(f"其中 {counts['raw_known']} 份有市场规则前后快照，"
                     f"市场限制将 {counts['market_downgrades']} 份开仓改为其他动作，"
                     f"账户限制另拦截 {counts['account_downgrades']} 份。")
    else:
        lines.append("历史档案没有市场规则应用前的组合快照，无法还原实际拦截次数。")
    return lines + note


def render(result):
    counts = result["counts"]
    scores, eligible = result["score_quality"], result["eligible_quality"]
    ranking = result["ranking"]
    two = ranking["2"]["comparisons"]
    equal = two["equal"]
    decisions = result["decisions"]
    changed = sum(n for pair, n in decisions.items() if len(set(pair.split("->"))) > 1)
    pre_open = sum(n for pair, n in decisions.items() if pair.startswith("open->"))
    downgrades = pre_open - decisions.get("open->open", 0)
    modes = Counter((r.get("execution_modes") or {}).get(code) for r in result["audit"]
                    for code in r.get("featured", []))
    names = dict(technical="技术结构", fundamental="基本面", market_sector="板块环境",
                 news_event="消息风险", account_fit="账户适配", data_quality="数据质量")
    legacy = sum(bool(r.get("legacy_time")) for r in result["audit"])
    lines = [
        "# 选股和交易执行的分项检验", "",
        f"中证全指行情截至 {result['index_end']}。读取 {counts.get('traces', 0)} 份选股记录，"
        f"{counts.get('included_reports', 0)} 份有可回放名单，{counts.get('outside_calendar', 0)} 份超出日历。"
        f"{legacy} 份成功记录缺少精确完成时间，按目录当日结束后可用处理。", "",
        "## 初筛排序能否选出更好的股票", "",
        f"两日窗口有 {equal['reports']} 轮、{equal['days']} 个可比日期。初筛第一名比同轮未淘汰股票等权组合"
        f"平均收益差为 {_number(equal['mean_pp'])} 个百分点，领先 {equal['positive_days']} 天，"
        f"落后 {equal['negative_days']} 天。", "",
        "下表按原评分减去单个分项重新排序。正数表示保留该分项时表现更好。"
        "每轮只取最高分，并列均分。变化天数指当天至少一轮入选组合发生变化。单位为百分点。", "",
        "|比较|两日变化天数|两日差值|去最佳日|不重叠两日|五日差值|十日差值|二十日差值|",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    labels = {"equal": "初筛第一名相对等权", **names, "final_minus_full": "最终单一首选相对初筛第一名"}
    for key, name in labels.items():
        row = two[key]
        numbers = [row["mean_pp"], row["without_best_pp"], row["nonoverlap_pp"]]
        numbers.extend(ranking[n]["comparisons"][key]["mean_pp"] for n in ("5", "10", "20"))
        lines.append(f"|{name}|{row['changed_days']}/{row['days']}|" + "|".join(map(_number, numbers)) + "|")
    switches = [row for row in ranking["2"]["rows"] if "final" in row["arms"]
                and row["arms"]["full"] != row["arms"]["final"]]
    if switches:
        lines.extend(["", "### 最终单一首选发生变化的记录", "",
                      "|可参与日期|初筛第一名|最终首选|两日收益差（百分点）|", "|---|---|---|---:|"])
        for row in switches:
            diff = row["values"]["final"] - row["values"]["full"]
            lines.append(f"|{row['entry']}|{'、'.join(row['arms']['full'])}|{row['arms']['final'][0]}|"
                         f"{_number(diff)}|")
    lines.extend([
        "", "变化很少时，不能据此推断模块无用。去分只检验排序敏感性，先前的取证、硬性淘汰和模型判断仍然保留。"
        "最终首选只比较同轮有一只首选且在可比池内的报告，差异包含初筛后的全部环节。", "",
        f"共 {sum(scores.values())} 条评分。未淘汰的 {sum(eligible.values())} 条中，"
        f"{eligible.get('inconsistent_total', 0)} 条总分不符，{eligible.get('out_of_range', 0)} 条分项超出现行范围。"
        f"全量评分中有 {scores.get('inconsistent_total', 0)} 条总分不符，计数优先于分项越界。"
        "被淘汰股票可能受到总分封顶，历史评分规则也可能不同。降级初筛、可比标的不足两只、"
        "参比分数异常或窗口行情不足的整轮不参与。", "",
        "## 实际交付的首选股", "",
        "按首个可参与交易日开盘假设买入，相对中证全指计算。仅衡量选股方向，未核验原报告买入条件。", "",
        "|持有期|机会日|首选净超额|去最佳日|首选领先同轮其余候选|",
        "|---|---:|---:|---:|---:|",
    ])
    for n, group in result["selection"].items():
        feature = group["groups"].get("featured", {})
        spread = group["paired_pp"].get("featured_minus_remaining_pool", {})
        stress = group["featured_stability"]
        lines.append(f"|{n}日|{feature.get('days', 0)}|{_number(feature.get('net_alpha_pp'))}|"
                     f"{_number(stress['net_without_best_day_pp'])}|{_number(spread.get('mean'))}|")
    trades = result["execution"]
    lines.extend([
        "", "## 买入建议在哪一步变成等待", "",
        f"有 {sum(decisions.values())} 份记录能用事件或独立快照核对组合方案和最终裁决，其中 {changed} 份动作改变。"
        f"裁决前立即开仓 {pre_open} 份，裁决取消开仓 {downgrades} 份。"
        f"全部成功选股记录中，最终明确开仓 {counts.get('decision_open', 0)} 份。"
        "缺少可信裁决前记录的样本不参与比较。",
        *opening_section(result), "",
        f"按报告逐条统计，{sum(modes.values())} 条首选中有 {modes['conditional_open']} 条属于条件开仓。"
        "等待可能包含价格、量能和盘中确认要求。下方替代入场实验不能证明原条件单可以成交。", "",
        "## 固定首选股，只改变入场和止损", "",
        f"使用 {len(trades['samples'])} 个股票与日期组合，另有 {len(trades['skipped'])} 个无法评估。"
        "固定第二个交易日收盘退出，保护组从次日开始允许提前止损。未成交收益记零。收益列单位为百分比。", "",
        "|方案|成交数|机会日均净收益|去最佳两日|复权因子不变子集|最差单笔|",
        "|---|---:|---:|---:|---:|---:|",
    ])
    for key, stats in trades["summary"].items():
        name = {"B": "开盘", "C": "回调", "E": "趋势与回调"}[key[0]]
        if key.endswith("_stop"):
            name += "加保护止损"
        stable = trades["unchanged_factor"][key]
        values = [stats["net"], stats["without_best_two"], stable["net"], stats["worst"]]
        lines.append(f"|{name}|{stats['fills']}|" + "|".join(map(_number, values)) + "|")
    if trades["samples"]:
        comp = trades["comparisons"]["E_minus_C"]
        lines.extend([
            "", f"趋势与回调组合相对单纯回调，{comp['days']} 天中有 {comp['positive_days']} 天表现更好，"
            f"{comp['negative_days']} 天更差。平均收益差 {_number(comp['mean_pp'])} 个百分点。"
            f"只保留不重叠的 {comp['nonoverlap_days']} 组时，差值为 {_number(comp['nonoverlap_pp'])} 个百分点。",
            "", f"复权因子不变子集保留 {sum(not row['factor_changed'] for row in trades['samples'])} 个组合，"
            "要求前 21 根日线及持有期内复权因子不变。",
        ])
    singles = result["singles"]
    lines.extend([
        "", "回调限价为前收减半个平均真实波幅，保护价距买入价为该波幅的 1.5 倍。"
        "趋势方案用开盘价判断并假设按该价成交，可能高估可执行性。未模拟仓位、账户约束或成交排队。", "",
        "## 单股开仓建议被风控拦截后", "",
        f"单股风险记录中有 {singles['transitions'].get('open->wait', 0)} 份由开仓转为等待。"
        "下表合并同日同股，展示假设开盘买入的净超额。手动确认、限价和持仓条件未经验证，不能计为实际错失收益。", "",
        "|可参与日期|代码|记录数|两日|五日|十日|", "|---|---|---:|---:|---:|---:|",
    ])
    for item in singles["blocked"]:
        values = [_number((x or {}).get("net_alpha_pp")) for x in item["outcomes"].values()]
        lines.append(f"|{item['entry']}|{item['code']}|{len(item['traces'])}|" + "|".join(values) + "|")
    lines.extend([
        "", "## 解释边界", "",
        "所有实验只读本地历史归档。按同日等权后跨日平均，窗口可能重叠。"
        "不重叠检验从最早可用日期开始，上一组退出后再取下一组。"
        "不同窗口可用样本不同，空值用横线表示。", "",
        f"每边费用和滑点合计约为万分之{PARAMS.reference_buy_cost_bps + PARAMS.reference_buy_slippage_bps}。"
        "筛选和执行样本不同，差值不能相加。这些历史结果仅用于提出待验证的问题，尚无独立前瞻验证。", "",
    ])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    parser.add_argument("--output", type=Path, required=True, help="新建的实验结果目录")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("输出目录已存在，请用新目录保留历史结果")
    result = run(args.data.resolve())
    report = render(result)
    payload = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
    args.output.mkdir(parents=True)
    (args.output / "results.json").write_text(payload, encoding="utf-8")
    (args.output / "report.md").write_text(report, encoding="utf-8")
    print(args.output / "report.md")


if __name__ == "__main__":
    main()
