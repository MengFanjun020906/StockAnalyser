# vendor/showcase_package 差距审阅：以 StockAnalyser 的既有取舍为参照

> 审阅对象：`vendor/showcase_package/`（A 股投研与风险监控系统，约 3.1 万行 Python）。
> 审阅角度：**不是找它有什么可借鉴**，而是以本仓库已经踩过坑、已经固化的做法为标尺，指出它做得不如我们、且能在它代码里定位到具体位置的地方，并给出改法。
> 范围：只读静态审阅；未运行其代码，未改动 `vendor/` 下任何文件。
> 引用格式：`文件:行号` 均相对于 `vendor/showcase_package/stock-agent/`，我们的实践引用相对于仓库根目录。

## 0. 结论摘要

| # | 差距 | 对方位置 | 严重度 | 对应我们的做法 |
| --- | --- | --- | --- | --- |
| 1 | 回测/评估缺少 `not_evaluable` 三态，零样本与有效零收益不可区分 | `backtest/engine.py:500-514`、`backtest/prediction_evaluation.py:51-58` | P0 | `src/backtest/factor_eval/evaluator.py:10,973-999` |
| 2 | 样本外（holdout）被用于选优，晋级状态机不闭环，且没有基准超额 | `agents_v2/technical_evolution_agent.py:1285-1296`、`agents_v2/backtest_agent/evolution.py:104,323-334` | P0 | 因子评估协议 + `news_event_outcome.v2` 版本隔离 |
| 3 | 数据源 fallback 静默、来源被覆盖，历史日线混入实时"最新价" | `agents_v2/backtest_agent/data_gateway.py:95-96,135,151`、`tools/session_tools.py:444-456` | P0 | `data_provider/base.py:1298,1395-1401` |
| 4 | LLM 白名单校验用错集合，理论上可绕过确定性 veto | `agents/nodes.py:1159-1170` 对比 `2694-2718` | P0 | `docs/architecture/analysis-principles.md:42-43` |
| 5 | 影子模式只在调用参数里，默认写库并外发告警，账本口径不一致 | `advisor/runner.py:52,78,238,585-609`、`advisor/alerter.py:27-34` | P1 | `docs/architecture/paper-trading-shadow-account.md` |
| 6 | reason code 不统一，失败的工具调用不留证据 | `agents_v2/backtest_agent/audit.py:24-34`、`evidence/research_session.py:68-76,227-240` | P1 | `src/services/news_signal_outcome_service.py:15,44-52` |
| 7 | 回测账本与丢弃统计两套实现，被丢弃的标的/候选没有账 | `backtest/engine.py:36-37`、`agents_v2/backtest_agent/signal_engine.py:202` | P1 | `src/backtest/bar_drops.py:152-298` |
| 8 | 文档是时点快照，不是决策日志，且已与代码矛盾 | `docs/project_review/项目架构与运行说明.md:24` | P1 | `docs/CHANGELOG.md` 扁平 `[Unreleased]` 规则 |

先说它做对的部分，避免误读：`agents_v2/backtest_agent/supervisor.py` 已经把 T+1、整手、仓位上限、成交样本纳入检查（`supervisor.py:104-114,184-193`）；`analysis/strategy_llm.py:295-310` 对 LLM 给出的风控参数做了区间钳制；`evidence/research_session.py:227-240` 有基于参数哈希的证据缓存。这些与我们的方向一致，下面的差距都建立在"它已有骨架但没闭环"的前提上。

---

## 1. 缺少 `not_evaluable`：零样本被当成"零收益、未通过"

**对方现状**

- `backtest/engine.py:500-514` 的 `_empty_result` 返回 `total_return=0.0`、`sharpe=0.0`、`passed=False`，没有任何 `status` 或 `reason`。下游无法区分"没有可用行情"和"跑完了但收益为 0"。
- 同一文件 `:260` 的 `passed` 只由 `total_return >= 0.03 and ... and sharpe >= 0.5` 决定，没有成交样本下限；`annual_return` 在 `:494-497` 直接线性年化，样本越短越失真。
- `backtest/prediction_evaluation.py:57-58` 在没有有效样本时把 `average_mfe` / `average_mae` 填成 `0.0`，而不是空值；`:120-137` 即使只覆盖 1 个未来交易日，仍返回 `status="ok"`，并用 `window_dates[-1]` 冒充完整 horizon 的 `last_evaluation_date`。
- `agents_v2/technical_evolution_agent.py:1294` 对零交易只扣 0.2 分，仍然参与排名；`agents_v2/backtest_agent/evolution.py:104` 在 holdout 行为空时静默回退到 validation 冠军。

