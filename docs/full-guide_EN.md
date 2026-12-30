# Complete Configuration & Deployment Guide

This document contains the complete configuration guide for the StockAnalyser, intended for users who need advanced features or special deployment methods.

> Quick start guide available in [README_EN.md](i18n/README_EN.md). This document covers advanced configuration.

## Project Structure

```
StockAnalyser/
├── main.py              # Main entry point
├── src/                 # Core business logic
│   ├── analyzer.py      # AI analyzer
│   ├── config.py        # Configuration management
│   ├── notification.py  # Message push notifications
│   └── ...
├── data_provider/       # Multi-source data adapters
├── bot/                 # Bot interaction module
├── api/                 # FastAPI backend service
├── apps/dsa-web/        # React frontend
├── docker/              # Docker configuration
├── docs/                # Project documentation
└── .github/workflows/   # GitHub Actions
```

## Table of Contents

- [Project Structure](#project-structure)
- [GitHub Actions Configuration](#github-actions-configuration)
- [Complete Environment Variables List](#complete-environment-variables-list)
- [Docker Deployment](#docker-deployment)
- [Local Deployment](#local-deployment)
- [Scheduled Task Configuration](#scheduled-task-configuration)
- [Notification Channel Configuration](#notification-channel-configuration)
- [Data Source Configuration](#data-source-configuration)
- [Advanced Features](#advanced-features)
- [Backtesting](#backtesting)
- [Local WebUI Management Interface](#local-webui-management-interface)

---

## GitHub Actions Configuration

### 1. Fork this Repository

Click the `Fork` button in the upper right corner.

### 2. Configure Secrets

Go to your forked repo → `Settings` → `Secrets and variables` → `Actions` → `New repository secret`

<div align="center">
  <img src="assets/secret_config.png" alt="GitHub Secrets Configuration" width="600">
</div>

#### AI Model Configuration (Choose One)

| Secret Name | Description | Required |
|------------|------|:----:|
| `GEMINI_API_KEY` | Get free key from [Google AI Studio](https://aistudio.google.com/) | ✅* |
| `OPENAI_API_KEY` | OpenAI-compatible API Key (supports DeepSeek, Qwen, etc.) | Optional |
| `OPENAI_BASE_URL` | OpenAI-compatible API endpoint (e.g., `https://api.deepseek.com`) | Optional |
| `OPENAI_MODEL` | Model name (e.g., `deepseek-v4-flash`) | Optional |

> *Note: Configure at least one of `GEMINI_API_KEY` or `OPENAI_API_KEY`

#### Notification Channels (Multiple can be configured, all will receive notifications)

| Secret Name | Description | Required |
|------------|------|:----:|
| `WECHAT_WEBHOOK_URL` | WeChat Work Webhook URL | Optional |
| `FEISHU_WEBHOOK_URL` | Feishu Webhook URL | Optional |
| `FEISHU_WEBHOOK_SECRET` | Feishu Webhook signing secret (required when “Signature” security is enabled) | Optional |
| `FEISHU_WEBHOOK_KEYWORD` | Feishu Webhook keyword (required when “Keyword” security is enabled) | Optional |
| `TELEGRAM_BOT_TOKEN` | Telegram Bot Token (get from @BotFather) | Optional |
| `TELEGRAM_CHAT_ID` | Telegram Chat ID | Optional |
| `TELEGRAM_MESSAGE_THREAD_ID` | Telegram Topic ID (for sending to topics) | Optional |
| `DISCORD_WEBHOOK_URL` | Discord Webhook URL ([How to create](https://support.discord.com/hc/en-us/articles/228383668)) | Optional |
| `DISCORD_BOT_TOKEN` | Discord Bot Token (choose one with Webhook) | Optional |
| `DISCORD_MAIN_CHANNEL_ID` | Discord Channel ID (required when using Bot) | Optional |
| `DISCORD_INTERACTIONS_PUBLIC_KEY` | Discord Public Key (required only for inbound Interaction/Webhook signature verification) | Optional |
| `SLACK_BOT_TOKEN` | Slack Bot Token (recommended, supports image upload; takes priority over Webhook when both set) | Optional |
| `SLACK_CHANNEL_ID` | Slack Channel ID (required when using Bot) | Optional |
| `SLACK_WEBHOOK_URL` | Slack Incoming Webhook URL (text only, no image support) | Optional |
| `EMAIL_SENDER` | Sender email (e.g., `xxx@qq.com`) | Optional |
| `EMAIL_PASSWORD` | Email authorization code (not login password) | Optional |
| `EMAIL_RECEIVERS` | Receiver emails (comma-separated, leave empty to send to self) | Optional |
| `EMAIL_SENDER_NAME` | Sender display name | Optional |
| `STOCK_GROUP_N` / `EMAIL_GROUP_N` | Email routing groups (Issue #268): `STOCK_GROUP_N` should be a subset of `STOCK_LIST`; affects email recipients only, not analysis scope or other channels | Optional |
| `PUSHPLUS_TOKEN` | PushPlus Token ([Get here](https://www.pushplus.plus), Chinese push service) | Optional |
| `SERVERCHAN3_SENDKEY` | ServerChan v3 Sendkey ([Get here](https://sc3.ft07.com/), mobile app push service) | Optional |
| `CUSTOM_WEBHOOK_URLS` | Custom Webhook (supports DingTalk, etc., comma-separated) | Optional |
| `CUSTOM_WEBHOOK_BEARER_TOKEN` | Bearer Token for custom webhooks (for authenticated webhooks) | Optional |
| `CUSTOM_WEBHOOK_BODY_TEMPLATE` | Custom Webhook JSON body template for AstrBot, NapCat, or self-hosted services with special payloads | Optional |
| `WEBHOOK_VERIFY_SSL` | Verify Webhook HTTPS certificates (default true). Set to false for self-signed certs. WARNING: Disabling has serious security risk (MITM), use only on trusted internal networks | Optional |

> *Note: Configure at least one channel; multiple channels will all receive notifications
>
> The default `daily_analysis.yml` in this repository only exports fixed Secret / Variable names. Arbitrary numbered env vars such as `STOCK_GROUP_1` and `EMAIL_GROUP_1` are not auto-injected into the job, so grouped email routing is not available in the stock workflow unless you explicitly extend the workflow's `env:` mapping in your own fork.

#### Push Behavior Configuration

| Secret Name | Description | Required |
|------------|------|:----:|
| `SINGLE_STOCK_NOTIFY` | Single stock push mode: set to `true` to push immediately after each stock analysis | Optional |
| `REPORT_TYPE` | Report type: `simple` (concise), `full` (complete), `brief` (3-5 sentences), Docker recommended: `full` | Optional |
| `REPORT_LANGUAGE` | Report output language: `zh` (default Chinese) / `en` (English); also updates prompt instructions, templates, notification fallbacks, and fixed copy in the Web report view. The bundled `daily_analysis.yml` already maps this variable, so setting it in Actions Secrets/Variables works out of the box | Optional |
| `REPORT_TEMPLATES_DIR` | Jinja2 template directory (relative to project root, default `templates`) | Optional |
| `REPORT_RENDERER_ENABLED` | Enable Jinja2 template rendering (default `false`, zero regression) | Optional |
| `REPORT_INTEGRITY_ENABLED` | Enable report integrity checks, retry or placeholder on missing fields (default `true`) | Optional |
| `REPORT_INTEGRITY_RETRY` | Integrity retry count (default `1`, `0` = placeholder only) | Optional |
| `REPORT_HISTORY_COMPARE_N` | History signal comparison count, `0` off (default), `>0` enable | Optional |
| `ANALYSIS_DELAY` | Delay between stock analysis and market review (seconds) to avoid API rate limits, e.g., `10` | Optional |

#### Other Configuration

| Secret Name | Description | Required |
|------------|------|:----:|
| `STOCK_LIST` | Watchlist codes, e.g., `600519,300750,002594` | ✅ |
| `ANYSEARCH_API_KEY` | [AnySearch](https://api.anysearch.com/v1/search) unified API for stock news, market review, Agent search, and general web search | Recommended |
| `TUSHARE_TOKEN` | [Tushare Pro](https://tushare.pro/weborder/#/login?reg=834638) Token | Optional |
| `TICKFLOW_API_KEY` | [TickFlow](https://tickflow.org) API key for CN market review index enhancement; market breadth also uses TickFlow when the plan supports universe queries | Optional |

#### ✅ Minimum Configuration Example

To get started quickly, you need at minimum:

1. **AI Model**: `GEMINI_API_KEY` (recommended) or `OPENAI_API_KEY`
2. **Notification Channel**: At least one, e.g., `WECHAT_WEBHOOK_URL` or `EMAIL_SENDER` + `EMAIL_PASSWORD`
3. **Stock List**: `STOCK_LIST` (required)
4. **Search API**: `ANYSEARCH_API_KEY` (recommended for news and web search)

> Configure these 4 items and you're ready to go!

### 3. Enable Actions

1. Go to your forked repository
2. Click the `Actions` tab at the top
3. If prompted, click `I understand my workflows, go ahead and enable them`

### 4. Manual Test

1. Go to `Actions` tab
2. Select `StockAnalyser Daily Analysis` workflow on the left
3. Click `Run workflow` button on the right
4. Select run mode
5. Click green `Run workflow` to confirm

### 5. Done!

Default schedule: Every weekday at **18:00 (Beijing Time)** automatic execution.

---

## Complete Environment Variables List

### AI Model Configuration

> Full details: [LLM Config Guide](LLM_CONFIG_GUIDE_EN.md) (three-tier config, channels, Vision, Agent, troubleshooting).

| Variable | Description | Default | Required |
|--------|------|--------|:----:|
| `LITELLM_MODEL` | Primary model, format `provider/model` (e.g. `gemini/gemini-2.5-flash`), recommended | - | No |
| `AGENT_LITELLM_MODEL` | Optional Agent-only primary model; when empty it inherits the primary model, and bare names are normalized to `openai/<model>` | - | No |
| `AGENT_ANALYSIS_MODE` | Agent analysis mode: `normal` keeps the existing ReAct flow; `planning_execute` enables the account-aware Planner prompt and injects `AgentUserContext` when available | `normal` | No |
| `AGENT_ORCHESTRATION_MODE` | `watchlist_scan` orchestration mode: `legacy` keeps the existing staged selection flow; `expert_graph` also writes shared-state expert opinions into Trace | `legacy` | No |
| `LITELLM_FALLBACK_MODELS` | Fallback models, comma-separated | - | No |
| `LLM_CHANNELS` | Channel names (comma-separated), use with `LLM_{NAME}_*`, see [LLM Config Guide](LLM_CONFIG_GUIDE_EN.md) | - | No |
| `LITELLM_CONFIG` | Advanced model routing YAML path (expert use) | - | No |
| `GEMINI_API_KEY` | Google Gemini API Key | - | Optional |
| `GEMINI_MODEL` | Primary model name (legacy, `LITELLM_MODEL` preferred) | `gemini-3-flash-preview` | No |
| `GEMINI_MODEL_FALLBACK` | Fallback model (legacy) | `gemini-2.5-flash` | No |
| `OPENAI_API_KEY` | OpenAI-compatible API Key | - | Optional |
| `OPENAI_BASE_URL` | OpenAI-compatible API endpoint | - | Optional |
| `OLLAMA_API_BASE` | Ollama local service address (e.g. `http://localhost:11434`), see [LLM Config Guide](LLM_CONFIG_GUIDE_EN.md) | - | Optional |
| `OPENAI_MODEL` | OpenAI model name (legacy) | `gpt-4o` | Optional |

> *Note: Configure at least one of `GEMINI_API_KEY`, `OPENAI_API_KEY`, `OLLAMA_API_BASE`, or `LLM_CHANNELS` / `LITELLM_CONFIG`

### Notification Channel Configuration

| Variable | Description | Required |
|--------|------|:----:|
| `WECHAT_WEBHOOK_URL` | WeChat Work Bot Webhook URL | Optional |
| `FEISHU_WEBHOOK_URL` | Feishu Bot Webhook URL | Optional |
| `FEISHU_WEBHOOK_SECRET` | Feishu bot signing secret (only for webhook bots with Signature security enabled) | Optional |
| `FEISHU_WEBHOOK_KEYWORD` | Feishu bot keyword (only for webhook bots with Keyword security enabled) | Optional |
| `TELEGRAM_BOT_TOKEN` | Telegram Bot Token | Optional |
| `TELEGRAM_CHAT_ID` | Telegram Chat ID | Optional |
| `TELEGRAM_MESSAGE_THREAD_ID` | Telegram Topic ID | Optional |
| `DISCORD_WEBHOOK_URL` | Discord Webhook URL | Optional |
| `DISCORD_BOT_TOKEN` | Discord Bot Token (choose one with Webhook) | Optional |
| `DISCORD_MAIN_CHANNEL_ID` | Discord Channel ID (required when using Bot) | Optional |
| `DISCORD_INTERACTIONS_PUBLIC_KEY` | Discord Public Key (required only for inbound Interaction/Webhook signature verification) | Optional |
| `DISCORD_MAX_WORDS` | Discord Word Limit (default 2000 for un-upgraded servers) | Optional |
| `SLACK_BOT_TOKEN` | Slack Bot Token (recommended, supports image upload; takes priority over Webhook when both set) | Optional |
| `SLACK_CHANNEL_ID` | Slack Channel ID (required when using Bot) | Optional |
| `SLACK_WEBHOOK_URL` | Slack Incoming Webhook URL (text only, no image support) | Optional |
| `EMAIL_SENDER` | Sender email | Optional |
| `EMAIL_PASSWORD` | Email authorization code (not login password) | Optional |
| `EMAIL_RECEIVERS` | Receiver emails (comma-separated, leave empty to send to self) | Optional |
| `EMAIL_SENDER_NAME` | Sender display name | Optional |
| `STOCK_GROUP_N` / `EMAIL_GROUP_N` | Email routing groups (Issue #268): `STOCK_GROUP_N` should stay within `STOCK_LIST` and only changes email recipients | Optional |
| `CUSTOM_WEBHOOK_URLS` | Custom Webhook (comma-separated) | Optional |
| `CUSTOM_WEBHOOK_BEARER_TOKEN` | Custom Webhook Bearer Token | Optional |
| `WEBHOOK_VERIFY_SSL` | Webhook HTTPS certificate verification (default true). Set to false for self-signed certs. WARNING: Disabling has serious security risk | Optional |
| `PUSHOVER_USER_KEY` | Pushover User Key | Optional |
| `PUSHOVER_API_TOKEN` | Pushover API Token | Optional |
| `PUSHPLUS_TOKEN` | PushPlus Token (Chinese push service) | Optional |
| `SERVERCHAN3_SENDKEY` | ServerChan v3 Sendkey | Optional |

> Note: the default `daily_analysis` GitHub Actions workflow only maps fixed variable names. It does not automatically import arbitrary numbered variables such as `STOCK_GROUP_N` / `EMAIL_GROUP_N`. This feature therefore works in local `.env`, Docker, or any runtime where you explicitly inject those variables.

#### Feishu Cloud Document Configuration (Optional, solves message truncation issues)

| Variable | Description | Required |
|--------|------|:----:|
| `FEISHU_APP_ID` | Feishu App ID | Optional |
| `FEISHU_APP_SECRET` | Feishu App Secret | Optional |
| `FEISHU_FOLDER_TOKEN` | Feishu Cloud Drive Folder Token | Optional |

> Feishu Cloud Document setup steps:
> 1. Create an app in [Feishu Developer Console](https://open.feishu.cn/app)
> 2. Configure GitHub Secrets
> 3. Create a group and add the app bot
> 4. Add the group as a collaborator to the cloud drive folder (with manage permissions)
>
> Note: `FEISHU_APP_ID` / `FEISHU_APP_SECRET` are for Feishu app mode, cloud documents, or Stream Bot mode. They do not enable group webhook notifications by themselves. For simple push notifications, use `FEISHU_WEBHOOK_URL` first.

### Search Service Configuration

| Variable | Description | Required |
|--------|------|:----:|
| `ANYSEARCH_API_KEY` | AnySearch unified API for stock news, market review, Agent search, and general web search | Recommended |
| `SOCIAL_SENTIMENT_API_KEY` | Stock Sentiment API Key (Reddit / X / Polymarket, US stocks optional) | Optional |
| `SOCIAL_SENTIMENT_API_URL` | Stock Sentiment API endpoint (default `https://api.adanos.org`) | Optional |

> Behavior note: Search and social sentiment are optional enhancement services. If either service fails to initialize, the system logs a warning and degrades gracefully by skipping that stage without blocking the core analysis flow.

### Data Source Configuration

| Variable | Description | Default | Required |
|--------|------|--------|:----:|
| `TUSHARE_TOKEN` | Tushare Pro Token | - | Optional |
| `TUSHARE_HTTP_URL` | Tushare-compatible HTTP endpoint. Defaults to the project private gateway and can be overridden per deployment. | `http://118.89.66.41:8010/` | Optional |
| `TICKFLOW_API_KEY` | TickFlow API key; CN market review indices prefer TickFlow when configured, and market breadth does so only when the plan supports universe queries | - | Optional |
| `ENABLE_REALTIME_QUOTE` | Enable real-time quotes (if disabled, uses historical closing prices for analysis) | `true` | Optional |
| `ENABLE_REALTIME_TECHNICAL_INDICATORS` | Intraday real-time technicals: Calculate MA5/MA10/MA20 and bull trends using real-time prices when enabled (Issue #234); uses yesterday's close if disabled. | `true` | Optional |
| `ENABLE_CHIP_DISTRIBUTION` | Enable chip distribution analysis. `get_chip_distribution` prefers Tushare `cyq_chips`, then keeps structured diagnostics and falls back to manager-backed probing. Chip probes use a dedicated timeout worker pool instead of competing with fundamental calls. GitHub Actions users must set `ENABLE_CHIP_DISTRIBUTION=true` in Repository Variables to enable; disabled by default in workflows. | `true` | Optional |
| `AGENT_CHIP_DISTRIBUTION_TIMEOUT_SECONDS` | Timeout budget for explicit Agent `get_chip_distribution` calls; the default now reserves more time for recent-trade-date Tushare `cyq_chips` queries on the private gateway. | `12.0` | Optional |
| `AGENT_TUSHARE_TOOL_TIMEOUT_SECONDS` | Per-request timeout for Agent Tushare tools, shared by basic data, chip, margin, capital-flow fallback, and sector-ranking fast paths. | `20.0` | Optional |
| `get_tushare_today_news` | Agent tool: calls Tushare `news` for current-day flash news only, from today's `00:00:00` through now. Supported `src` values are `sina`, `wallstreetcn`, `10jqka`, `eastmoney`, `yuncaijing`, `fenghuang`, `jinrongjie`, `cls`, and `yicai`; this Tushare API requires separate news permission. | - | Tool |
| `get_cls_telegraph_news` | Agent tool: fetches CLS telegraph items from the signed `https://www.cls.cn/v1/roll/get_roll_list` endpoint first, with `orz dailynews platform=cls` only as fallback; returns title, content, publish time, level, linked themes/stocks, and `source_chain`. | - | Tool |
| `get_xueqiu_hot_news` | Agent tool: fetches Xueqiu hot-list items via `https://orz.ai/api/v1/dailynews/?platform=xueqiu` for market discussion heat, theme diffusion, and sentiment confirmation. | - | Tool |
| `AGENT_REGIME_COMPONENT_TIMEOUT_SECONDS` | Per-component budget for `detect_market_regime`; affects index history, market indices, northbound flow, margin, and market capital-flow auxiliary inputs. | `25.0` | Optional |
| `AGENT_SECTOR_RANKINGS_TIMEOUT_SECONDS` | Sector-ranking probing budget. Sources degrade in Tushare THS, Eastmoney, then StockAPI order; `detect_market_regime` uses the result for sector context and breadth. | `10.0` | Optional |
| `AGENT_SEED_FACT_MAX_WORKERS` | Max concurrent `(seed, tool)` workers for pre-desk `SeedFactPacket` collection. | `12` | Optional |
| `AGENT_SEED_FACT_TOOL_TIMEOUT_SECONDS` | Per-tool budget for `SeedFactPacket` collection; failures are written to trace instead of being treated as successful facts. | `30.0` | Optional |
| `AGENT_SEED_FACT_TOOLS` | Comma-separated shared prefetch tools for thesis desks; defaults cover structure, trend, MA, volume, capital flow, and lightweight business context. | `analyze_price_structure,analyze_trend,calculate_ma,get_volume_analysis,get_capital_flow,get_stock_business_context` | Optional |
| `ENABLE_EASTMONEY_PATCH` | Eastmoney API patch: Recommended to set to `true` when Eastmoney APIs fail frequently (e.g., RemoteDisconnected, connection closed). Injects NID tokens and random User-Agents to reduce rate limiting probability. | `false` | Optional |
| `REALTIME_SOURCE_PRIORITY` | Real-time quote source priority (comma-separated), e.g., `tencent,akshare_sina,efinance,akshare_em` | See .env.example | Optional |
| `SEQUOIA_CANDIDATE_DB_PATH` | Sequoia-style quantitative candidate SQLite path. `watchlist_scan` candidate discovery reads `stock_daily(symbol,date,open,high,low,close,volume,turnover)` and runs pattern strategies. Agent history/K-line tools also read this local table when the main DB has no daily bars. | `vendor/Sequoia-X/data/sequoia_v2.db` | Optional |
| `ALPHASIFT_STRATEGY_DIR` | AlphaSift YAML candidate strategy directory. `discover_watchlist_candidates` auto mode loads enabled YAML strategies for L1 hard filtering and factor recall. | `vendor/alphasift/alphasift/strategies` | Optional |
| `ALPHASIFT_CANDIDATE_DB_PATH` | AlphaSift candidate SQLite path. When unset, it reuses `SEQUOIA_CANDIDATE_DB_PATH`; schema is `stock_daily(symbol,date,open,high,low,close,volume,turnover)`. | `SEQUOIA_CANDIDATE_DB_PATH` | Optional |
| `ENABLE_FUNDAMENTAL_PIPELINE` | Master switch for fundamental aggregation; when disabled, returns `not_supported` block only, without altering the original analysis pipeline. | `true` | Optional |
| `FUNDAMENTAL_STAGE_TIMEOUT_SECONDS` | Total latency budget for the fundamental stage (seconds) | `8.0` | Optional |
| `FUNDAMENTAL_FETCH_TIMEOUT_SECONDS` | Timeout for a single capability source call (seconds) | `3.0` | Optional |
| `AGENT_CAPITAL_FLOW_TIMEOUT_SECONDS` | Timeout budget for explicit Agent `get_capital_flow` calls; the Agent path probes Tushare `moneyflow_dc`, `moneyflow_ths`, and legacy `moneyflow` concurrently within this budget, selects the first usable source by priority, and falls back to StockAPI `codeFlow` only when all Tushare sources fail; non-selected Tushare sources are audited best-effort in the background without delaying the main response | `30.0` | Optional |
| `get_board_capital_flow` | Agent tool: combines Tushare `moneyflow_ind_dc`, `moneyflow_ind_ths`, and `moneyflow_cnt_ths` industry/concept/region board capital-flow sources, normalizes amounts to CNY, and keeps `flow_sources/source_definitions` to prevent DC/THS semantic mixing | - | Tool |
| `get_tushare_stk_factor` | Agent tool for Tushare stock technical factors (`stk_factor`), returning MACD, KDJ, RSI, BOLL, CCI and related indicators calculated from front-adjusted prices; included in planning technical analysis and the reversal, momentum, quality-repair, and theme-catalyst desk manifests | - | Tool |
| `get_tushare_moneyflow_ind_ths` | Agent tool for THS industry money flow (`moneyflow_ind_ths`), supporting `trade_date` or `start_date/end_date`; converts original 100m-yuan amount fields to CNY and is included in the theme-catalyst and momentum desk tool manifests | - | Tool |
| `get_tushare_moneyflow_mkt_dc` | Agent tool for Eastmoney broad-market capital flow (`moneyflow_mkt_dc`), supporting `trade_date` or `start_date/end_date`; returns SH/SZ index moves plus market main/extra-large/large-order flow and is included in the reversal, momentum, and theme-catalyst desk manifests | - | Tool |
| `STOCKAPI_TOKEN` | StockAPI historical capital-flow token. `get_capital_flow` uses `stockapi.com.cn/v1/base/codeFlow` only as fallback when Tushare `moneyflow` is unavailable; blank uses the limited free quota, which only supports delayed history windows and very few daily requests. | - | Optional |
| `STOCKAPI_URL` | StockAPI historical `codeFlow` endpoint URL. Defaults to `https://www.stockapi.com.cn/v1/base/codeFlow`; override it for private proxies or test deployments. | Official codeFlow URL | Optional |
| `AGENT_SELECTION_DEEP_DIVE_LIMIT` | Maximum L1 `watchlist_scan` candidates that enter stock-level deep-dive analysis; valid range is 1-5. The default deep-dives 4 names as a balance between coverage and latency. Higher values improve coverage but increase tool calls and latency. | `4` | Optional |
| `AGENT_TOOL_CALL_TIMEOUT_SECONDS` | Timeout for one Agent tool-call batch; slow tools degrade as tool failures instead of exhausting the full Trace run. Diagnostic-heavy tools such as `discover_watchlist_candidates`, `detect_market_regime`, `get_capital_flow`, `get_chip_distribution`, `get_tushare_financial_indicators`, and `get_volume_analysis` get higher outer wait floors so they can return structured diagnostics instead of being cut off by the 30s shell timeout. | `30.0` | Optional |
| `FUNDAMENTAL_RETRY_MAX` | Retry count for fundamental capabilities (including the first attempt) | `1` | Optional |
| `FUNDAMENTAL_CACHE_TTL_SECONDS` | Fundamental aggregation cache TTL (seconds), short cache to reduce repeated API pulling. | `120` | Optional |
| `FUNDAMENTAL_CACHE_MAX_ENTRIES` | Maximum entries for fundamental cache (evicted by time within TTL) | `256` | Optional |

Final Agent dashboards run a fact guard before being returned. Exact capital-flow values must match a successful `get_capital_flow` source chain, exact chip values must come from `get_chip_distribution`, and exact MA values must come from `calculate_ma` or `analyze_trend`. Missing evidence is rendered as `N/A` and recorded in `data_quality_warnings`. A-share buy quantities are also checked against the 100-share board-lot rule; odd-lot buy suggestions are replaced with "按100股整数倍".

> **Behavior Notes:**
> - `discover_watchlist_candidates` auto mode fills candidates in this order: AlphaSift YAML multi-factor recall, Sequoia pattern strategies, strong-sector constituents, then fixed fallback seeds. AlphaSift is integrated only as the L1 hard-filter/factor layer, without adding another LLM ranking step during candidate discovery.
> - In thesis-desk candidate discovery, `momentum_desk` is now the trend/pattern-continuation desk and primarily consumes Sequoia, AlphaSift, limit-up, and capital-flow-anomaly recalls. The `early_turn_desk` code key is kept for compatibility, but its business role is a supplemental reversal-structure desk: a low `range_pct_120` must be paired with explicit turn evidence, and low position alone no longer qualifies. Defensive regimes (`risk_off`/`panic`/`trending_down`) skip zero-quota momentum runs to avoid wasting LLM budget.
> - The Sequoia step in `scripts/daily_run.sh` runs `python scripts/update_sequoia_candidates.py --source tushare --trading-days 260`. It downloads full-market Tushare `daily` and `adj_factor` snapshots for missing trading dates, writes the SQLite database selected by `SEQUOIA_CANDIDATE_DB_PATH`, and maintains `000001.SH` (Shanghai Composite) plus `000300.SH` (CSI 300). During the first migration from a legacy Baostock database, per-symbol overlap-day scales preserve the existing adjusted-price basis. Completion metadata advances only after an unfiltered full-market snapshot succeeds, so smoke filters and `--index-only` cannot mark a partial update complete. The target date comes from the A-share trading calendar (current session after close, previous session before the open or on holidays); if Tushare has not published `index_daily` for that target yet, the script falls back to the newest published session with a `[WARN]`, records the actual written date, and resumes later instead of failing or blocking the fundamental-snapshot step. This path requires a valid `TUSHARE_TOKEN`; standalone calls without `--source` retain Baostock as the compatibility default.
> - After the Sequoia step, `scripts/daily_run.sh` runs Step 1b `python scripts/sync_main_db_daily.py`, which fills whole-market gaps in the main `data/stock_analysis.db` for the latest 30 sessions (one Tushare `daily` call per session, `INSERT OR IGNORE` never overwrites existing rows, complete sessions are not refetched) and mirrors `adj_factor` into `data/adj_factors.db`. A failed or unpublished session only logs `[WARN]` and is retried on the next run, without blocking the fundamental or news steps; WAL is checkpointed PASSIVE per session and TRUNCATEd at the end.
> - The Seed Pool quality page keeps one latest pool per `seed_date`. If the candidate pool is generated multiple times on the same day, the newer pool replaces the older one, and T+1 evaluation plus dashboard summaries use only the latest pool. Snapshot attribution first uses each seed's own `freshness`/`as_of`/`trade_date`; when those fields are missing, pools generated before 09:00 Beijing time are attributed to the previous natural day, for example, a pool generated before 09:00 on June 10 belongs to June 9.
> - Historical Seed Pool snapshots can be previewed with `python scripts/backfill_seed_pool_quality_from_traces.py --trace-root data/agent_traces --dry-run` and backfilled by removing `--dry-run`. Due T+1 evaluations can be run manually with `python scripts/evaluate_seed_pool_quality.py --days 30 --limit 500`. `scripts/daily_run.sh` step 4 remains opt-in; set `SEED_POOL_QUALITY_DAILY_EVALUATION_ENABLED=true` to evaluate automatically, with missing OHLC reported as structured skipped results for later retry.
> - Agent model context uses compact tool fact cards. High-risk metrics that are easy to misread, such as capital-flow and chip-distribution fields, receive short `field_semantics` guardrails from `src/agent/metric_semantics.py`; self-explanatory fields do not receive repeated explanations to protect context budget.
> - When Tushare reports an expired, invalid, or unauthorized token, the current process temporarily quarantines that credential. Later tools skip Tushare and continue through fallback sources instead of repeating the same doomed request. Install a valid `TUSHARE_TOKEN` and restart the process to resume probing.
> - `get_capital_flow` and `get_chip_distribution` retain successful results for up to five days; `get_sector_rankings` retains them for 36 hours. If live sources fail, a cache hit returns `status=stale`, `cache_age_seconds`, and `live_diagnostics`. Without a cache, the tool returns `status=unavailable` plus `provider_errors`. `unavailable` is a completed probe but is invalid as evidence; stale results keep their original data date and trigger refresh guidance.
> - If a configured StockAPI token lacks permission for the hot-sector endpoint, that endpoint is retried anonymously. Exhausted free quota still degrades normally. StockAPI exception URLs redact `token` and `api_key` query parameters before entering logs or traces.
> - Market-regime and forward-probability tools require a sufficient index history. A short cache no longer blocks Sequoia or Baostock fallback, and `000300` can use local `000300.SH` bars instead of remaining stuck on a one-row cache.
> - `get_tushare_stk_factor` returns MACD/KDJ/RSI/BOLL/CCI from Tushare `stk_factor`, calculated on front-adjusted prices. Its front-adjusted bars are historical daily snapshots and may differ from dynamic `pro_bar` qfq output or locally recalculated indicators. Cite the date and source when using it in reports.
> - `discover_watchlist_candidates` and `detect_market_regime` are multi-component heavy tools. The Agent Runner gives them a higher outer wait floor so they can return structured inner diagnostics instead of being cut off by the generic 30-second tool shell timeout.
> - `get_capital_flow` fails over through Tushare `moneyflow_dc` (Eastmoney semantics), `moneyflow_ths` (THS semantics), and legacy `moneyflow`, returning as soon as the first usable per-stock source succeeds. Raw amount fields are in 10k CNY and the tool exposes CNY. `selected_flow_source` tells which source populates the top-level fields, and `flow_sources` retains the selected successful source with its own semantics. Top-level `main_net_inflow/main_inflow_5d/main_inflow_10d` always uses the selected source's documented main/large-order definition; `net_inflow*` uses the selected source's own net-flow definition; `inflow_5d/inflow_10d` remain compatibility aliases for the selected main-flow definition. Do not mix DC, THS, and legacy moneyflow numbers as if they shared one statistical definition; check `selected_flow_source`, `main_inflow_definition`, and `net_inflow_definition` first. After the main response, a single-threaded background audit compares non-selected Tushare sources best-effort; date, direction, or magnitude conflicts are written only to `warnings/source_conflicts/capital_flow_audit`, never overriding top-level capital-flow fields or delaying the main path. When all Tushare sources are unavailable, it falls back to StockAPI historical `codeFlow`. Without `STOCKAPI_TOKEN`, the fallback can only query delayed history windows under the free quota and exposes the data date via `latest_date`.
> - `get_tushare_moneyflow_mkt_dc` is the Eastmoney broad-market capital-flow source for market liquidity context. It does not replace stock-level `get_capital_flow` or board-level `get_board_capital_flow`, and its amounts must not be added to stock or board flow numbers.
> - `get_board_capital_flow` is the unified board-flow entry point. It combines Eastmoney `moneyflow_ind_dc` (industry/concept/region), THS `moneyflow_ind_ths` (industry), and THS `moneyflow_cnt_ths` (concept) in one response. The tool normalizes units and field names only; it does not add different statistical definitions together. Compare board flows only after checking `selected_flow_source`, `source_definitions`, and `flow_sources`. Use `get_tushare_moneyflow_ind_ths` when the model needs the THS industry source alone; it is included in the theme-catalyst and momentum desk `tools_manifest` files.
> - **A-shares**: Returns aggregated capabilities by `valuation/growth/earnings/institution/capital_flow/dragon_tiger/boards`.
> - **ETFs**: Returns available items, marks missing capabilities as `not_supported`, and does not affect the original flow overall.
> - **US/HK stocks**: Returns `not_supported` fallback block.
> - Any exception uses fail-open logic, only logs errors without affecting the main technical/news/chip pipeline.
> - **Field contracts**:
>   - `fundamental_context.belong_boards` = related board list for the stock (currently populated for A-shares only; `[]` when unavailable);
>   - `fundamental_context.boards.data` = `sector_rankings` (sector rise/fall leaderboard, structure `{top, bottom}`);
>   - `get_stock_business_context` is the active company-name, industry, board, and business-summary entry point;
>   - `get_tushare_daily_basic`, `get_tushare_financial_indicators`, `get_tushare_financial_statements`, and `get_tushare_forecast` are the active valuation, financial-quality, statements, and earnings-guidance entry points;
>   - `get_stock_info` is deprecated from the Agent runtime registry and remains only for legacy implementation and read-only historical Trace compatibility.
> - The pre-desk `SeedFactPacket` uses `get_stock_business_context` for `industry/boards/business_summary`. Deep fundamental analysis uses the Tushare tools above and calls `search_stock_fundamentals` only when structured evidence remains incomplete.
>   - `AnalysisReport.details.belong_boards` = related board list in structured report details;
>   - `AnalysisReport.details.sector_rankings` = sector leaderboard in structured report details for board-linkage display.
> - **Sector leaderboard** uses a fixed fallback order: consistent with global priority.
> - **Timeout control** is a `best-effort` soft timeout: the stage will quickly degrade and continue execution based on the budget, but does not guarantee a hard interrupt of underlying third-party network calls.
> - `FUNDAMENTAL_STAGE_TIMEOUT_SECONDS=8.0` indicates the target budget for the newly added fundamental stage, not a strict hard SLA.
> - For a hard SLA, please upgrade to isolated child process execution in future versions to forcefully terminate timeout tasks.

### Other Configuration

| Variable | Description | Default |
|--------|------|--------|
| `STOCK_LIST` | Watchlist codes (comma-separated) | - |
| `MAX_WORKERS` | Concurrent threads | `3` |
| `MARKET_REVIEW_ENABLED` | Enable market review | `true` |
| `MARKET_REVIEW_REGION` | Market review region: cn (A-shares), hk (HK stocks), us (US stocks), both (all three markets) | `cn` |
| `SCHEDULE_ENABLED` | Enable scheduled tasks | `false` |
| `POSITION_WATCH_ENABLED` | Enable position-signal monitoring in the separate scheduler process | `true` |
| `SCHEDULE_TIME` | Scheduled execution time | `18:00` |
| `LOG_DIR` | Log directory | `./logs` |

> Behavior notes:
> - When `TICKFLOW_API_KEY` is configured, CN market review first tries TickFlow for main indices. Market breadth also tries TickFlow only when the current TickFlow plan supports universe queries.
> - TickFlow behavior is capability-based rather than just key-based: limited plans can still enhance main CN indices, while plans with `CN_Equity_A` universe query support also enhance market breadth.
> - The official quickstart documents `quotes.get(universes=["CN_Equity_A"])`, but online smoke tests confirmed two additional real-world constraints: universe access depends on plan permissions, and `quotes.get(symbols=[...])` has a per-request symbol limit.
> - TickFlow currently returns `change_pct` / `amplitude` as ratio values; this integration normalizes them to the project's percent convention so they match AkShare / Tushare / efinance semantics.
> - CN market review reports now use a post-market workstation layout with fixed market-temperature, index detail, sector Top tables, news catalysts, next-session plan, and risk sections. Missing data sources degrade by omitting or simplifying only the affected block.
> - Per-stock analysis, realtime quote priority, and sector rankings fallback remain unchanged.

---

## Docker Deployment

The image uses prebuilt frontend assets under `/app/static` at runtime, so the running `server` container does not require the `apps/dsa-web` source tree or runtime `npm`. If WebUI cannot be opened after Docker deployment, first verify that `/app/static/index.html` exists inside the container.

Official image registries:

- GHCR: `ghcr.io/mengfanjun020906/stockanalyser:<tag>`
- Docker Hub: `<DOCKERHUB_USERNAME>/stockanalyser:<tag>` (driven by the publisher's `DOCKERHUB_USERNAME` secret; the official release uses `mengfanjun020906/stockanalyser`)

### Quick Start

```bash
# 1. Clone repository
git clone https://github.com/MengFanjun020906/StockAnalyser.git
cd StockAnalyser

# 2. Configure environment variables
cp .env.example .env
vim .env  # Fill in API Keys and configuration

# 3. Start container
docker compose --env-file .env -f ./docker/docker-compose.yml up -d server     # Web service mode (recommended, provides API & WebUI)
docker compose --env-file .env -f ./docker/docker-compose.yml up -d analyzer   # Scheduled task mode
docker compose --env-file .env -f ./docker/docker-compose.yml up -d            # Start both modes

# 4. Access WebUI
# Port 8000 is bound to 127.0.0.1 only; use an SSH tunnel locally, or Caddy/Nginx on a server
# ssh -L 8000:127.0.0.1:8000 user@server-ip

# 5. View logs
docker compose --env-file .env -f ./docker/docker-compose.yml logs -f server
```

### Run Official Images Directly

If you do not want to keep the source tree on the target machine, you can run the published image directly:

```bash
# Web/API mode
docker pull mengfanjun020906/stockanalyser:latest
docker run -d \
  --name stockanalyser-server \
  --env-file .env \
  -p 8000:8000 \
  -v "$(pwd)/data:/app/data" \
  -v "$(pwd)/logs:/app/logs" \
  -v "$(pwd)/reports:/app/reports" \
  -v "$(pwd)/.env:/app/.env" \
  mengfanjun020906/stockanalyser:latest \
  python main.py --serve-only --host 0.0.0.0 --port 8000

# Scheduled-task mode
docker run -d \
  --name stockanalyser-analyzer \
  --env-file .env \
  -v "$(pwd)/data:/app/data" \
  -v "$(pwd)/logs:/app/logs" \
  -v "$(pwd)/reports:/app/reports" \
  -v "$(pwd)/.env:/app/.env" \
  mengfanjun020906/stockanalyser:latest
```

For pinned deployments or easier rollback, replace `latest` with a concrete version tag such as `v3.13.0`.

### Run Mode Description

| Command | Description | Port |
|------|------|------|
| `docker compose --env-file .env -f ./docker/docker-compose.yml up -d server` | Web service mode, provides API & WebUI (127.0.0.1 only) | 8000 |
| `docker compose --env-file .env -f ./docker/docker-compose.yml up -d analyzer` | Scheduled task mode, daily auto execution | - |
| `docker compose --env-file .env -f ./docker/docker-compose.yml up -d` | Start both modes simultaneously | 8000 |

### Docker Compose Configuration

`docker-compose.yml` uses YAML anchors to reuse configuration:

```yaml
version: '3.8'

x-common: &common
  build:
    context: ..
    dockerfile: docker/Dockerfile
  restart: unless-stopped
  env_file:
    - ../.env
  environment:
    - TZ=Asia/Shanghai
  volumes:
    - ../data:/app/data
    - ../logs:/app/logs
    - ../reports:/app/reports
    - ../.env:/app/.env
    - ../strategies:/app/strategies:ro

services:
  # Scheduled task mode
  analyzer:
    <<: *common
    container_name: stock-analyzer

  # FastAPI mode
  server:
    <<: *common
    container_name: stock-server
    command: ["python", "main.py", "--serve-only", "--host", "0.0.0.0", "--port", "${API_PORT:-8000}"]
    ports:
      - "${API_PORT:-8000}:${API_PORT:-8000}"
```

### `.env` and Volume Mapping

For both `docker run` and Compose, keep these two layers in mind:

- Environment injection: `--env-file .env` or Compose `env_file`
  This passes key/value pairs from `.env` into the container process environment.
- File mapping: `-v "$(pwd)/.env:/app/.env"` or Compose `../.env:/app/.env`
  This mounts the same `.env` file into the container so the Web settings page and backend read/write the same persisted config file.

Recommended host mappings:

- `./data:/app/data` for runtime data and database files
- `./logs:/app/logs` for logs
- `./reports:/app/reports` for generated reports
- `./strategies:/app/strategies:ro` for custom strategy YAML files

Optional static asset override:

- `./static:/app/static:ro`

### Common Commands

```bash
# View running status
docker-compose -f ./docker/docker-compose.yml ps

# View logs
docker-compose -f ./docker/docker-compose.yml logs -f server

# Stop services
docker compose --env-file .env -f ./docker/docker-compose.yml down

# Rebuild image (after code update)
docker compose --env-file .env -f ./docker/docker-compose.yml build --no-cache
docker compose --env-file .env -f ./docker/docker-compose.yml up -d server
```

### Manual Image Build

```bash
docker build -f docker/Dockerfile -t stock-analysis .
docker run -d \
  --name stockanalyser-server-local \
  --env-file .env \
  -p 8000:8000 \
  -v "$(pwd)/data:/app/data" \
  -v "$(pwd)/logs:/app/logs" \
  -v "$(pwd)/reports:/app/reports" \
  -v "$(pwd)/.env:/app/.env" \
  stock-analysis \
  python main.py --serve-only --host 0.0.0.0 --port 8000
```

---

## Local Deployment

### Install Dependencies

```bash
# Python 3.10+ recommended
pip install -r requirements.txt

# Or use conda
conda create -n stock python=3.10
conda activate stock
pip install -r requirements.txt
```

### Command Line Arguments

```bash
python main.py                        # Full analysis (stocks + market review)
python main.py --market-review        # Market review only
python main.py --no-market-review     # Stock analysis only
python main.py --stocks 600519,300750 # Specify stocks
python main.py --dry-run              # Fetch data only, no AI analysis
python main.py --no-notify            # Don't send notifications
python main.py --schedule             # Scheduled task mode
python main.py --debug                # Debug mode (verbose logging)
python main.py --workers 5            # Specify concurrency
```

---

## Scheduled Task Configuration

### GitHub Actions Schedule

Edit `.github/workflows/daily_analysis.yml`:

```yaml
schedule:
  # UTC time, Beijing time = UTC + 8
  - cron: '0 10 * * 1-5'   # Monday to Friday 18:00 (Beijing Time)
```

Common time reference:

| Beijing Time | UTC cron expression |
|---------|----------------|
| 09:30 | `'30 1 * * 1-5'` |
| 12:00 | `'0 4 * * 1-5'` |
| 15:00 | `'0 7 * * 1-5'` |
| 18:00 | `'0 10 * * 1-5'` |
| 21:00 | `'0 13 * * 1-5'` |

### Local Scheduled Tasks

```bash
# Start scheduled mode (default 18:00 execution)
python main.py --schedule

# Or use crontab
crontab -e
# Add: 0 18 * * 1-5 cd /path/to/project && python main.py
```

> Note: Scheduled mode reloads the saved `STOCK_LIST` before each run. If you also pass `--stocks`, it will not pin future scheduled executions to the startup snapshot; use a normal one-off run when you want to analyze a temporary stock list.
>
> When the built-in scheduler is started via `python main.py --schedule`, `python main.py --serve --schedule`, or an equivalent local mode, saving a new `SCHEDULE_TIME` from the WebUI will rebind the daily job on the next scheduler poll without restarting the process. The previous trigger time is removed instead of being kept alongside the new one.

---

## Notification Channel Configuration

### WeChat Work

1. Add "Group Bot" in WeChat Work group chat
2. Copy Webhook URL
3. Set `WECHAT_WEBHOOK_URL`

### Feishu

> ⚠️ **Key distinction**: `FEISHU_WEBHOOK_SECRET` (webhook signing secret) and `FEISHU_APP_SECRET` (Feishu App Secret) are two completely different configuration variables and cannot be used interchangeably.

**Minimum viable config (no security restrictions):**

```env
FEISHU_WEBHOOK_URL=https://open.feishu.cn/open-apis/bot/v2/hook/your_hook_token
```

**Step-by-step setup:**

1. **Create a Custom Bot in the target Feishu group**:
   - Open the group → tap the settings icon (top right) → **Group Bots** → **Add Bot** → **Custom Bot**
   - Enter a name for the bot, then copy the generated **Webhook URL** (format: `https://open.feishu.cn/open-apis/bot/v2/hook/...`)
2. Set `FEISHU_WEBHOOK_URL` to the URL you just copied.
3. Check the bot's **Security Settings** and add the corresponding config if any extra option is enabled:
   - **No extra security**: only `FEISHU_WEBHOOK_URL` is needed.
   - **Signature verification enabled**: copy the secret shown in Feishu into `FEISHU_WEBHOOK_SECRET`. **Both sides must be enabled or disabled together** — if Feishu has signing on but `FEISHU_WEBHOOK_SECRET` is missing (or vice versa), every request will be rejected.
   - **Keyword enabled**: copy the exact same keyword into `FEISHU_WEBHOOK_KEYWORD`. The app will prepend it to every message automatically; no need to change report templates.
   - **IP allowlist enabled**: make sure the outbound IP of your runtime (local / Docker / GitHub Actions each have different IPs) is on the allowlist.
4. `FEISHU_APP_ID` / `FEISHU_APP_SECRET` are for Feishu app / Stream Bot / cloud document flows only — they do **not** trigger group webhook notifications and must not be used instead of `FEISHU_WEBHOOK_URL`.

**Common failure causes:**
- Only `FEISHU_APP_ID` / `FEISHU_APP_SECRET` were set, but `FEISHU_WEBHOOK_URL` was not configured
- The bot has Signature security enabled, but `FEISHU_WEBHOOK_SECRET` was not set locally (or was mistakenly set to `FEISHU_APP_SECRET`)
- The bot has Keyword security enabled, but `FEISHU_WEBHOOK_KEYWORD` was not set locally
- The bot was not added to the target group, or group permissions block it from posting
- A Feishu IP allowlist is enabled and your runtime IP is not on the allowlist
- Message content too long: Feishu has a per-message length limit; the system auto-segments messages. For full content in a single document, configure Feishu Cloud Document (`FEISHU_APP_ID` / `FEISHU_APP_SECRET` / `FEISHU_FOLDER_TOKEN`)

For a full illustrated troubleshooting guide, see [docs/bot/feishu-bot-config.md](bot/feishu-bot-config.md).

### Telegram

1. Talk to @BotFather to create a Bot
2. Get Bot Token
3. Get Chat ID (via @userinfobot)
4. Set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`
5. (Optional) To send to Topic, set `TELEGRAM_MESSAGE_THREAD_ID` (get from Topic link)

### Email

1. Enable SMTP service for your email
2. Get authorization code (not login password)
3. Set `EMAIL_SENDER`, `EMAIL_PASSWORD`, `EMAIL_RECEIVERS`

Supported email providers:
- QQ Mail: smtp.qq.com:465
- 163 Mail: smtp.163.com:465
- Gmail: smtp.gmail.com:587

**Send different stock groups to different email recipients** (Issue #268, optional):
Configure `STOCK_GROUP_N` and `EMAIL_GROUP_N` to route different stock groups to different inboxes. `STOCK_LIST` still defines the actual analysis scope, so each `STOCK_GROUP_N` should be a subset of `STOCK_LIST`. This only changes email recipients; Telegram, WeChat, Webhook, and other channels still receive the full report for the entire `STOCK_LIST`. Market review emails are sent to all configured group recipients.

> GitHub Actions limitation: as of 2026-03-29, the repository's default `daily_analysis.yml` does not auto-import arbitrary numbered `STOCK_GROUP_N` / `EMAIL_GROUP_N` variables. If you only add them in repository Secrets / Variables without extending the workflow `env:` block, they will not reach the runtime process.

```bash
STOCK_LIST=600519,300750,002594,AAPL
STOCK_GROUP_1=600519,300750
EMAIL_GROUP_1=user1@example.com
STOCK_GROUP_2=002594,AAPL
EMAIL_GROUP_2=user2@example.com
```

### Custom Webhook

Supports any POST JSON Webhook, including:
- DingTalk Bot
- Discord Webhook
- Slack Webhook
- Bark (iOS push)
- Self-hosted services

Set `CUSTOM_WEBHOOK_URLS`, separate multiple with commas.

If AstrBot, NapCat, or a self-hosted service requires a custom request body, set
`CUSTOM_WEBHOOK_BODY_TEMPLATE`. The rendered value must be a JSON object. Prefer
`$content_json` so newlines and quotes stay valid JSON:

```env
CUSTOM_WEBHOOK_BODY_TEMPLATE={"msg_type":"text","content":$content_json}
```

Available placeholders: `$content_json`, `$content`, `$title_json`, `$title`.

### Discord

Discord supports two push methods:

**Method 1: Webhook (Recommended, Simple)**

1. Create Webhook in Discord channel settings
2. Copy Webhook URL
3. Configure environment variable:

```bash
DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/xxx/yyy
```

**Method 2: Bot API (Requires more permissions)**

1. Create application in [Discord Developer Portal](https://discord.com/developers/applications)
2. Create Bot and get Token
3. Invite Bot to server
4. Get Channel ID (right-click channel in developer mode)
5. Configure environment variables:

```bash
DISCORD_BOT_TOKEN=your_bot_token
DISCORD_MAIN_CHANNEL_ID=your_channel_id
```

If you need to receive Discord Slash Command / Interaction callbacks instead of only sending notifications to Discord, also copy the public key from `Discord Developer Portal -> General Information -> Public Key` and configure:

```bash
DISCORD_INTERACTIONS_PUBLIC_KEY=your_public_key
```

Without this public key, inbound Discord webhook requests are rejected.

### Slack

Slack supports two push methods. When both are configured, Bot API takes priority to ensure text and images land in the same channel:

**Method 1: Bot API (Recommended, supports image upload)**

1. Create a Slack App: https://api.slack.com/apps → Create New App
2. Add Bot Token Scopes: `chat:write`, `files:write`
3. Install to workspace and get Bot Token (xoxb-...)
4. Get Channel ID: channel details → copy channel ID at the bottom
5. Configure environment variables:

```bash
SLACK_BOT_TOKEN=xoxb-...
SLACK_CHANNEL_ID=C01234567
```

**Method 2: Incoming Webhook (Simple setup, text only)**

1. Create an Incoming Webhook in Slack App management page
2. Copy the Webhook URL
3. Configure environment variable:

```bash
SLACK_WEBHOOK_URL=https://hooks.slack.com/services/T.../B.../xxx
```

### Pushover (iOS/Android Push)

[Pushover](https://pushover.net/) is a cross-platform push service supporting iOS and Android.

1. Register Pushover account and download App
2. Get User Key from [Pushover Dashboard](https://pushover.net/)
3. Create Application to get API Token
4. Configure environment variables:

```bash
PUSHOVER_USER_KEY=your_user_key
PUSHOVER_API_TOKEN=your_api_token
```

Features:
- Supports iOS/Android
- Supports notification priority and sound settings
- Free quota sufficient for personal use (10,000 messages/month)
- Messages retained for 7 days

---

## Data Source Configuration

System defaults to AkShare (free), also supports other data sources:

### AkShare (Default)
- Free, no configuration needed
- Data source: Eastmoney scraper

### Tushare Pro
- Requires registration to get Token
- More stable, more comprehensive data
- Set `TUSHARE_TOKEN`

### Baostock
- Free, no configuration needed
- Used as backup data source

### YFinance
- Free, no configuration needed
- Supports US/HK stock data
- US stock historical and real-time data both use YFinance exclusively to avoid technical indicator errors from akshare's US stock adjustment issues

---

## Advanced Features

### Web research workspace

The research workspace keeps `/agent-trace` and existing session links. Selecting an example fills the editor without running an analysis. Select a past question to read it, or choose Continue to run it again. Small screens start with history collapsed, independently of the desktop preference. Clearing the local cache does not delete server records.

The verdict shows the action allowed by risk controls when available, separately from the original judgment and execution plan. Open the full report or select an evidence row to inspect the corresponding step. Session IDs, tool calls and token counts are in the observability tab. Check sources and diagnostics when a candidate pool is incomplete or uses fallback data. Scores only rank candidates within that pool.

**Decision-time evidence**. A-share selection and single-stock analysis read active, unexpired reports published and ingested in the last seven days as of the Shanghai decision time. Date-only historical cutoffs end at local midnight before the next day. Use an explicit timestamp for intraday replay. Later revisions are excluded when earlier versions cannot be reconstructed. The standalone sentinel wakes when its active window opens.

Positive news must pass existing gates and can only supplement existing candidates. Review material and counter-evidence cannot create candidates. Desk and deep-dive inputs and single-stock analysis include reported stages, hypothetical paths and verification questions. Denials and cancellations stop projections. See `news_audit` for deep dives and `local_news_evidence` for single-stock prefetch. The `explicit_headline_matches` field records verbatim matches of at least six characters, not inferred model adoption or impact.

News Signals lists stories newest first in Shanghai time. Choose a date or category and open a headline for the text, source and feedback. High association confidence requires a CLS stock tag and a matching name or code in the story. Name-only matches are medium. Topic mentions alone imply no beneficiary. These labels measure neither truth nor price direction. With `context=true`, details show up to four related stories within 14 days either side of publication, with shared terms and back navigation. Source-backed milestones can link different stages for the same subject without asserting a single transaction. Merged stories use matching originals. Company-only matches and hypothetical transmission paths are collapsed separately. Denials and cancellations prompt a review instead of showing a projection. These links do not establish causation or affect stock selection. The list API supports `timeline=true`, `offset` and `has_more`. Existing ranking, stock selection and maintenance APIs remain available.

Signal Preview displays the latest daily bar’s close and date, not a live quote. Expand the breakdown below the chart for score components and sources. Failed scans appear at the top. The candidate pool prioritizes the list and warnings; select a stock for evidence or open diagnostics for run details.

Paper trading does not place real orders. Expand the risk settings summary to edit limits; changes take effect at the next settlement. Chart pages load on demand. Refresh the page if assets fail to load after a deployment.

### Hong Kong Stock Support

Use `hk` prefix for HK stock codes:

```bash
STOCK_LIST=600519,hk00700,hk01810
```

### Multi-Model Switching

Configure multiple models, system auto-switches:

```bash
# Gemini (primary)
GEMINI_API_KEY=xxx
GEMINI_MODEL=gemini-3-flash-preview

# OpenAI compatible (backup)
OPENAI_API_KEY=xxx
OPENAI_BASE_URL=https://api.deepseek.com
OPENAI_MODEL=deepseek-v4-flash
# deepseek-chat / deepseek-reasoner remain compatible, but DeepSeek marks them deprecated after 2026/07/24
```

### Advanced Model Routing (Powered by LiteLLM)

See [LLM Config Guide](LLM_CONFIG_GUIDE_EN.md). Most users only need to think in terms of primary models, fallback models, and channels; this section is for expert users who want direct access to the underlying [LiteLLM](https://github.com/BerriAI/litellm) routing capabilities. No separate Proxy service is required.

**Two-layer mechanism**: Same-model multi-key rotation (Router) and cross-model fallback are independent.

**Multi-key + cross-model fallback example**:

```env
# Primary: 3 Gemini keys rotate; Router switches on 429
GEMINI_API_KEYS=key1,key2,key3
LITELLM_MODEL=gemini/gemini-3-flash-preview

# Cross-model fallback: when all primary keys fail, try Claude → GPT
# Requires ANTHROPIC_API_KEY, OPENAI_API_KEY
LITELLM_FALLBACK_MODELS=anthropic/claude-3-5-sonnet-20241022,openai/gpt-4o-mini
```

> ⚠️ `LITELLM_MODEL` must include provider prefix (e.g. `gemini/`, `anthropic/`, `openai/`). Legacy `GEMINI_MODEL` (no prefix) is only used when `LITELLM_MODEL` is not set.

**Vision model (image stock code extraction)**: See [LLM Config Guide - Vision](LLM_CONFIG_GUIDE_EN.md#41-vision-model-image-stock-code-extraction).

### Debug Mode

```bash
python main.py --debug
```

Log file locations:
- Regular logs: `logs/stock_analysis_YYYYMMDD.log`
- Debug logs: `logs/stock_analysis_debug_YYYYMMDD.log`
- API entrypoints (`python server.py` or `python main.py --serve-only`) keep uvicorn / FastAPI logs in `logs/api_server_YYYYMMDD.log` and its debug file.
- WebUI entrypoint (`python webui.py`) writes to `logs/web_server_YYYYMMDD.log` and its debug file.

Debug logs keep the app's own DEBUG messages, but LiteLLM internals default to `WARNING` to avoid token-level third-party noise during streaming generation. To inspect LiteLLM internals temporarily, set `LITELLM_LOG_LEVEL=DEBUG` in `.env`.

### SQLite Write Stability

For file-based SQLite databases, the app now enables `WAL` and sets `busy_timeout` on connection startup. `save_daily_data()` also uses a batch atomic upsert on `(code, date)` to reduce lock contention during bulk writes and concurrent callbacks.

You can tune the behavior in `.env`:

| Variable | Default | Description |
|----------|---------|-------------|
| `SQLITE_WAL_ENABLED` | `true` | Enable `journal_mode=WAL` for file-based SQLite |
| `SQLITE_BUSY_TIMEOUT_MS` | `5000` | SQLite lock wait timeout in milliseconds |
| `SQLITE_WRITE_RETRY_MAX` | `3` | Max retries for `database is locked` / `database table is locked` errors |
| `SQLITE_WRITE_RETRY_BASE_DELAY` | `0.1` | Base backoff delay in seconds for exponential write retries |

---

## Backtesting

**Daily featured paper books**

With `AGENT_PAPER_TRADING_ENABLED=true` and `main.py --schedule`, the existing 30-minute task settles local bars on weekdays after 18:00 by default. A follows explicit decisions, including approved one-session orders. B follows engine price zones. C and E use c.db and e.db for the pullback and gap/trend rules below. They read successful wait, monitor or open report picks completed from the previous session’s 09:30 opening (inclusive) to the current session’s 09:30 opening (exclusive), China time. Legacy reports without a reliable completion time still use the session following the folder date. These hypothetical trades include conditional picks without granting order authority. No new selection or LLM call occurs. Missing bars or scheduler downtime can cause missed sessions.

**Next-session orders in book A**

With both daily selection and paper trading enabled, scheduled allocation reads the settled cash, equity and holdings of book A. An empty ledger uses the configured initial capital (default CNY 100,000). Subsequent reports use the balance without topping up, including at zero. A ledger or calendar error leaves research available with no new paper orders. Interactive selection receives no virtual funding.

Book A retains explicit opens. It also checks `final_report_json.paper_orders` from the most recent scheduled report completed between the previous close at 15:00 and the current open at 09:30 exclusive, Shanghai time. A proposal must specify a separate simulated weight, match a complete pricing scenario and use the preceding session's quote. The judge must accept unchanged, wait and explicitly list each approved symbol in `approved_paper_codes`. A wait alone grants no permission. Books B, C and E retain their own rules.

New selection reports distinguish two kinds of wait. Check the status of each symbol even when the headline says “等待入场”.

- **等待入场 (pending entry)**. Book A shows the approved session, opening or closing check, range and simulated weight cap. A longer research horizon does not extend the order. In interactive selection, an accepted conditional plan with available cash and verified levels, stop and validity requires manual confirmation. It places no order.
- **暂时观望 (watch only)**. Reaching the observation range calls for review. Research remains available without an account.

`final_report_json.entry_status` and `decision_plans[symbol].entry_status` capture the report and symbol states at publication (`pending_entry` or `watch_only`). Neither field authorizes execution. Check the paper trading review for fills and expiry reasons after settlement. Archived reports retain their original wording.

Only the specified opening or closing print inside the approved interval qualifies. An intraday touch is insufficient. Closing entries are cancelled if the stop was touched earlier. Missing quotes, suspended names, single-price sessions and additional non-price conditions cannot fill. These daily-bar simulations assume fills at the observed print without queue or slippage modeling. Cash, position limits, drawdown rules, fees and lot sizes are checked at settlement. The order expires after one session. Trades use source `daily_conditional` and follow existing T+1 and exit rules. Old reports receive no retroactive orders. Compare book A separately before and after deployment.

New selections share portfolio conditions and invalidation references through `final_report_json.decision_plans` and `featured_picks`. The default verdict shows the decision first. Expand the report for individual conditions and risk details. Conflicting levels suspend execution. Missing allocations no longer imply a default starter position. Both scheduled inline and manual standalone verdicts are supported. Conflicting verdicts, expired picks and explicit same-day or future quote dates are skipped. Experimental books still apply their own pricing formulas.

The dashboard exposes `execution_history` for the last five recorded settlements, including fill outcomes, price misses, constraints and skipped inputs. Older entries without diagnostics are omitted. Repeating a settlement replaces the same day's observations.

Single-stock charts retain the dated snapshot and optionally append up to 90 calendar days of local daily bars via `forward`. Each scenario includes its stop, confirmation deadline and available price/volume checks. Missing or inconsistent price basis prevents the overlay. Rolling indicators use available daily bars. These checks neither change the original verdict nor place orders.

Each new book limits positions to three, each budget to 15% and planned loss to 0.5% of prior equity including estimated costs, subject to tighter user caps. Stops sit 1.5 ATR below entry. T+1 applies. Exit at the next tradable close unless stopped earlier that session. Gaps and locked markets can exceed the risk budget. Drawdown protection freezes entries only for C and E. API book identifiers now include C and E. Run `rtk .venv/bin/python scripts/run_paper_trading.py --report-only` for featured_sessions and comparison.common_window once shared dates exist. Revert code and restart the scheduler to roll back without deleting ledgers.

**Featured execution grid**

After the selection replay, run `rtk .venv/bin/python scripts/featured_execution.py selection-alpha.json > execution.json`. Deduplicated featured picks compare the rebuilt primary plan, next open, a one-session half-ATR pullback, a confirmed 20-day breakout and a trend/gap switch. The switch assumes immediate execution at the observed open. Fixed exits close on holding day 2, 3, 5 or 10 without additional stops. Dynamic exits use a 1.5 ATR trailing stop, 2 ATR target and ten-day timeout from the session after entry. Net returns equally weight opportunity dates with cash at zero. Per-trade returns exclude cash. Offline only.

**Historical selection reports**

Run `rtk .venv/bin/python scripts/selection_alpha_replay.py > selection-alpha.json`. Use `--data` for an alternative directory containing agent_traces, stock_analysis.db, adj_factors.db and factor_eval_cache. This offline replay requires cached 000985.CSI prices. Reports now put opportunity and execution picks first and move ordinary watch names into the body. The two-session review note changes neither order validity nor scheduling or paper trading.

Successful reports with wait, monitor or open decisions are evaluated from the first Shanghai open strictly after completion (legacy records use the end of the trace date) to the second, fifth, tenth and twentieth session closes. Picks are deduplicated by entry date and symbol, then weighted equally within and across entry dates. Factor-adjusted stock returns are compared with the index over matching dates. Net excess includes reference costs and slippage. Missing data, one-price endpoints and immature windows are counted. Paired spreads compare groups in the same report before averaging by entry day. The remaining pool comparison requires picks to be in the original pool. Spreads are percentage points, without factor neutralization. Windows can overlap. Results do not measure actual fills or account returns.

**Reading a selection report without an account**

Daily and interactive selection use the same research stages. The existing `account_fit` score measures risk preference and holding horizon. Discovery, screening, deep dives and pricing receive no automatic account summary. Amounts typed into the original question remain visible.

New reports store per-symbol research under `final_report_json.opportunity_plans`. Check the entry zone, confirmation, chase limit, stop, invalidation, exit target, validity and review trigger. A research pick may still need an exit target, expiry or review trigger. An unconfirmed pricing scenario leaves only deep-dive observations. Conflicting prices require review. Fallback pricing uses stock-specific anchors and keeps statistical references separate.

`account_execution` distinguishes no account, unknown cash, nonpositive cash and positive cash. Only the last allows personal sizing or an immediate opening, subject to market and risk checks. The original paper book follows execution decisions. Featured shadow books can test research picks independently. Archived reports remain unchanged.

**Offline decision experiments**

Run `rtk .venv/bin/python scripts/decision_experiments.py --output reports/decision-run-01` with a fresh output directory. The same `--data` option applies. Both replays share the paper book's inline verdict, structured pick and validity rules. An internal benchmark gap on a locally recorded mainland session stops the replay. The command reads local archives without calling models, sending notifications or placing orders. Keep `report.md` and `results.json` private. The latter includes per-run decisions, exclusions, paired comparisons and hypothetical trades.

New selections retain normalized allocation actions before and after market controls and after account controls, before review in `stock_selection.json` under `allocation_audit`, including the timestamp and fallback source. This snapshot contains no balances. See `opening` and `audit[].opening` for the breakdown. Reused allocations and conflicting sources are excluded. Legacy runs use ordered events and approximate session timing from directory timestamps. The experiment compares hypothetical market vetoes against revision 50b6392. It cannot reconstruct missing pre-control decisions. Failed scheduled selections are reported separately. Model decisions and trading permissions are unchanged.

Keep original rejections fixed. Compare the highest total, each leave-one-component-out ranking and an equal-weight basket. Split ties equally. Exclude fallback rounds, fewer than two eligible symbols, inconsistent or out-of-range eligible scores and incomplete prices. Average paired differences within each opening date before averaging across dates, retaining unchanged days. Compare single final picks only within the same eligible basket. Removing points measures ranking sensitivity only.

Cross open, pullback and trend entries with and without a 1.5 ATR protective stop from day two. Exit by the second close. Use the paper book's raw trailing history and adjust future prices to the prior session's units. Report unchanged-factor results separately. Unfilled slots earn zero. No portfolio sizing is applied. Blocked single-stock opens are hypothetical comparisons. Neither the risk gate nor the debate can be judged causally from these observations.

**Offline A-share entry comparison**

H uses F when the close exceeds the 20-day average, that average exceeds the 60-day average and it has risen over five sessions. H abstains when all three comparisons reverse and uses C otherwise. I requires H's original reversal confirmation and a close at or above the entry ceiling on the same day.

Pass `--sessions 2026-06-01 2026-06-02 --details` to assign each symbol to one date by hash instead of rolling windows. Skip missing sessions. Save two disjoint batches with different sample offsets and dates, then run `rtk .venv/bin/python scripts/pricing_entry_compare.py early.json late.json`. Repeated symbols and overlapping validation periods are rejected. All nine rules share the same resolved windows. Cash and unfilled signals earn zero. The mean per equal-sized opportunity is measured in basis points. Both absolute return and improvement over A must remain positive before and after independently removing their strongest signal date. Only the highest early mean among qualifying candidates is checked for repeat performance. This is exploratory and never promotes a live rule.

For a wider sample use `rtk .venv/bin/python scripts/pricing_entry_replay.py --sample-size 240 --workers 5 --windows 5 --stride 20 --details`. Six-digit local codes starting with 0, 3 or 6 are ordered by SHA-256. Use `--sample-offset 240 --sample-size 300` on the same database for a disjoint batch. Short histories are counted under skipped. Historical fill percentages exclude unevaluable and UNRESOLVED signals and do not predict future fills. Deterministic backtests apply slippage to the lower open on a gap through the stop. A locked limit-down stop carries to the next tradable open or remains unevaluable at timeout.

F independently tests pullbacks in supportive weeks above a rising ten-day average. The stop sits 0.25 ATR below the three-day low. The prior 20-day high caps the target unless D confirms a breakout, allowing a range extension of up to 2 ATR. Closer resistance still binds. The maximum entry preserves at least 1.20 net reward/risk after costs and respects price, width and stop constraints. G adds E's reclaim confirmation to F.

For unfilled orders whose entire order window stayed above the limit, `net_rr_at_low` measures reference net reward/risk at that window's low. The `below_minimum_at_low` count is a hindsight diagnostic only.

Run `rtk .venv/bin/python scripts/pricing_entry_replay.py --windows 12 --stride 5 --details` against local read-only SQLite. Use `--db` or `--symbols 600519 002475` to override the database or historical plan universe. Omit `--details` for totals. Each symbol gets up to 12 windows spaced five bars apart with 37 forward bars. Review counts cover the entire database separately. New reports distinguish absent, disabled, unfinished and missing dimension verdicts.

A rebuilds the original primary plan from 720 bars without current chip data. B checks all clusters and prefers the nearest eligible support. C and D independently add a closer retest in supportive weeks. C requires a rising 10-day average near the five-day low and a close 0.3–1 ATR above that low. D requires a close up to 1 ATR above the previous 20-day high on at least 1.5 times prior 20-day average volume. These setups substitute trend or volume evidence for multi-family clustering and retain resistance, stop and net reward/risk checks. E adds bullish closes reclaiming the entry ceiling after touch to B's confirmation options. Next-session limit orders, price limits, T+1 and reference costs still apply. No production plans or paper orders are written.

`distinct_touches` counts symbol/date pairs. `missed_after_rally` counts evaluable selected windows with no fill and a fifth-day close up at least 3%. `mean_net_pct` covers closed trades only and is null without them. Windows may overlap and symbol selection is biased. Diagnostics can overlap and C/D diagnostics describe only the extra setup. Results convey neither portfolio performance nor account permission.

The backtesting module automatically validates historical AI analysis records against actual price movements, evaluating the accuracy of analysis recommendations.

### How It Works

1. Selects `AnalysisHistory` records past the cooldown period (default 14 days)
2. Fetches daily bar data after the analysis date (forward bars)
3. Infers expected direction from the operation advice and compares against actual movement
4. Evaluates stop-loss/take-profit hit conditions and simulates execution returns
5. Aggregates into overall and per-stock performance metrics

### Operation Advice Mapping

| Operation Advice | Position | Expected Direction | Win Condition |
|-----------------|----------|-------------------|---------------|
| Buy / Add / Strong Buy | long | up | Return >= neutral band |
| Sell / Reduce / Strong Sell | cash | down | Decline >= neutral band |
| Hold | long | not_down | No significant decline |
| Wait / Observe | cash | flat | Price within neutral band |

### Configuration

Set the following variables in `.env` (all optional, have defaults):

| Variable | Default | Description |
|----------|---------|-------------|
| `BACKTEST_ENABLED` | `true` | Run backtests after daily analysis and automatic reviews in scheduled mode. Manual actions remain available when disabled. |
| `BACKTEST_EVAL_WINDOW_DAYS` | `10` | Evaluation window (trading days) |
| `BACKTEST_MIN_AGE_DAYS` | `14` | Only backtest records older than N days to avoid incomplete data |
| `BACKTEST_ENGINE_VERSION` | `v1` | Engine version, used to distinguish results when logic is updated |
| `BACKTEST_NEUTRAL_BAND_PCT` | `2.0` | Neutral band threshold (%), ±2% treated as range-bound |

### Auto-run

With `BACKTEST_ENABLED=true`, `python main.py --schedule` or the Docker `analyzer` checks on startup and every 30 minutes. It waits for the latest closed Shanghai session and whole-market daily data, using a 15:30 China time cutoff. Each job records its progress independently in `data/agent_reviews/automatic_reviews.json`. Failed jobs retry after 30, 60 and 120 minutes, then every six hours. Check the scheduler logs for `[AutoReview]`. While waiting for daily data, the worker can resume pending work on the previous verified session. Unsupported Beijing listings, including 920 codes, are counted as skipped for minute data.

The worker evaluates archived selection and single-stock decisions over 7 and 30 sessions, fills outstanding next-session evaluations for the latest snapshot on each of the last 200 seed dates and rebuilds entry backtests. It refreshes the CSI All Share cache and missing five-minute bars for Shanghai and Shenzhen as needed. The daily selection branch also evaluates eligible analysis history in batches of 200. Manual controls remain available. Reviews do not run models, send notifications or modify trading decisions.

For web single-stock traces without a selection report, reviews use the archived risk gate action. Entry, position and risk reviews require a completed report, passing or repaired quality, a matching symbol and a recognized action. No trade direction is inferred from Q&A or fallback text.

### Evaluation Metrics

Enable both `BACKTEST_ENABLED` and `NEWS_SIGNAL_OUTCOME_SETTLEMENT_ENABLED` to include offline news settlement in the post-close worker. The `news` checkpoint tracks progress. Run `python scripts/analyze_news_outcomes.py` to summarize company signals observable before entry. Earlier mentions are audited separately from evidence used by the selection process. No selection weights change.

| Metric | Description |
|--------|-------------|
| `direction_accuracy_pct` | Direction prediction accuracy (expected direction matches actual) |
| `win_rate_pct` | Win rate (wins / (wins + losses), excludes neutral) |
| `avg_stock_return_pct` | Average stock return percentage |
| `avg_simulated_return_pct` | Average simulated execution return (including SL/TP exits) |
| `stop_loss_trigger_rate` | Stop-loss trigger rate (only counts records with SL configured) |
| `take_profit_trigger_rate` | Take-profit trigger rate (only counts records with TP configured) |

---

## Local WebUI Management Interface

The WebUI and FastAPI API share the same service process. After startup, use the browser workspace for configuration management, manual analysis, task progress, historical reports, backtesting, portfolio management, and smart import. Authentication, cloud-server access, and API usage details are covered below.

### FastAPI API Service

FastAPI provides RESTful API service for configuration management and triggering analysis.

### Startup Methods

| Command | Description |
|------|------|
| `./start_all.sh` | Start local Neo4j and the FastAPI backend, defaulting to Neo4j `7687`/`7474` and backend `8000`; the backend serves both the Web UI and the API, and frontend assets are checked/built automatically before startup; set `START_NEO4J=false` to skip Neo4j, or `START_WEB=true` to also run Vite on `5173` for hot reload |
| `./stop_all.sh` | Stop the local backend, frontend, and Neo4j container started by `start_all.sh`; set `STOP_NEO4J=false` to keep Neo4j running |
| `python main.py --serve` | Start API service + run full analysis once |
| `python main.py --serve-only` | Start API service only, manually trigger analysis |

### Features

- **Configuration Management** - View/modify watchlist
- **Backtest Validation** - Evaluate historical analysis accuracy, query direction win rate and simulated returns
- **API Documentation** - Visit `/docs` for Swagger UI

### API Endpoints

| Endpoint | Method | Description |
|------|------|------|
| `/api/v1/usage/summary?period=today|month|all` | GET | Query LLM call counts and token usage grouped by call type and model |
| `/api/v1/backtest/run` | POST | Trigger backtest |
| `/api/v1/backtest/results` | GET | Query backtest results (paginated) |
| `/api/v1/backtest/performance` | GET | Get overall backtest performance |
| `/api/v1/backtest/performance/{code}` | GET | Get per-stock backtest performance |
| `/api/health` | GET | Health check |
| `/docs` | GET | API Swagger documentation |

> Note: the Web home page and strategy-chat page have been removed, so `/api/v1/analysis/*`, `/api/v1/history/*`, `/api/v1/agent/chat*`, and `/api/v1/agent/skills` are no longer available. Stock analysis and report generation remain available through the CLI, scheduled jobs, and the bot; Agent traces remain available through `POST /api/v1/agent/trace/run` and `POST /api/v1/agent/trace/stream`.

**Usage examples**:
```bash
# Health check
curl http://127.0.0.1:8000/api/health

# Query today's LLM usage
curl "http://127.0.0.1:8000/api/v1/usage/summary?period=today"

# Trigger backtest (all stocks)
curl -X POST http://127.0.0.1:8000/api/v1/backtest/run \
  -H 'Content-Type: application/json' \
  -d '{"force": false}'

# Trigger backtest (specific stock)
curl -X POST http://127.0.0.1:8000/api/v1/backtest/run \
  -H 'Content-Type: application/json' \
  -d '{"code": "600519", "force": false}'

# Query overall backtest performance
curl http://127.0.0.1:8000/api/v1/backtest/performance

# Query per-stock backtest performance
curl http://127.0.0.1:8000/api/v1/backtest/performance/600519

# Paginated backtest results
curl "http://127.0.0.1:8000/api/v1/backtest/results?page=1&limit=20"
```

### Custom Configuration

Modify default port or allow LAN access:

```bash
python main.py --serve-only --host 0.0.0.0 --port 8888
```

### Supported Stock Code Formats

| Type | Format | Examples |
|------|------|------|
| A-shares | 6-digit number | `600519`, `000001`, `300750` |
| BSE (Beijing) | 8/4/92 prefix, 6-digit | `920748`, `838163`, `430047` |
| HK stocks | hk + 5-digit number | `hk00700`, `hk09988` |

### Notes

- Browser access: `http://127.0.0.1:8000` (or your configured port)
- After analysis completion, notifications are automatically pushed to configured channels
- This feature is automatically disabled in GitHub Actions environment

---

## FAQ

### Q: Push messages getting truncated?
A: WeChat Work/Feishu have message length limits, system already auto-segments messages. For complete content, configure Feishu Cloud Document feature.

### Q: Data fetch failed?
A: AkShare uses scraping mechanism, may be temporarily rate-limited. System has retry mechanism configured, usually just wait a few minutes and retry.

### Q: How to add watchlist stocks?
A: Modify `STOCK_LIST` environment variable, separate multiple codes with commas.

### Q: GitHub Actions not executing?
A: Check if Actions is enabled, and if cron expression is correct (note it's UTC time).

---

## Portfolio Web Notes

### Manual FX refresh on `/portfolio`

- The FX status card on the Web `/portfolio` page includes a manual refresh action.
- The button calls the existing `POST /api/v1/portfolio/fx/refresh` endpoint and reloads snapshot/risk data only.
- If upstream FX fetch fails, the page may still remain stale after refresh and will explain the fallback result inline.
- When `PORTFOLIO_FX_UPDATE_ENABLED=false`, the refresh API returns an explicit disabled status and the page shows that online FX refresh is disabled instead of implying that no refreshable pairs exist.
- Portfolio snapshot `positions[]` now includes price metadata such as `price_source`, `price_date`, `price_stale`, and `price_available`. Today's snapshot uses the historical close first and only falls back to realtime quotes when no close exists, while historical `as_of` snapshots stay on historical-close semantics and no longer silently treat cost basis as the current price. Missing-price positions are marked with `price_available=false` and excluded from market value / unrealized PnL totals.

## Agent Tool Data Cache And Persistence

- `get_daily_history` first tries to reuse local `stock_daily` daily-bar cache; when the cache is fresh and contains at least the report default of 30 records, it avoids another external data-source request.
- If Agent asks for more days than the local cache contains, the tool returns the available records and marks the response with `partial_cache=true`, `requested_days`, and `actual_records`.
- When the cache is missing or stale, the tool keeps the original data-source fetch path; successful fetches are written back to `stock_daily` on a best-effort basis, and write failures do not block the Agent response.
- `search_stock_news` expands through 7-, 14-, and 30-day windows. Results must directly mention the company name or ticker in their title, snippet, or URL; quote, F10, and announcement-directory landing pages do not count as news. It returns dated matches as verified recent news; undated matches are returned as `date_unverified/partial` instead of being presented as zero news. Per-window raw, irrelevant, static-page, stale, and error counts are retained in `window_attempts`. Verified and undated candidates are persisted to `news_intel` on a best-effort basis, with undated rows keeping `published_date=null`. `search_comprehensive_intel` keeps its dimension-specific persistence behavior.
- `search_openinvest_news` wraps `vendor/openInvest/services/news_sources` as an Agent tool. It uses `yfinance.Ticker.news` by default for ticker-linked news, while RSS and DDGS are optional sources. DDGS requires extra dependencies such as `ddgs`; missing dependencies or per-source failures are reported in `source_chain` instead of failing the whole tool.
- `get_realtime_quote` does not use `stock_daily` as a realtime-quote cache and does not write intraday quotes into the daily-bar table; realtime quote caching should use a dedicated realtime store if needed.
- When `AGENT_ANALYSIS_MODE=planning_execute` is used for normal single-stock Agent analysis, the backend best-effort builds `AgentUserContext` from `PortfolioService.get_portfolio_snapshot()` and injects account, position, cost, exposure, and unrealized PnL context into the Planner. If context construction fails, analysis falls back to no-account context instead of failing the request.
- `get_realtime_quote` also returns `market_session`, `query_date`, `quote_trade_date`, `price_label`, `change_pct_label`, and `freshness_note`. On closed or non-trading days, Agent reports must label price as the latest available quote as of the last trading day and label percentage change as the latest trading-day change instead of saying "today's change".

### Agent Trace Debug View

Financial Research matches question keywords to read-only tool groups in `src/agent/research_catalog.py` and resolves them against the current executor. The research plan records `capabilities`. Inspect `report_quality.available_tools` for available tools and `report_quality.evidence` for individual call outcomes and identifiable sources. Register new tools explicitly in their group and run `tests/test_research_catalog.py`.

Automatic routing accepts factual questions about individual securities and drops fuzzy issuer matches from theme rankings. Supplier rankings seek supply, contract or delivery evidence. Samples or denials alone cannot establish supply. Fund lookups are reserved for ownership questions. Industry rankings check the requested direction and count distinct rows.

Mainland issuer queries check returned codes, dates and relevant values for buybacks, dividends, unlocks, pledges, holder trades, earnings forecasts and preliminary results, margin data, block trades and exchange trading disclosures. Independent record requests can run together and retry gaps. Institutional seat net flows are separate from totals across all seats. Empty results cannot establish absence. Multi-day margin checks count distinct dates without guaranteeing calendar continuity or completeness.

Inspect `report_quality.evidence_audit.steps` for coverage. An `issuer` step checks identity only. Model review handles specific claims in this case. Questions without dedicated steps use the existing knowledge, scenario or general review path. A successful review does not guarantee independent recalculation. See `tests/test_research_transfer.py` for offline regressions. Live data and model quality require separate evaluation.

Undated theme membership and related ranking queries use current snapshots even when the model supplies an extra date. Explicit historical requests retain dated membership. Automatic routing recognizes targeted disclosure, investor Q&A and segment questions for a single security while preserving explicit modes and trade requests. Purely hypothetical examples skip external data unless current or actual figures are requested.

General distinctions can use offline explanations when no issuer, time or source is requested. Explicit sourcing requests retain retrieval. Questions about implemented dividends check the implementation status and payment date against the research date. Registration dates and pre-tax amounts are checked when requested.

For named mainland issuers with an unambiguous reporting period and supported fields, review retains up to eight rows per statement. It checks identifiers, periods and publication dates. Identical amounts count once. Conflicts, wrong periods and missing amounts leave evidence gaps. If prose review fails, complete figures can still produce a comparison table. Missing scope metadata cannot establish consolidated or parent-only reporting. Supplier rankings check product identifiers and delivery stage. Direct statements remain visible when supplier identity alone falls short of batch delivery evidence. See `tests/test_research_acceptance.py`.

Research supports 1–240 recent stock return intervals and the current or previous calendar week or month for one named mainland index from the six main market benchmarks. The index calculation uses a 15:00 Beijing cutoff and requires a matching calendar, daily bars and the preceding session’s close. It rejects stock substitutes. Stock calculations use consecutive observed closes without separately checking suspensions or calendar completeness. Multi-stock comparisons require aligned dates and omit the single-series chart.

Maximum drawdown measures the drop from a prior closing peak including the baseline. Reports show its magnitude. Daily volatility uses the sample standard deviation of simple daily returns with at least two observations. Annualization assumes 252 sessions. Pure numeric answers may be rendered directly. Explanations and additional questions retain model review.

Return charts match the requested security and window. Simple return questions may use deterministic close-price calculations, marked by `report_quality.recomputed` separately from model review. Industry rankings combine matching nested labels only when return, market cap, advance and decline counts and leading stock agree. Disclosure excerpts are prioritized across searches before deduplication. With two steps left, revision uses existing material to reserve a final review.

With enough steps, complex questions use an `execution_plan` that limits each turn to the tools for its current stage. Relationship rankings cross-check retrieved theme members against news before looking up disclosures and replies. Missing matches prompt a focused search. Membership order carries no ranking weight. Sector explanations start with dated movers. Combined profitability and revenue breakdown comparisons align periods before looking up missing issuers. Stages share a six-turn model budget including room for review. `evidence_audit.stages` records each stage, available tools and observations.

Current theme rankings about listings or shareholdings can match unambiguous local issuer names in dated articles, including issuers outside the theme list. Supplementary filing searches cover 40 days before to seven days after the article, capped at the research date. Within the existing time and model limits, the controller can add two index searches per eligible turn, a clarification or unusual trading filing in the penultimate evidence turn and up to five issuers in the last one. Stage records list automatically added codes in `supplemented`.

The final evidence batch can add up to two Shenzhen issuer replies by fund name. If the keyword search misses, the latest page is checked before confirming issuer, date and response details. Only explicit completed payments matching the issuer and fund in the filing are shown. Payment does not establish where the fund invested.

Research history retains incomplete status. Sources open in a new tab and narrow layouts stack filing details by company. The research process shows evidence coverage with review notes collapsed, falling back to the original checks for older reports.

Listing rankings distinguish investments, denials and fund mentions. Adaptation, fund registration or news alone cannot qualify an issuer. Cross-page extraction requires a uniquely defined target and an explicit issuer-level percentage in the same filing. If ranking coverage fails, the system skips model review of the discarded ranking, retains incomplete status and can return a page-linked table in `evidence_audit.investment_rows`. Filing dates matter since subsequent ownership changes may be missing.

 Sector explanations that fail review can still show same-day headlines about observed leaders before the snapshot, without claiming causation. Issuer matching filters common publisher credits and forum suffixes. Source lists deduplicate identical titles. Sector review uses structured rankings and news summaries. For percentage point comparisons with two ticker codes, the verification table subtracts unrounded values in question order and preserves missing values.

The planner's `evidence_plan` lists question-specific requirements. The report's `evidence_audit` records coverage, missing issuer codes, potential disagreements and the reason for stopping. For mainland company rankings based on actual relationships, each numbered row needs a six-digit code and corresponding dated disclosure or company reply. IPO questions also require a dated report about the event. Coverage does not confirm a rumor. Segment comparisons check periods and dimensions, while return statistics check the requested trading window. One follow-up pass may reuse prior evidence.

Opposing statements about ownership, cooperation or orders for the same code from separate documents, including at least one company source, can stop the run with dated links and an incomplete answer. The wording check can miss complex negation or flag different counterparties and historical periods. Review the original sources before drawing conclusions.

For a company-specific verification question, select Financial Research explicitly if the automatic route chooses single-stock analysis.

- `research_disclosure` looks up CNINFO by security, disclosure date and keyword, checks the issuer on page one and links to source pages. It reads up to two PDFs, 12 MiB and 100 pages each, returning up to three passages per file. Negation flags trigger review. Failed review with a flagged passage suppresses the draft. Scanned pages have no OCR fallback. The Docker runtime installs `poppler-utils`. Local runs require `pdftotext` on PATH for PDF text, while metadata remains available without it.
- `research_company_reply` checks up to two dated company replies from the first page of Shenzhen investor Q&A. Investor identities and questions are excluded. A search match may originate in a question alone.
- `research_segments` uses [Tushare segment revenue](https://tushare.pro/document/2?doc_id=81) with an Eastmoney fallback for one period and dimension on Shanghai and Shenzhen A shares. Up to 30 items are returned. Sources and dimensions remain separate. Segment revenue cannot establish customer-level revenue.

For mainland Chinese themes, `research_theme_members` resolves an exact name. A specified trading date uses only Eastmoney membership for that day. Otherwise it combines Eastmoney for the current Beijing date with the latest Tonghuashun snapshot. Shared codes appear first, then codes sort lexically. Use `next_offset` for pages of up to 50 rows. A run reuses its snapshots and failures. A missing source, inconsistent counts or the Eastmoney row cap indicates partial coverage. Membership alone cannot establish ownership, contracts or benefits.

For today's industry rankings, Financial Research checks dates in China Standard Time and sorts by percentage change within a single provider's returned sample. It reports missing data instead of substituting older quotes or popularity rankings. Invalid windows and conflicting closes are rejected. Financial comparisons use common reporting periods where possible. Unverified links are removed and flagged.

Automatic routing can send open questions to Financial Research. Both synchronous and streaming requests accept `report_intent=qa` in the default `planning_execute` mode. Explicit stock selection and single-stock tasks retain their specialist flows. Editing a historical question resets its inferred route unless the user chose a mode manually.

Definitions can be answered directly. Other questions use available market, financial, disclosure and public search tools, with at most one follow-up pass and six model steps within existing limits. Research with portfolio positions disables public search. Research skips trade scoring, entry plans and signal writes.

The answer and research process show available findings and evidence gaps. Inspect `report_quality.status` for `incomplete` even when `success=true`. Retrieved links are references, not validation of every claim. Return statistics cover 1 to 240 consecutive observed closing-price intervals and show actual dates. Multi-year event studies require separate sample and calendar evidence.

History opens with the verdict, score, risk checks and full report. Opening the pipeline or observability tab fetches events, tool details and selection data by the exact run ID. Retry a failed read in place without rerunning the analysis. Session and run endpoints accept `overview=true` for this mode and still return full data by default.

Single-stock responses separate draft quality from rendered review coverage. The additional `report_quality.review_status` field reports `complete`, `partial` or `failed`, with gaps in `review_missing`. Coverage does not certify factual accuracy. Each truncated thesis can be retried once. Scenarios may quote decimals already present in the research but cannot issue trade instructions.

Report completeness and independent review are tracked separately. A truncated opposing response gets one concise retry. If it fails, the judge is skipped and evidence-linked company analysis is marked as unreviewed. Historical reports do not invent missing verdicts or scenarios.

Chinese single-stock reviews can include a company thesis linked to available evidence, a disputed assumption and conditions for reassessment. The reader flags recognizable valuation conflicts, unsupported scores and estimates based on fewer than ten effective observations. This threshold does not establish statistical reliability.

For eligible reports, `GET /api/v1/agent/trace/runs/{run_id}/chart` checks run visibility and loads cached candles through the report date. Mismatched prices fall back to the saved scenario bars when available. The chart shows daily or calendar-week bars, volume and non-invalidated zones. Volume comparisons always refer to the report date.

Chinese entry reports explain timing and invalidation, position reviews address exposure and adjustments, and stock selection compares candidates with a separate appendix. Completed reviews explain the disagreement, rationale and review conditions. Observation ranges never authorize a purchase.

Synchronous responses, completed streams, historical views and new `final.md` files share the reader view. When formatting changes the report, `report_source.md` preserves the original for review and reconstruction. Reading history leaves archived files untouched. Trading permissions, scores and signals continue to use the underlying data.

- The Web sidebar "Trace" page is intended for developers who need to inspect Agent execution. It runs an isolated debug request through `POST /api/v1/agent/trace/run`.
- The Run button uses the `POST /api/v1/agent/trace/stream` SSE endpoint by default. Context, Planner, thinking updates, tool start, tool completion, and final done/error events are appended live so long-running traces are no longer a black-box wait.
- It supports selecting a portfolio account, report intent, risk preference, trading horizon, single-position limit, total equity exposure limit, maximum drawdown, default stop loss, and investor notes. The top `Context In Use` block shows the injected account, target position, cost, weight, unrealized PnL, and profile summary so developers can confirm whether the real portfolio context was used without digging through raw JSON.
- When an edited question contains one explicit security different from the saved stock field, the page omits that stale field and uses the question's target. Direct requests that still contain conflicting symbols return `422 / trace_target_conflict` before fetching data on both normal and streaming endpoints. Aliases are normalized; multiple-security comparisons are not treated as single-stock conflicts.
- Historical traces whose question conflicts with the stored stock or context are marked `target_mismatch` at read time. Their report, prices, scores, risk decision, and debate are quarantined without rewriting artifacts. Resuming these traces is rejected with `409 / resume_trace_target_conflict` to prevent evidence reuse. Start a fresh analysis for the intended security.
- Lightweight summaries of the latest 10 traces are saved in the current browser's localStorage. Full records are loaded from the backend by session and can be reopened from `Trace History`; the backend still deletes temporary `trace-*` sessions so normal conversation history stays clean.
- Each trace also writes local backend artifacts under `data/agent_traces/<timestamp>-<session_id>/`, including `request.json`, `context.json`, `planner.json`, `events.ndjson`, `tool_calls.json`, `evidence_ledger.json`, `report_quality.json`, `debate.json`, `composite_verdict.json`, `risk_gate.json`, `final.md`, `todo.md`, and `summary.json`. When `watchlist_scan` uses the staged stock-selection pipeline, the trace also writes `stock_selection.json`, `selection_context.json`, `final_report.json`, and per-stage JSON artifacts for candidate discovery, screening, deep dives, allocation, adversarial review, and Judge decisions. Stock selection also writes `candidate_evidence.json` and `candidate_evidence.md`, a balanced evidence packet with up to 2 strategy, 2 news, 2 capital, and 2 fundamental candidates for downstream planning and troubleshooting reuse. Candidate-level evidence collection runs in parallel; duplicate stocks across dimensions keep the earlier bucket assignment, skip the duplicate, and continue filling from later candidates. The page status bar shows the current `Artifact` path. The directory lives under `/data/` and is ignored by Git by default.
- The planning prompt includes a dedicated `Execute Protocol`: the executor must turn tool results into an Evidence Ledger, record failure downgrade paths, stop conditions, and final-output audit gates. `planner.json` and `todo.md` now record main/supporting dimensions, initial hypotheses, expected tool results, downstream use, failure fallbacks, stop conditions, and the replan policy. `todo.md` is written with the initial plan and rewritten at the end with tool success/failure status, arguments, result previews, and execute-review state.
- After planning_execute evidence is available, the runtime enters an adversarial Debate stage: the Primary Thesis Agent, forced-opposition Agent, and Judge Agent share the same Evidence Bundle. The Judge uses a compact structured protocol with thinking disabled and receives only four-dimensional evidence summaries, verified tool references, and mathematical scenarios. It must emit absolute technical, capital-flow, fundamental, and news/event verdicts against the deterministic price plan. These verdicts may preserve or reduce execution authority but never alter mathematical prices. Trace diagnostics record finish reason, visible content size, reasoning size, and completion tokens so reasoning-only exhaustion cannot be mislabeled as a generic JSON parse failure.
- Before Debate, single-stock reports pass a completeness gate covering minimum information, Markdown structure, the trade plan, Strategy 4/Chan scoring, and risk or missing evidence. An incomplete first answer receives one repair attempt. If it still fails, the runtime emits an explicitly labeled deterministic fallback and writes `report_quality.json`, while deterministic price-plan generation and Debate continue so a presentation failure cannot cut off the decision layer. When mathematical scenarios exist, the Judge must return structured `plan_verdict` values for technical, capital-flow, fundamental, and news/event evidence. Empty, truncated, or invalid Primary/Opposing/Judge JSON marks Debate as failed and prevents its fallback verdict from being appended to the final report; the Trace page surfaces the failure reason directly.
- For legacy traces that persisted a complete scoring snapshot but lack provisional fields or deterministic formalization reasons, the API derives `provisional_score`, its provisional breakdown, `formalization_reason_codes`, and non-blocking `quality_warning_codes` at read time and marks `read_time_enrichment.persisted = false`. It does not rewrite the artifact or change the official score, signal level, or Risk Gate. If an old `debate.json` contains both a parse error and `success=true`, the read path quarantines that Debate as failed, restores the raw primary report, and labels the historical report for rerun instead of presenting a conservative fallback as a valid Judge verdict.
- Traces with a successfully persisted structured Judge decision re-render the Debate appendix with the current user-facing template at read time, exposing absolute plan verdicts such as support, mixed, opposing, and hard veto. This presentation refresh does not call the model again or alter the stored decision or artifact.
- The Trace "Deterministic Score" panel shows each Strategy4 threshold, current value, and pass, fail, or missing-data reason. For every triggered Chan signal, it also states whether the signal contributes to the entry score, remains provisional because the weekly bar is open, or serves only as an exit-risk warning.
- Single-stock Trace also shows evidence coverage for technicals, capital flow, news, and fundamentals, including the actual tools used, available/partial status, and gaps. The report repairer and Debate consume the same dimension-balanced evidence selection. Legacy reports that call an evidenced dimension "completely missing" are marked inconsistent and recommended for rerun without rewriting the old artifact.
- In developer debug mode, `Debate Judge` also shows the original primary report, raw Primary/Opposing/Judge JSON outputs, and the final merged report within the same session. These are model-visible outputs for debugging, not hidden chain-of-thought.
- The default debug prompt is a realistic user question, such as asking whether a held stock is suitable for long-term holding, instead of an internal trace-oriented prompt.
- The page compresses Planner data into an `Execution Thesis` summary, collapses runtime events into a clickable `Evidence Timeline`, and renders the final answer in a large Markdown report pane for easier reading.
- For safety and explainability boundaries, it displays verifiable plan/execute facts, tool evidence, and output-supporting data, not hidden model chain-of-thought.
- Held-position `position_review` output must include 1-3 month and 6-12 month upside/downside scenarios, reviewable price levels or conditions, layered holding strategy, add/reduce/stop-loss rules, and a review cadence.
- No-position `entry_analysis` output uses a visible Planning -> Execute -> entry-decision format and must include a plan summary, evidence summary, entry-decision table, ideal/secondary entry zones, a no-chase line, initial position size, add conditions, stop loss, targets, reject conditions, and review triggers.

---

For more questions, please [submit an Issue](https://github.com/MengFanjun020906/StockAnalyser/issues)