**与我们的差距**

我们在 `src/backtest/factor_eval/evaluator.py:10` 明确 verdict 是 `pass / fail / not_evaluable` 三态，并在 `:973-999` 用 `coverage < min_coverage_not_evaluable` 把薄样本判成 `not_evaluable`，不允许把"样本不足"读成"没有效果"。评分侧同样有 `src/agent/scoring/composite_verdict.py:78-101,280-302` 的 `not_evaluable` 语义，定价侧 `src/agent/pricing/runtime.py:266` 在数据不足时返回 `not_evaluable` 而非 0。

**具体改法**

1. 给回测结果增加统一信封：

```json
{
  "status": "ok | partial | not_evaluable",
  "reason_code": "no_bars | no_closed_trades | low_trade_sample | horizon_not_covered | ...",
  "coverage": {"universe": 120, "with_bars": 96, "closed_trades": 3},
  "metrics": {"total_return": null, "sharpe": null}
}
```

2. `_empty_result` 返回 `not_evaluable` + `reason_code`，指标一律 `null`；`passed` 改为三态字段，且只在 `closed_trades >= N` 且 `coverage.ratio >= R` 时才允许 `pass/fail`。
3. `prediction_evaluation` 在 `available_future_trading_days < horizon_days` 时返回 `partial`，并在汇总里单列 `insufficient_horizon_count`，不要把 1 天窗口混进 5 天命中率。
4. `evolution.py:104` 的 fallback 必须显式写 `status="not_evaluable"`、`reason="holdout_rows_empty"`，禁止静默降级。

---

## 2. 样本外泄漏与晋级协议不闭环

**对方现状**

- `agents_v2/technical_evolution_agent.py:1285-1296` 的 `_score` 同时把 `holdout_return` 以 5 倍权重纳入排名；而 `:218-222` 的冠军又是"最后一轮 leaderboard 的第一名"。holdout 参与了选优，已不再是样本外。
- `agents_v2/backtest_agent/evolution.py:104` 的冠军直接取 `holdout_rows[0]`，同样把 holdout 用于选优；`:323-334` 的全量压力测试收益为负时仍返回 `"accepted": True, "level": "conditional"`，晋级状态机把"负收益"和"接受"放在同一条记录里。
- 全仓回测只算绝对收益、回撤、Sharpe，没有任何基准或超额收益字段（`backtest/engine.py:253-286`），A 股 beta 会被当成策略能力。
- `run_technical_evolution_agent` 只落盘 `best_technical_strategy.json`（`:266`），被淘汰代际只有报告内嵌的 leaderboard，没有可查询的拒绝台账。

**与我们的差距**

我们的事件结算用 `news_event_outcome.v2` 做版本隔离（`src/services/news_signal_outcome_service.py:36-37`），并以 `000985.CSI` 计算超额收益；因子评估在样本覆盖不足时直接 `not_evaluable`，而不是把 holdout 反复用于调参。

**具体改法**

1. 选优只用 train + validation；holdout 只在冠军确定后跑一次，结果只进入报告，不参与任何排序（把 `_score` 中 `5 * holdout_return` 删除，改由 validation 决定排名）。
2. 晋级改成显式状态机：`rejected / watchlist / conditional / promoted`，每个状态带 `reason_code`；`conditional` 不应 `accepted=True`，应是"未晋级但保留观察"。
3. 回测结果增加 `benchmark` 与 `excess_return` 字段，默认中证全指；绝对收益与超额收益同时输出，避免把 beta 当 alpha。
4. 被淘汰的候选写 `rejected_candidates.json`，包含参数、各阶段指标、淘汰原因；与 `best_strategy_params.json` 同级保存。

---

## 3. 数据源 fallback 静默、来源被覆盖

**对方现状**

- `agents_v2/backtest_agent/data_gateway.py:95-96`：日线为空时自动改走分时聚合，调用方拿不到"这是降级数据"的信号。
- 同文件 `:151` 把 `price_source` 一律写成 `"normalized_mongo_bar"`，日线与分时聚合的来源差异被抹掉；`:135` 在日线归一化时允许用 `最新价` 当 `close`，把实时快照混进历史回测。
- `tools/session_tools.py:444-456` 的交易窗口批量取数**永远**走 `query_stock_daily_bars_from_intraday`，且证据记录里的 `tool_name` 是 `backtest_tool_trade_daily_bars`，`params` 不含数据源，事后无法判断这批 bar 是日线还是分时聚合。
- `repositories/eastmoney_market.py:440-445` 在 urllib 失败后静默改用 curl，成功与否都不标注来源；`:283-284` 批量拉指数时 `except Exception: results[...] = []`，单指数失败被抹成空列表，没有失败原因。

**与我们的差距**

我们的 `data_provider/base.py:1298`、`:1395-1401` 明确"所有数据源失败则返回 `None`（降级兜底）"，调用方可以区分"没有数据"与"值为 0"；新闻事件结算把 `benchmark_bar_missing`、`stock_bar_missing` 等写成持久化的 reason code，而不是丢掉。参见 `docs/architecture/news-event-foundation.md` 的不可结算口径。

**具体改法**

1. 统一数据信封：`{value, source, fallback_from, degraded, fetched_at, error}`；`degraded=true` 必须进入报告和证据参数。
2. 历史回测禁止用 `最新价` 兜底 `close`：日线缺 `close` 就记为 `missing_close` 并丢弃该 bar，不要用实时价填充。
3. `session_tools` 的交易窗口取数改为"日线优先、分时聚合兜底"，并把 `source` 写进 `params` 与 `EvidenceRecord`；`tool_name` 不要同时代表两种来源。
4. 批量接口返回逐标的 `{symbol, status, reason}`，不要用一个空列表吞掉异常。

---

## 4. LLM 边界：白名单用了全量候选，确定性 veto 可被绕过

**对方现状**

- `agents/nodes.py:2694-2699` 先把带 `counter_evidence.veto` 的候选过滤掉，只把"未 veto"的 `llm_candidate_details` 交给 LLM（`:2706-2712`）。
- 但 `_apply_llm_selection` 的白名单来自全量 `sorted_candidate_details`（`:2715-2719` → `:1159`），`:1162-1170` 只要 LLM 输出的 `symbol` 在全量字典里存在就直接入选。模型只要"幻觉"出一个被 veto 的代码，veto 就被绕过。
- 这与它自己的架构文档 `docs/project_review/项目架构与运行说明.md:24` 的承诺冲突："股票召回、加减分、否决、数量上限、数据时点和降级策略均由程序控制，模型不能凭空生成股票或证据。"
- `analysis/selection_llm.py:53-59` 有 `input_hash` 证据，这点是对的；但 `_apply_llm_selection` 没有记录"LLM 输出被拒绝"的原因，事后无法审计。

**与我们的差距**

`docs/architecture/analysis-principles.md:42-43` 的边界是"确定性计算在前，LLM 只做综合解释与决策生成"；点位、支撑压力、趋势评分由代码算，LLM 不直接产出价位。对方在 `analysis/strategy_llm.py:295-310` 已经对 LLM 参数做了钳制，说明它有能力做到，只是选股链路漏了同一套约束。

**具体改法**

1. `_apply_llm_selection` 的白名单改为"LLM 实际输入的候选集合"（即 `llm_candidate_details`），而不是全量 `sorted_candidate_details`。
2. 每个 LLM 输出逐条校验：`symbol ∈ allow_list`、`score` 不高于规则上限、`veto=false`、数量不超过上限；被拒的条目写入 `llm_rejections`，带 `reason_code`。
3. 选股 LLM 只做排序/解释，不产出价格与仓位；仓位与止损沿用 `strategy_llm` 的钳制逻辑，并补跨字段约束（`max_position * max_positions <= 1`、`stop_loss < take_profit`）。

---

## 5. 影子模式没有硬边界，账本口径不一致

**对方现状**

- `advisor/runner.py:238` 的 `dry_run` 是函数参数且默认 `False`；`:585-592` 非 dry-run 就写 `outputs/advisor`，`:595-609` 直接向企业微信发送消息。没有持久的 `shadow/off` 模式配置，`.env.example:18-26` 只有资金与费率，没有运行模式开关。
- 告警文案直接使用"买入 / 止损/卖出"标签（`advisor/alerter.py:27-34`），虽然系统不连券商（`项目架构与运行说明.md:11`），但对外消息没有"模拟"标识，容易被当成实盘指令。
- 账本口径不自洽：`advisor/runner.py:52` 用 `first_bar["open"]` 作为成交价，`:81-82` 又令 `entry_price = executed_price = raw_price`，同时 `:87` 单独记 `slippage_cost`；后续 `technical.py:99-112` 的 PnL 只扣佣金和印花税，滑点没有进成交价，导致成本口径重复/遗漏。
- `:78` 的 `planned_exit_date = add_trading_days(trade_date, 3)` 把持仓周期写死，与策略参数无关。

**与我们的差距**

`docs/architecture/paper-trading-shadow-account.md` 的边界是影子账本独立、只读、不参与生产决策；开关显式、默认关闭。对方的"模拟盘"在数据层是独立的，但没有"只读、不外发、不可被生产消费"的硬约束。

**具体改法**

1. 增加 `ADVISOR_MODE=off|shadow|live`，生产脚本只允许 `shadow`；`live` 未实现时直接拒绝启动。
2. 所有外发消息带 `[模拟]` 前缀，并在消息体写明"不构成投资建议"；`dry_run` 只保留给调试，不承担模式职责。
3. 成交价口径二选一：要么 `executed_price = raw_price * (1 + slippage)` 且不再单列 `slippage_cost`，要么保留分项但 PnL 只从分项汇总，不能两套并存。
4. `planned_exit_date`、止损、止盈全部从策略参数读取，不写死 3 天。

---

## 6. reason code 不统一，失败调用不留证据

**对方现状**

- `agents_v2/backtest_agent/audit.py:24-25` 把"没有已平仓交易"标成 `warning`，`:34` 只要没有 `critical` 就 `status="pass"`；零交易策略仍可能整体 pass。
- `supervisor.py:184-193` 的 `no_closed_trades` / `low_trade_sample` 也只是 warning，与 audit 的 code 命名不统一（两套 code：`no_closed_trades` vs `no_closed_trades` 恰好同名，但 `audit` 还有 `large_drawdown`、`missing_bars`，supervisor 又有一套 `symbols_without_bars`），消费方需要同时理解两套。
- `evidence/research_session.py:68-76` 的 `EvidenceRecord` 只有 `result_count/result_hash`，没有 `status`、`reason_code`、`source`；`:227-239` 的 `run` 如果 `fetcher()` 抛异常，整个调用直接向上抛，**不会写入任何证据**。失败与"没有调用"无法区分。

**与我们的差距**

`src/services/news_signal_outcome_service.py:15` 明确"unavailable rows are persisted with a reason instead of being dropped"，并在 `:44-52` 定义了一组稳定的 reason code；`docs/architecture/news-event-foundation.md` 把不可结算原因写进字段契约。

**具体改法**

1. 建一份统一 `reason_codes.py`（或枚举），audit/supervisor/promotion 共用；同一语义只保留一个 code。
2. `EvidenceRecord` 增加 `status: ok|empty|error|timeout`、`reason_code`、`source`、`duration_ms`；`run` 用 `try/except` 记录失败证据后再抛，或返回 `(None, record)`。
3. 报告层输出 reason code 直方图（按工具、按策略），让"为什么没结果"可归因，而不是只看 `status=pass`。

---

## 7. 回测账本两套实现，丢弃统计不完整

**对方现状**

- `backtest/engine.py:36` 收集了 `skipped_bars`，`:326-404` 对无效收盘价、异常跳涨做了逐条记录，这是它做得较好的地方。
- 但 `:37` 把"少于 2 根 bar"的标的直接从 `trade_data` 删除，没有任何记录；`:43` 之后基于幸存标的计算收益，幸存者偏差无法量化。
- `agents_v2/backtest_agent/signal_engine.py:202` 直接把 `skipped_bars` 写成 `{}`，与 `engine.py` 的账本不一致；同一个 run 里两种策略的"丢弃"口径不同。
- 演化链路 `agents_v2/backtest_agent/evolution.py:73-102` 只保留 top-N，被截断的候选没有进入任何台账；`reporter.py` 也只导出成交与净值，不导出丢弃/拒绝对照表。

**与我们的差距**

`src/backtest/bar_drops.py:152-298` 用 `BarDropLedger` 按 `(symbol, date, reason)` 聚合丢弃，带容量上限和 summary；`not_evaluable` 三态保证"样本被丢光"不会被读成"没有效果"。

**具体改法**

1. 抽一个共享的 `BarDropLedger`，`engine.py` 与 `signal_engine.py` 共用；至少统一字段：`symbol, date, reason, source, raw_value`。
2. 少于 2 根 bar 的标的写入 `discarded_symbols`，带 `reason="insufficient_bars"`，不要静默删除。
3. 结果信封输出 `drop_summary: {reason: count}` 与 `coverage_ratio`；XLSX 增加 `dropped_bars` / `rejected_candidates` 两个 sheet。
4. 演化阶段截断的候选记录到 `rejected_candidates.json`，与冠军参数一起落盘。

---

## 8. 文档是时点快照，且已与代码矛盾

**对方现状**

- 仓库内没有 `CHANGELOG`、ADR 或决策记录（`find` 未命中 `changelog/adr/decision` 类文件）；`docs/project_review/` 是"核对基线 2026-09-20"的一次性快照。
- `docs/project_review/项目架构与运行说明.md:24` 声称"模型不能凭空生成股票或证据"，与第 4 节的 veto 绕过直接冲突；同段"降级策略均由程序控制"也与第 3 节的静默 fallback 冲突。
- `deploy/git_status_at_packaging.txt`、`bundle_metadata.json` 是打包元数据，不是"为什么这么改"的记录。
- 测试侧：`tests/` 下没有 `advisor` 相关测试，也没有 `backtest/engine.py` 的独立测试；`advisor/runner.py`（726 行）与 `advisor/technical.py`（335 行）完全没有测试覆盖，而它们是外发告警与模拟持仓的主链路。

**与我们的差距**

`AGENTS.md` 要求 `docs/CHANGELOG.md` 的 `[Unreleased]` 使用扁平条目，把"改了什么、为什么"沉淀成可追溯日志；`docs/architecture/news-event-foundation.md` 把字段契约、不可结算原因写成可核对的口径，而不是宣传语。

**具体改法**

1. 增加 `docs/decisions/ADR-*.md`，每条记录"背景 / 决策 / 被否方案 / 影响面"；至少把"LLM 只解释不选股""fallback 必须标注来源""影子模式只读"写成 ADR。
2. 增加 `CHANGELOG.md`，按 `[Unreleased]` 扁平条目维护，发版时再归档。
3. 文档里的能力声明要附代码位置或测试名；加一个 `scripts/check_doc_claims.py`，扫描"不能/禁止/必须"类断言，要求同行或同段有 `path:line` 或测试引用。
4. 补 `tests/test_advisor_runner.py`、`tests/test_backtest_engine.py`，至少覆盖：dry-run 不写库不外发、veto 不可被 LLM 绕过、零样本返回 `not_evaluable`、fallback 来源标注。

---

## 9. 建议的落地顺序

1. **P0（先堵正确性漏洞）**
   - 修 `_apply_llm_selection` 白名单（第 4 节）；
   - 回测结果信封 + `not_evaluable`（第 1 节）；
   - 数据来源标注与去"最新价"（第 3 节）；
   - holdout 退出选优（第 2 节）。
2. **P1（可归因与可复现）**
   - 统一 reason code 与失败证据（第 6 节）；
   - 共享 BarDropLedger 与拒绝台账（第 7 节）；
   - 影子模式显式开关与账本口径（第 5 节）。
3. **P2（防止回潮）**
   - ADR/CHANGELOG 与文档断言检查（第 8 节）；
   - advisor / engine 测试补齐（第 8 节）。

## 10. 审阅方法与限制

- 只读静态阅读，未执行其生产脚本、未连接 MongoDB/Neo4j、未调用 LLM；所有结论均可在所列 `文件:行号` 复核。
- 未评估其数据质量本身（行情/舆情准确率），只评估"工程上是否能区分对错、能否复现、能否归因"。
- 行号基于当前 `vendor/showcase_package` 工作区快照；对方若升级版本，行号可能漂移，但模块与函数名可作为稳定锚点。
- 本仓库引用仅作为对照标尺，不代表我们的实现没有缺口；本文件不修改 `vendor/` 下任何代码。
