# 📖 完整配置与部署指南

本文档包含 StockAnalyser 的完整配置说明，适合需要高级功能或特殊部署方式的用户。

> 💡 快速上手请参考 [README.md](../README.md)，本文档为进阶配置。

## 📁 项目结构

```
StockAnalyser/
├── main.py              # 主程序入口
├── src/                 # 核心业务逻辑
│   ├── analyzer.py      # AI 分析器
│   ├── config.py        # 配置管理
│   ├── notification.py  # 消息推送
│   └── ...
├── data_provider/       # 多数据源适配器
├── bot/                 # 机器人交互模块
├── api/                 # FastAPI 后端服务
├── apps/dsa-web/        # React 前端
├── docker/              # Docker 配置
├── docs/                # 项目文档
└── .github/workflows/   # GitHub Actions
```

## 📑 目录

- [项目结构](#项目结构)
- [GitHub Actions 详细配置](#github-actions-详细配置)
- [环境变量完整列表](#环境变量完整列表)
- [Docker 部署](#docker-部署)
- [本地运行详细配置](#本地运行详细配置)
- [定时任务配置](#定时任务配置)
- [通知渠道详细配置](#通知渠道详细配置)
- [数据源配置](#数据源配置)
- [高级功能](#高级功能)
- [回测功能](#回测功能)
- [本地 WebUI 管理界面](#本地-webui-管理界面)

---

## GitHub Actions 详细配置

### 1. Fork 本仓库

点击右上角 `Fork` 按钮

### 2. 配置 Secrets

进入你 Fork 的仓库 → `Settings` → `Secrets and variables` → `Actions` → `New repository secret`

<div align="center">
  <img src="assets/secret_config.png" alt="GitHub Secrets 配置示意图" width="600">
</div>

#### AI 模型配置（二选一）

| Secret 名称 | 说明 | 必填 |
|------------|------|:----:|
| `GEMINI_API_KEY` | [Google AI Studio](https://aistudio.google.com/) 获取免费 Key | ✅* |
| `OPENAI_API_KEY` | OpenAI 兼容 API Key（支持 DeepSeek、通义千问等） | 可选 |
| `OPENAI_BASE_URL` | OpenAI 兼容 API 地址（如 `https://api.deepseek.com`） | 可选 |
| `OPENAI_MODEL` | 模型名称（如 `gemini-3.1-pro-preview`、`deepseek-v4-flash`、`gpt-5.2`） | 可选 |

> *注：`GEMINI_API_KEY` 和 `OPENAI_API_KEY` 至少配置一个

#### 通知渠道配置（可同时配置多个，全部推送）

| Secret 名称 | 说明 | 必填 |
|------------|------|:----:|
| `WECHAT_WEBHOOK_URL` | 企业微信 Webhook URL | 可选 |
| `FEISHU_WEBHOOK_URL` | 飞书 Webhook URL | 可选 |
| `FEISHU_WEBHOOK_SECRET` | 飞书 Webhook 签名密钥（开启“签名校验”时必填） | 可选 |
| `FEISHU_WEBHOOK_KEYWORD` | 飞书 Webhook 关键词（开启“关键词”时必填） | 可选 |
| `TELEGRAM_BOT_TOKEN` | Telegram Bot Token（@BotFather 获取） | 可选 |
| `TELEGRAM_CHAT_ID` | Telegram Chat ID | 可选 |
| `TELEGRAM_MESSAGE_THREAD_ID` | Telegram Topic ID (用于发送到子话题) | 可选 |
| `DISCORD_WEBHOOK_URL` | Discord Webhook URL（[创建方法](https://support.discord.com/hc/en-us/articles/228383668)） | 可选 |
| `DISCORD_BOT_TOKEN` | Discord Bot Token（与 Webhook 二选一） | 可选 |
| `DISCORD_MAIN_CHANNEL_ID` | Discord Channel ID（使用 Bot 时需要） | 可选 |
| `DISCORD_INTERACTIONS_PUBLIC_KEY` | Discord Public Key（仅入站 Interaction/Webhook 回调验签时需要） | 可选 |
| `SLACK_BOT_TOKEN` | Slack Bot Token（推荐，支持图片上传；同时配置时优先于 Webhook） | 可选 |
| `SLACK_CHANNEL_ID` | Slack Channel ID（使用 Bot 时需要） | 可选 |
| `SLACK_WEBHOOK_URL` | Slack Incoming Webhook URL（仅文本，不支持图片） | 可选 |
| `EMAIL_SENDER` | 发件人邮箱（如 `xxx@qq.com`） | 可选 |
| `EMAIL_PASSWORD` | 邮箱授权码（非登录密码） | 可选 |
| `EMAIL_RECEIVERS` | 收件人邮箱（多个用逗号分隔，留空则发给自己） | 可选 |
| `EMAIL_SENDER_NAME` | 发件人显示名称（默认：StockAnalyser股票分析助手） | 可选 |
| `PUSHPLUS_TOKEN` | PushPlus Token（[获取地址](https://www.pushplus.plus)，国内推送服务） | 可选 |
| `SERVERCHAN3_SENDKEY` | Server酱³ Sendkey（[获取地址](https://sc3.ft07.com/)，手机APP推送服务） | 可选 |
| `CUSTOM_WEBHOOK_URLS` | 自定义 Webhook（支持钉钉等，多个用逗号分隔） | 可选 |
| `CUSTOM_WEBHOOK_BEARER_TOKEN` | 自定义 Webhook 的 Bearer Token（用于需要认证的 Webhook） | 可选 |
| `CUSTOM_WEBHOOK_BODY_TEMPLATE` | 自定义 Webhook JSON body 模板，适配 AstrBot、NapCat、自建服务等特殊 payload | 可选 |
| `WEBHOOK_VERIFY_SSL` | Webhook HTTPS 证书校验（默认 true）。设为 false 可支持自签名证书。警告：关闭有严重安全风险（MITM），仅限可信内网 | 可选 |

> *注：至少配置一个渠道，配置多个则同时推送
>
> 当前默认 `daily_analysis.yml` 只显式映射固定 Secret / Variable 名称，不会自动把 `STOCK_GROUP_1`、`EMAIL_GROUP_1` 这类任意编号变量导入运行环境。所以分组邮箱功能目前不适用于仓库自带默认 GitHub Actions workflow；它适用于本地 `.env`、Docker，或你自行显式扩展过 `env:` 映射的运行环境。

#### 推送行为配置

| Secret 名称 | 说明 | 必填 |
|------------|------|:----:|
| `SINGLE_STOCK_NOTIFY` | 单股推送模式：设为 `true` 则每分析完一只股票立即推送 | 可选 |
| `REPORT_TYPE` | 报告类型：`simple`(精简)、`full`(完整)、`brief`(3-5句概括)，Docker环境推荐设为 `full` | 可选 |
| `REPORT_LANGUAGE` | 报告输出语言：`zh`(默认中文) / `en`(英文)；会同步影响 Prompt、模板、通知 fallback 与 Web 报告页固定文案。仓库自带 `daily_analysis.yml` 已显式映射该变量，直接在 Actions Secrets/Variables 中配置即可生效 | 可选 |
| `REPORT_SUMMARY_ONLY` | 仅分析结果摘要：设为 `true` 时只推送汇总，不含个股详情；多股时适合快速浏览（默认 false，Issue #262） | 可选 |
| `REPORT_TEMPLATES_DIR` | Jinja2 模板目录（相对项目根，默认 `templates`） | 可选 |
| `REPORT_RENDERER_ENABLED` | 启用 Jinja2 模板渲染（默认 `false`，保证零回归） | 可选 |
| `REPORT_INTEGRITY_ENABLED` | 启用报告完整性校验，缺失必填字段时重试或占位补全（默认 `true`） | 可选 |
| `REPORT_INTEGRITY_RETRY` | 完整性校验重试次数（默认 `1`，`0` 表示仅占位不重试） | 可选 |
| `REPORT_HISTORY_COMPARE_N` | 历史信号对比条数，`0` 关闭（默认），`>0` 启用 | 可选 |
| `ANALYSIS_DELAY` | 个股分析和大盘分析之间的延迟（秒），避免API限流，如 `10` | 可选 |
| `MERGE_EMAIL_NOTIFICATION` | 个股与大盘复盘合并推送（默认 false），减少邮件数量、降低垃圾邮件风险；与 `SINGLE_STOCK_NOTIFY` 互斥（单股模式下合并不生效） | 可选 |
| `MARKDOWN_TO_IMAGE_CHANNELS` | 将 Markdown 转为图片发送的渠道（用逗号分隔）：telegram,wechat,custom,email,slack；单股推送需同时配置且安装转图工具 | 可选 |
| `MARKDOWN_TO_IMAGE_MAX_CHARS` | 超过此长度不转图片，避免超大图片（默认 15000） | 可选 |
| `MD2IMG_ENGINE` | 转图引擎：`wkhtmltoimage`（默认，需 wkhtmltopdf）或 `markdown-to-file`（emoji 更好，需 `npm i -g markdown-to-file`） | 可选 |
| `PREFETCH_REALTIME_QUOTES` | 设为 `false` 可禁用实时行情预取，避免 efinance/akshare_em 全市场拉取（默认 true） | 可选 |

#### 其他配置

| Secret 名称 | 说明 | 必填 |
|------------|------|:----:|
| `STOCK_LIST` | 自选股代码，如 `600519,300750,002594` | ✅ |
| `ANYSEARCH_API_KEY` | [AnySearch](https://api.anysearch.com/v1/search) 统一搜索 API，用于股票新闻、市场复盘、Agent 和通用网页搜索 | 推荐 |
| `TUSHARE_TOKEN` | [Tushare Pro](https://tushare.pro/weborder/#/login?reg=834638 ) Token | 可选 |
| `LONGBRIDGE_APP_KEY` | [Longbridge OpenAPI](https://open.longbridge.com/) App Key（美股/港股量比、换手率、PE 兜底） | 可选 |
| `LONGBRIDGE_APP_SECRET` | Longbridge App Secret | 可选 |
| `LONGBRIDGE_ACCESS_TOKEN` | Longbridge Access Token | 可选 |
| `LONGBRIDGE_STATIC_INFO_TTL_SECONDS` | 长桥 `static_info` 进程内缓存秒数（默认 86400，0=不缓存） | 可选 |
| `LONGBRIDGE_HTTP_URL` | HTTP 接口地址（默认 `https://openapi.longbridge.com`） | 可选 |
| `LONGBRIDGE_QUOTE_WS_URL` | 行情 WebSocket 地址（默认 `wss://openapi-quote.longbridge.com/v2`） | 可选 |
| `LONGBRIDGE_TRADE_WS_URL` | 交易 WebSocket 地址（默认 `wss://openapi-trade.longbridge.com/v2`） | 可选 |
| `LONGBRIDGE_REGION` | 覆盖接入点；SDK 会按网络自动选择，默认 `hk`，若判断不正确可设置（如 `cn`、`hk`） | 可选 |
| `LONGBRIDGE_ENABLE_OVERNIGHT` | 是否开启夜盘行情 `true` / `false`，默认 `false` | 可选 |
| `LONGBRIDGE_PUSH_CANDLESTICK_MODE` | K 线推送模式：`realtime` 或 `confirmed`（默认 `realtime`） | 可选 |
| `LONGBRIDGE_PRINT_QUOTE_PACKAGES` | 连接时是否打印行情包（未设置时默认 `false`；设为 `1`/`true`/`yes` 开启） | 可选 |
| `ENABLE_CHIP_DISTRIBUTION` | 启用筹码分布（Actions 默认 false；需筹码数据时在 Variables 中设为 true，接口可能不稳定） | 可选 |

> **GitHub Actions：** 仓库自带 `daily_analysis.yml` 已把上表中的 `LONGBRIDGE_*` 映射到任务环境。若未在 **Settings → Secrets and variables → Actions** 中配置 `LONGBRIDGE_APP_KEY`、`LONGBRIDGE_APP_SECRET`、`LONGBRIDGE_ACCESS_TOKEN`，CI 内不会调用长桥（日志中一般看不到 `[Longbridge]` 相关行情行）。可选接入点变量（如 `LONGBRIDGE_REGION`）可放在 **Variables** 或 **Secrets**。

> 补充说明
- TUSHARE_TOKEN，当此参数配置后，但不具备港股日线接口权限时，也会出现港股数据查询不出来或者错误的情况，和老版本提示不支持港股效果相同

#### ✅ 最小配置示例

如果你想快速开始，最少需要配置以下项：

1. **AI 模型**：`AIHUBMIX_KEY`（[AIHubmix](https://aihubmix.com/?aff=CfMq)，一 Key 多模型）、`GEMINI_API_KEY` 或 `OPENAI_API_KEY`
2. **通知渠道**：至少配置一个，如 `WECHAT_WEBHOOK_URL` 或 `EMAIL_SENDER` + `EMAIL_PASSWORD`
3. **股票列表**：`STOCK_LIST`（必填）
4. **搜索 API**：`ANYSEARCH_API_KEY`（推荐，用于新闻与网页搜索）

> 💡 配置完以上 4 项即可开始使用！

### 3. 启用 Actions

1. 进入你 Fork 的仓库
2. 点击顶部的 `Actions` 标签
3. 如果看到提示，点击 `I understand my workflows, go ahead and enable them`

### 4. 手动测试

1. 进入 `Actions` 标签
2. 左侧选择 `每日股票分析` workflow
3. 点击右侧的 `Run workflow` 按钮
4. 选择运行模式
5. 点击绿色的 `Run workflow` 确认

### 5. 完成！

默认每个工作日 **18:00（北京时间）** 自动执行。

---

## 环境变量完整列表

### AI 模型配置

> 完整说明见 [LLM 配置指南](LLM_CONFIG_GUIDE.md)（三层配置、渠道模式、Vision、Agent、排错）。

| 变量名 | 说明 | 默认值 | 必填 |
|--------|------|--------|:----:|
| `LITELLM_MODEL` | 主模型，格式 `provider/model`（如 `gemini/gemini-2.5-flash`），推荐优先使用 | - | 否 |
| `AGENT_LITELLM_MODEL` | Agent 主模型（可选）；留空继承主模型，无 provider 前缀按 `openai/<model>` 解析 | - | 否 |
| `AGENT_ANALYSIS_MODE` | Agent 分析模式：`normal` 保持现有 ReAct 链路；`planning_execute` 启用账户感知 Planner prompt，并在可用时注入 `AgentUserContext` | `normal` | 否 |
| `AGENT_ORCHESTRATION_MODE` | `watchlist_scan` 内部编排模式：`legacy` 保持现有阶段化选股；`expert_graph` 额外把多专家共享状态和专家意见写入 Trace | `legacy` | 否 |
| `LITELLM_FALLBACK_MODELS` | 备选模型，逗号分隔 | - | 否 |
| `LLM_CHANNELS` | 渠道名称列表（逗号分隔），配合 `LLM_{NAME}_*` 使用，详见 [LLM 配置指南](LLM_CONFIG_GUIDE.md) | - | 否 |
| `LITELLM_CONFIG` | 高级模型路由 YAML 配置文件路径（高级） | - | 否 |
| `AIHUBMIX_KEY` | [AIHubmix](https://aihubmix.com/?aff=CfMq) API Key，一 Key 切换使用全系模型，无需额外配置 Base URL | - | 可选 |
| `GEMINI_API_KEY` | Google Gemini API Key | - | 可选 |
| `GEMINI_MODEL` | 主模型名称（legacy，`LITELLM_MODEL` 优先） | `gemini-3-flash-preview` | 否 |
| `GEMINI_MODEL_FALLBACK` | 备选模型（legacy） | `gemini-2.5-flash` | 否 |
| `OPENAI_API_KEY` | OpenAI 兼容 API Key | - | 可选 |
| `OPENAI_BASE_URL` | OpenAI 兼容 API 地址 | - | 可选 |
| `OLLAMA_API_BASE` | Ollama 本地服务地址（如 `http://localhost:11434`），详见 [LLM 配置指南](LLM_CONFIG_GUIDE.md) | - | 可选 |
| `OPENAI_MODEL` | OpenAI 模型名称（legacy，AIHubmix 用户可填如 `gemini-3.1-pro-preview`、`gpt-5.2`） | `gpt-5.2` | 可选 |
| `ANTHROPIC_API_KEY` | Anthropic Claude API Key | - | 可选 |
| `ANTHROPIC_MODEL` | Claude 模型名称 | `claude-3-5-sonnet-20241022` | 可选 |
| `ANTHROPIC_TEMPERATURE` | Claude 温度参数（0.0-1.0） | `0.7` | 可选 |
| `ANTHROPIC_MAX_TOKENS` | Claude 响应最大 token 数 | `8192` | 可选 |

> *注：`AIHUBMIX_KEY`、`GEMINI_API_KEY`、`ANTHROPIC_API_KEY`、`OPENAI_API_KEY` 或 `OLLAMA_API_BASE` 至少配置一个。`AIHUBMIX_KEY` 无需配置 `OPENAI_BASE_URL`，系统自动适配。

### 通知渠道配置

| 变量名 | 说明 | 必填 |
|--------|------|:----:|
| `WECHAT_WEBHOOK_URL` | 企业微信机器人 Webhook URL | 可选 |
| `FEISHU_WEBHOOK_URL` | 飞书机器人 Webhook URL | 可选 |
| `FEISHU_WEBHOOK_SECRET` | 飞书机器人签名密钥（仅在机器人安全设置启用“签名校验”时填写） | 可选 |
| `FEISHU_WEBHOOK_KEYWORD` | 飞书机器人关键词（仅在机器人安全设置启用“关键词”时填写） | 可选 |
| `TELEGRAM_BOT_TOKEN` | Telegram Bot Token | 可选 |
| `TELEGRAM_CHAT_ID` | Telegram Chat ID | 可选 |
| `TELEGRAM_MESSAGE_THREAD_ID` | Telegram Topic ID | 可选 |
| `DISCORD_WEBHOOK_URL` | Discord Webhook URL | 可选 |
| `DISCORD_BOT_TOKEN` | Discord Bot Token（与 Webhook 二选一） | 可选 |
| `DISCORD_MAIN_CHANNEL_ID` | Discord Channel ID（使用 Bot 时需要） | 可选 |
| `DISCORD_INTERACTIONS_PUBLIC_KEY` | Discord Public Key（仅入站 Interaction/Webhook 回调验签时需要） | 可选 |
| `DISCORD_MAX_WORDS` | Discord 最大字数限制（默认 免费服务器限制2000） | 可选 |
| `SLACK_BOT_TOKEN` | Slack Bot Token（推荐，支持图片上传；同时配置时优先于 Webhook） | 可选 |
| `SLACK_CHANNEL_ID` | Slack Channel ID（使用 Bot 时需要） | 可选 |
| `SLACK_WEBHOOK_URL` | Slack Incoming Webhook URL（仅文本，不支持图片） | 可选 |
| `EMAIL_SENDER` | 发件人邮箱 | 可选 |
| `EMAIL_PASSWORD` | 邮箱授权码（非登录密码） | 可选 |
| `EMAIL_RECEIVERS` | 收件人邮箱（逗号分隔，留空发给自己） | 可选 |
| `EMAIL_SENDER_NAME` | 发件人显示名称 | 可选 |
| `STOCK_GROUP_N` / `EMAIL_GROUP_N` | 邮件分组路由（Issue #268）：`STOCK_GROUP_N` 应为 `STOCK_LIST` 子集，仅影响邮件收件人，不改变分析范围或其他通知渠道 | 可选 |
| `CUSTOM_WEBHOOK_URLS` | 自定义 Webhook（逗号分隔） | 可选 |
| `CUSTOM_WEBHOOK_BEARER_TOKEN` | 自定义 Webhook Bearer Token | 可选 |
| `WEBHOOK_VERIFY_SSL` | Webhook HTTPS 证书校验（默认 true）。设为 false 可支持自签名。警告：关闭有严重安全风险 | 可选 |
| `PUSHOVER_USER_KEY` | Pushover 用户 Key | 可选 |
| `PUSHOVER_API_TOKEN` | Pushover API Token | 可选 |
| `PUSHPLUS_TOKEN` | PushPlus Token（国内推送服务） | 可选 |
| `SERVERCHAN3_SENDKEY` | Server酱³ Sendkey | 可选 |

> 说明：默认 `daily_analysis` GitHub Actions workflow 只映射固定变量名，不会自动导入任意编号的 `STOCK_GROUP_N` / `EMAIL_GROUP_N`。因此分组邮箱目前仅在本地 `.env`、Docker 或其他已显式注入这些环境变量的运行环境中生效；若你要在自己的 GitHub Actions 中使用，需在 workflow 的 job `env:` 中逐组显式映射。

#### 飞书云文档配置（可选，解决消息截断问题）

| 变量名 | 说明 | 必填 |
|--------|------|:----:|
| `FEISHU_APP_ID` | 飞书应用 ID | 可选 |
| `FEISHU_APP_SECRET` | 飞书应用 Secret | 可选 |
| `FEISHU_FOLDER_TOKEN` | 飞书云盘文件夹 Token | 可选 |

> 飞书云文档配置步骤：
> 1. 在 [飞书开发者后台](https://open.feishu.cn/app) 创建应用
> 2. 配置 GitHub Secrets
> 3. 创建群组并添加应用机器人
> 4. 在云盘文件夹中添加群组为协作者（可管理权限）
>
> 说明：`FEISHU_APP_ID` / `FEISHU_APP_SECRET` 用于飞书应用、云文档或 Stream Bot 模式，不会直接启用群 Webhook 推送。只想收通知时，请优先配置 `FEISHU_WEBHOOK_URL`。

### 搜索服务配置

| 变量名 | 说明 | 必填 |
|--------|------|:----:|
| `ANYSEARCH_API_KEY` | AnySearch 统一搜索 API Key，覆盖股票新闻、市场复盘、Agent 搜索和通用网页搜索 | 推荐 |
| `SOCIAL_SENTIMENT_API_KEY` | Stock Sentiment API Key（Reddit / X / Polymarket，可选） | 可选 |
| `SOCIAL_SENTIMENT_API_URL` | Stock Sentiment API 地址（默认 `https://api.adanos.org`） | 可选 |
| `NEWS_STRATEGY_PROFILE` | 通用新闻与市场情报窗口档位；单股 `search_stock_news` 固定使用 7→14→30 天自适应窗口 | 默认 `short` |
| `NEWS_MAX_AGE_DAYS` | 通用新闻最大时效；不缩短单股 7→14→30 天自适应窗口 | 默认 `3` |
| `BIAS_THRESHOLD` | 乖离率阈值（%），超过提示不追高；强势趋势股自动放宽到 1.5 倍 | 默认 `5.0` |

> 行为说明：搜索服务与社交舆情服务为可选增强链路。任一服务初始化失败时，系统会记录 warning 并降级为跳过该服务，仅影响对应环节，不会阻塞技术面主链路和主任务流。

### 数据源配置

| 变量名 | 说明 | 默认值 | 必填 |
|--------|------|--------|:----:|
| `TUSHARE_TOKEN` | Tushare Pro Token | - | 可选 |
| `TUSHARE_HTTP_URL` | Tushare 兼容 HTTP 入口；默认使用项目私有网关，可按部署环境覆盖 | `http://118.89.66.41:8010/` | 可选 |
| `TICKFLOW_API_KEY` | TickFlow API Key；配置后 A 股大盘复盘指数优先尝试 TickFlow，若套餐支持标的池查询则市场统计也会优先尝试 TickFlow | - | 可选 |
| `LONGBRIDGE_APP_KEY` | [Longbridge OpenAPI](https://open.longbridge.com/) App Key；配置后美股/港股的量比、换手率、PE 等 YFinance 缺失字段会自动从长桥补充 | - | 可选 |
| `LONGBRIDGE_APP_SECRET` | Longbridge App Secret | - | 可选 |
| `LONGBRIDGE_ACCESS_TOKEN` | Longbridge Access Token | - | 可选 |
| `LONGBRIDGE_*`（可选） | 见官方 [环境变量](https://open.longbridge.com/zh-CN/docs/getting-started#环境变量)；另有 `LONGBRIDGE_STATIC_INFO_TTL_SECONDS` | - | 可选 |
| `ENABLE_REALTIME_QUOTE` | 启用实时行情（关闭后使用历史收盘价分析） | `true` | 可选 |
| `ENABLE_REALTIME_TECHNICAL_INDICATORS` | 盘中实时技术面：启用时用实时价计算 MA5/MA10/MA20 与多头排列（Issue #234）；关闭则用昨日收盘 | `true` | 可选 |
| `AGENT_TUSHARE_TOOL_TIMEOUT_SECONDS` | Agent 层单次 Tushare 工具请求超时；基础数据、筹码、两融、资金流和板块排行快路径共用 | `20.0` | 可选 |
| `get_tushare_today_news` | Agent 工具：调用 Tushare `news` 获取当日新闻快讯，时间窗口固定为今天 `00:00:00` 到当前时刻；支持 `sina`、`wallstreetcn`、`10jqka`、`eastmoney`、`yuncaijing`、`fenghuang`、`jinrongjie`、`cls`、`yicai` 来源；需 Tushare 单独开通 news 权限 | - | 工具 |
| `get_cls_telegraph_news` | Agent 工具：优先通过 `https://www.cls.cn/v1/roll/get_roll_list` 签名接口获取财联社电报，`orz dailynews platform=cls` 仅作兜底；返回标题、内容、发布时间、等级、关联题材/股票和 `source_chain` | - | 工具 |
| `get_xueqiu_hot_news` | Agent 工具：通过 `https://orz.ai/api/v1/dailynews/?platform=xueqiu` 获取雪球热榜，用于观察市场讨论热度、热门主题扩散和情绪确认 | - | 工具 |
| `AGENT_REGIME_COMPONENT_TIMEOUT_SECONDS` | `detect_market_regime` 单个组件预算；影响指数历史、指数概览、北向、两融、市场资金等市场环境辅助输入 | `25.0` | 可选 |
| `AGENT_SECTOR_RANKINGS_TIMEOUT_SECONDS` | 板块排行数据源探测预算；按 Tushare THS、Eastmoney、StockAPI 顺序降级，`detect_market_regime` 会用它补充板块环境与市场宽度上下文 | `10.0` | 可选 |
| `AGENT_SEED_FACT_MAX_WORKERS` | 三席位选股前 `SeedFactPacket` 取数层的 `(seed,tool)` 并发 worker 上限 | `12` | 可选 |
| `AGENT_SEED_FACT_TOOL_TIMEOUT_SECONDS` | `SeedFactPacket` 单个工具调用预算；失败会写入 trace，不会伪造成成功 facts | `30.0` | 可选 |
| `AGENT_SEED_FACT_TOOLS` | 三席位共享的预取工具列表，逗号分隔；默认覆盖趋势、结构、均线、量能、资金与轻量业务归属 | `analyze_price_structure,analyze_trend,calculate_ma,get_volume_analysis,get_capital_flow,get_stock_business_context` | 可选 |
| `ENABLE_CHIP_DISTRIBUTION` | 启用筹码分布分析。`get_chip_distribution` 默认优先使用 Tushare `cyq_chips`，失败时保留结构化诊断并回退 manager 数据源链路；筹码探测使用独立 timeout worker 池，不与基本面调用争用；GitHub Actions 用户需在 Repository Variables 中设置 `ENABLE_CHIP_DISTRIBUTION=true` 方可启用；workflow 默认关闭。 | `true` | 可选 |
| `AGENT_CHIP_DISTRIBUTION_TIMEOUT_SECONDS` | Agent 显式调用 `get_chip_distribution` 的预算（秒）；当前默认按私有 Tushare `cyq_chips` 最近交易日窗口预留更长预算 | `12.0` | 可选 |
| `ENABLE_EASTMONEY_PATCH` | 东财接口补丁：东财接口频繁失败（如 RemoteDisconnected、连接被关闭）时建议设为 `true`，注入 NID 令牌与随机 User-Agent 以降低被限流概率 | `false` | 可选 |
| `REALTIME_SOURCE_PRIORITY` | 实时行情数据源优先级（逗号分隔），如 `tencent,akshare_sina,efinance,akshare_em` | 见 .env.example | 可选 |
| `SEQUOIA_CANDIDATE_DB_PATH` | Sequoia 风格量化候选池 SQLite 路径；`watchlist_scan` 候选发现会读取 `stock_daily(symbol,date,open,high,low,close,volume,turnover)` 并运行形态策略；Agent 历史 K 线工具在主库缺日线时也会读取该本地表 | `vendor/Sequoia-X/data/sequoia_v2.db` | 可选 |
| `ALPHASIFT_STRATEGY_DIR` | AlphaSift YAML 候选策略目录；`discover_watchlist_candidates` 的 `auto` 模式会优先读取启用的 YAML 策略做 L1 硬筛和因子召回 | `vendor/alphasift/alphasift/strategies` | 可选 |
| `ALPHASIFT_CANDIDATE_DB_PATH` | AlphaSift 候选池 SQLite 路径；未配置时复用 `SEQUOIA_CANDIDATE_DB_PATH`，表结构同 `stock_daily(symbol,date,open,high,low,close,volume,turnover)` | `SEQUOIA_CANDIDATE_DB_PATH` | 可选 |
| `ENABLE_FUNDAMENTAL_PIPELINE` | 基本面聚合总开关；关闭时仅返回 `not_supported` 块，不改变原分析链路 | `true` | 可选 |
| `FUNDAMENTAL_STAGE_TIMEOUT_SECONDS` | 基本面阶段总时延预算（秒） | `8.0` | 可选 |
| `FUNDAMENTAL_FETCH_TIMEOUT_SECONDS` | 单能力源调用超时（秒） | `3.0` | 可选 |
| `AGENT_CAPITAL_FLOW_TIMEOUT_SECONDS` | Agent 显式调用 `get_capital_flow` 的资金流预算（秒）；Agent 路径会在该预算内并发探测 Tushare `moneyflow_dc`、`moneyflow_ths`、legacy `moneyflow`，按优先级选择首个可用个股资金流，全部失败时回退 StockAPI `codeFlow`；未选中的 Tushare 来源会后台 best-effort 审计，不占用主返回路径 | `30.0` | 可选 |
| `get_board_capital_flow` | Agent 工具：合成 Tushare `moneyflow_ind_dc`、`moneyflow_ind_ths`、`moneyflow_cnt_ths` 的行业/概念/地域板块资金流，统一输出 CNY，并保留 `flow_sources/source_definitions` 防止 DC/THS 口径混读 | - | 工具 |
| `get_tushare_stk_factor` | Agent 工具：Tushare 股票技术因子（`stk_factor`），输出 MACD、KDJ、RSI、BOLL、CCI 等基于前复权价格计算的技术指标；已纳入 planning 技术分析能力和结构反转、动量、质量修复、主题催化席工具 YAML | - | 工具 |
| `get_tushare_moneyflow_ind_ths` | Agent 工具：同花顺行业资金流向（`moneyflow_ind_ths`），支持 `trade_date` 或 `start_date/end_date`，将原始亿元字段转换为 CNY；已纳入主题催化席和动量席工具 YAML | - | 工具 |
| `get_tushare_moneyflow_mkt_dc` | Agent 工具：东方财富大盘资金流向（`moneyflow_mkt_dc`），支持 `trade_date` 或 `start_date/end_date`，输出上证/深证涨跌和全市场主力/超大单/大单资金；已纳入结构反转、动量、主题催化席工具 YAML | - | 工具 |
| `STOCKAPI_TOKEN` | StockAPI 历史资金流 Token；`get_capital_flow` 在 Tushare `moneyflow` 不可用时回退调用 `stockapi.com.cn/v1/base/codeFlow`，不配置时使用免费额度（只能查滞后历史窗口且每日请求次数很少） | - | 可选 |
| `STOCKAPI_URL` | StockAPI 历史资金流 `codeFlow` 接口地址；默认使用官方 `https://www.stockapi.com.cn/v1/base/codeFlow`，可在私有代理或测试环境覆盖 | 官方 codeFlow URL | 可选 |
| `AGENT_TOOL_CALL_TIMEOUT_SECONDS` | Agent 单批工具调用超时；慢接口会按工具失败降级，不拖垮整轮 Trace。`discover_watchlist_candidates`、`detect_market_regime`、`get_capital_flow`、`get_chip_distribution`、`get_tushare_financial_indicators`、`get_volume_analysis` 等重工具会有更高的外层等待下限，让工具内部先返回结构化诊断，而不是被 30 秒统一壳超时截断 | `30.0` | 可选 |
| `AGENT_SELECTION_DEEP_DIVE_LIMIT` | `watchlist_scan` 最多对多少只 L1 候选做逐股深度分析；有效范围 1-5，默认深挖 4 只，在覆盖面和整轮耗时之间取平衡，调大可减少“候选观察”但会增加工具调用 | `4` | 可选 |
| `AGENT_CANDIDATE_BLACKLIST_CODES` | L1 候选池硬排除黑名单，逗号分隔；命中后不会进入候选池 | - | 可选 |
| `AGENT_CANDIDATE_MIN_AVG_AMOUNT` | 候选源提供均成交额/成交额字段时的最低流动性阈值；`0` 表示不启用 | `0` | 可选 |
| `AGENT_CANDIDATE_MIN_LISTING_DAYS` | 候选源提供上市天数字段时的最低上市天数；`0` 表示不启用 | `0` | 可选 |
| `AGENT_CANDIDATE_ENFORCE_NAME_CODE_MATCH` | 候选源名称与本地主数据代码名称冲突时排除，避免报告名称/代码错配 | `true` | 可选 |
| `AGENT_CANDIDATE_POOL_DB_PATH` | L1 候选池运行记录 SQLite 路径；为空时复用 `DATABASE_PATH`，供 `/candidate-pool` 页面展示历史批次、来源分布和生命周期 | - | 可选 |
| `AGENT_FUNDAMENTAL_CANDIDATE_DB_PATH` | 基本面候选预计算 SQLite 路径；为空时复用 `DATABASE_PATH`，表由 `scripts/update_fundamental_candidates.py` 创建和刷新 | - | 可选 |
| `FUNDAMENTAL_RETRY_MAX` | 基本面能力重试次数（含首次） | `1` | 可选 |
| `FUNDAMENTAL_CACHE_TTL_SECONDS` | 基本面聚合缓存 TTL（秒），短缓存减轻重复拉取 | `120` | 可选 |
| `FUNDAMENTAL_CACHE_MAX_ENTRIES` | 基本面缓存最大条目数（TTL 内按时间淘汰） | `256` | 可选 |

> 行为说明：
> - Agent 最终报告会执行事实校验门禁：资金流精确值必须来自 `get_capital_flow` 的成功来源链，筹码分布精确值必须来自 `get_chip_distribution`，均线精确值必须来自 `calculate_ma` 或 `analyze_trend`。缺少对应工具证据时，最终 dashboard 会将这些字段替换为 `N/A` 并写入 `data_quality_warnings`。A 股买入股数还会按 100 股整数倍校验，模型输出的零散买入股数会被替换为“按100股整数倍”。
> - `discover_watchlist_candidates` 的 `auto` 模式按 AlphaSift YAML 多因子召回、Sequoia 形态策略、强势板块成分股、固定种子池的顺序补齐候选；AlphaSift 只接入 L1 硬筛/因子层，不在候选发现阶段额外调用 LLM 排名。
> - 四席位候选发现中，`momentum_desk` 的业务语义是“趋势/形态延续席”，优先消费 Sequoia、AlphaSift、涨停池和资金异常召回；`early_turn_desk` 代码名保留，但业务上降级为“结构反转席”，必须同时满足 `range_pct_120` 低位和明确转强证据，低位本身不再天然加分。防守 regime（`risk_off`/`panic`/`trending_down`）会跳过零配额动量席，避免无效席位消耗 LLM 预算。
> - `scripts/daily_run.sh` 的 Sequoia 日线步骤使用 `python scripts/update_sequoia_candidates.py --source tushare --trading-days 260`：按缺失交易日批量拉取 Tushare 全市场 `daily` 与 `adj_factor`，写入 `SEQUOIA_CANDIDATE_DB_PATH` 指向的 SQLite，并维护 `000001.SH` 上证指数和 `000300.SH` 沪深 300。首次从旧 Baostock 库迁移时，脚本按每只股票的重叠交易日计算价格比例并持久化，避免两家后复权基准不同造成价格跳变；只有未过滤的全市场快照成功后才推进完成日期，局部 smoke 或 `--index-only` 不会误标完成。目标日按 A 股交易日历解析（收盘后取当日、盘前/休市取上一交易日）；若 Tushare 尚未发布目标日的 `index_daily`，脚本回退到最新已发布交易日并输出 `[WARN]`，完成标记记录实际写入日，后续续跑继续补齐，不会因此判失败或阻塞财务快照等后续步骤。命令需要有效的 `TUSHARE_TOKEN`；独立调用若不传 `--source` 仍保留 Baostock 兼容默认值。
> - `scripts/daily_run.sh` 在 Sequoia 步骤后执行 Step 1b `python scripts/sync_main_db_daily.py`：按交易日把主库 `data/stock_analysis.db` 最近 30 个交易日的全市场日线缺口补齐（每交易日一次 Tushare `daily`，`INSERT OR IGNORE` 不覆盖已有行，已完整交易日不重拉），并同步 `data/adj_factors.db` 的复权因子。单日失败或上游尚未发布只输出 `[WARN]` 并留待下次运行补齐，不阻断财务快照、新闻信号等后续步骤；写入期间每交易日执行 PASSIVE checkpoint，结束时 TRUNCATE WAL。
> - Seed Pool 质量页按 `seed_date` 只保留最新一个池子；同一天多次生成候选池时，新池会替换旧池，T+1 评估和页面总览只针对最新池。候选池会优先使用 seed 自身的 `freshness`/`as_of`/`trade_date` 归属日期；缺少这些字段时，北京时间 09:00 前生成的候选池归属到前一自然日，例如 6 月 10 日 09:00 前生成的池子计入 6 月 9 日。
> - 历史 Seed Pool 快照可用 `python scripts/backfill_seed_pool_quality_from_traces.py --trace-root data/agent_traces --dry-run` 预览，再去掉 `--dry-run` 回填；到期 T+1 评估可用 `python scripts/evaluate_seed_pool_quality.py --days 30 --limit 500` 手动运行。`scripts/daily_run.sh` 第四步默认 opt-in，设置 `SEED_POOL_QUALITY_DAILY_EVALUATION_ENABLED=true` 后会自动评估，缺行情时保留结构化 skipped 并在下次续跑重试。
> - 每次 `discover_watchlist_candidates` 返回候选池后，会 best-effort 写入 `agent_candidate_pool_runs` 和 `agent_candidate_pool_items`；写入失败不会中断选股链路。前端“候选池”页面读取 `/api/v1/candidate-pool/latest` 和 `/api/v1/candidate-pool/runs/{run_id}` 展示独立候选池视图。
> - Agent 模型上下文使用压缩后的工具事实卡。资金流、筹码分布等容易被误读的高风险指标，会从 `src/agent/metric_semantics.py` 注入短 `field_semantics` 防误读说明；自解释字段不会重复解释，避免浪费上下文预算。
> - Tushare 返回 Token 过期、无效或鉴权失败后，当前进程会短期隔离该凭据，后续工具直接跳过 Tushare 并继续其他来源，避免同一 Trace 重复消耗超时预算。更新有效 `TUSHARE_TOKEN` 并重启进程后恢复探测。
> - `get_capital_flow`、`get_chip_distribution` 会保留最近 5 天内的成功结果，`get_sector_rankings` 保留最近 36 小时成功结果。实时来源失败但有缓存时返回 `status=stale`、`cache_age_seconds` 和 `live_diagnostics`；无缓存时返回 `status=unavailable` 和 `provider_errors`。`unavailable` 只表示工具已完成上游探测，不会被 EvidenceCard 当成可用证据；`stale` 也会触发刷新建议，报告必须保留原数据日期。
> - StockAPI 热门板块接口若配置 Token 返回套餐/接口权限错误，会对该端点自动匿名重试；免费额度耗尽时仍按正常数据源失败降级。所有 StockAPI 异常 URL 在进入日志和 Trace 前会脱敏 `token`/`api_key` 查询参数。
> - 市场状态与前向概率要求足够的指数历史；短缓存不会阻止继续读取 Sequoia 或 Baostock。`000300` 默认可从本地 `000300.SH` 补齐，避免单条缓存产生长期 `insufficient_data`。
> - `get_tushare_stk_factor` 返回的 MACD/KDJ/RSI/BOLL/CCI 基于 Tushare `stk_factor` 的前复权价格计算；该接口的前复权行情是历史当日快照，可能与 `pro_bar` 动态前复权或本地行情重新计算结果不完全一致。报告引用时必须带日期和来源。
> - `get_capital_flow` 会按 Tushare `moneyflow_dc`（东方财富口径）、`moneyflow_ths`（同花顺口径）和 legacy `moneyflow` 顺序获取个股资金流，首个可用来源成功即返回，金额原始单位均为“万元”，工具统一输出为 `CNY`；`selected_flow_source` 标明顶层字段采用哪套来源，`flow_sources` 保留已选成功来源的独立口径。顶层 `main_net_inflow/main_inflow_5d/main_inflow_10d` 始终采用选中来源自己的主力/大单定义，`net_inflow*` 采用选中来源自己的净流入定义，`inflow_5d/inflow_10d` 为主力口径兼容别名。不要把 DC、THS、legacy moneyflow 的数值混成同一统计定义；需要比较时先看 `selected_flow_source`、`main_inflow_definition` 和 `net_inflow_definition`。主返回后会以单线程后台任务 best-effort 审计未选中的 Tushare 来源；若发现最新日期、方向或量级冲突，仅写入 `warnings/source_conflicts/capital_flow_audit`，不会覆盖顶层资金流字段，也不会拖慢主链路。当 Tushare 三套来源都不可用时回退到 StockAPI 历史资金流 `codeFlow`。未配置 `STOCKAPI_TOKEN` 时，fallback 只能按免费额度查询滞后历史窗口，结果以 `latest_date` 标明数据日期。
> - `get_tushare_moneyflow_mkt_dc` 是东财大盘资金流向底层工具，用于判断全市场主力资金水位；这是市场背景，不替代个股 `get_capital_flow` 或板块 `get_board_capital_flow`，也不能和个股/板块资金金额直接相加。
> - `get_board_capital_flow` 是板块资金统一入口，会把东财 `moneyflow_ind_dc`（行业/概念/地域）、同花顺 `moneyflow_ind_ths`（行业）和 `moneyflow_cnt_ths`（概念）放到同一个返回结构。工具只统一单位和字段，不把三套统计方法相加；比较板块资金时必须查看 `selected_flow_source`、`source_definitions` 和 `flow_sources`。需要单独查看 THS 行业口径时，可直接调用 `get_tushare_moneyflow_ind_ths`，它已经进入主题催化席与动量席的 `tools_manifest`。
> - A 股：按 `valuation/growth/earnings/institution/capital_flow/dragon_tiger/boards` 聚合能力返回；
> - ETF：返回可得项，缺失能力标记为 `not_supported`，整体不影响原流程；
> - 美股/港股：返回 `not_supported` 兜底块；
> - 任何异常走 fail-open，仅记录错误，不影响技术面/新闻/筹码主链路。
> - 配置 `TICKFLOW_API_KEY` 后，仅 A 股大盘复盘会额外优先尝试 TickFlow 的主要指数行情；若当前套餐支持标的池查询，市场涨跌统计也会优先尝试 TickFlow。个股链路和实时行情优先级不变。
> - TickFlow 能力按套餐权限分层：有限权限套餐仍可使用主指数查询；支持 `CN_Equity_A` 标的池查询的套餐才会启用 TickFlow 市场统计。
> - 官方 quickstart 已文档化 `quotes.get(universes=["CN_Equity_A"])`，但线上 smoke test 进一步确认：`TICKFLOW_API_KEY` 不等于一定具备该权限，且 `quotes.get(symbols=[...])` 单次存在标的数量限制。
> - TickFlow 实际返回的 `change_pct` / `amplitude` 为比例值；系统已在接入层统一转换为百分比值，确保与现有数据源字段语义一致。
> - A 股大盘复盘报告采用盘后工作台式结构：固定包含盘面温度、指数明细、板块 Top 表、新闻催化、明日交易计划和风险提示；若部分数据源缺失，则保留可用区块并在对应位置降级展示。
> - 字段契约：
>   - `fundamental_context.belong_boards` = 个股关联板块列表（当前仅 A 股写入；无数据时为 `[]`）；
>   - `fundamental_context.boards.data` = `sector_rankings`（板块涨跌榜，结构 `{top, bottom}`）；
>   - `fundamental_context.earnings.data.financial_report` = 财报摘要（报告期、营收、归母净利润、经营现金流、ROE）；
>   - `fundamental_context.earnings.data.dividend` = 分红指标（仅现金分红税前口径，含 `events`、`ttm_cash_dividend_per_share`、`ttm_dividend_yield_pct`）；
>   - `get_stock_business_context` = 当前公司名称、行业、板块和业务摘要入口；
>   - `get_tushare_daily_basic`、`get_tushare_financial_indicators`、`get_tushare_financial_statements`、`get_tushare_forecast` = 当前估值、财务质量、报表和业绩预告入口；
>   - `get_stock_info` 已从 Agent 运行时注册表废弃，仅保留旧实现和历史 Trace 只读兼容。
> - 选股前置 `SeedFactPacket` 默认使用 `get_stock_business_context` 补齐 `industry/boards/business_summary`；深层基本面使用上述 Tushare 工具，结构化证据不足时再调用 `search_stock_fundamentals`。
>   - `AnalysisReport.details.belong_boards` = 结构化报告详情中的关联板块列表；
>   - `AnalysisReport.details.sector_rankings` = 结构化报告详情中的板块涨跌榜（用于前端板块联动展示）。
> - 板块涨跌榜使用数据源顺序：与全局 priority 一致。
> - 超时控制为 `best-effort` 软超时：阶段会按预算快速降级继续执行，但不保证硬中断底层三方调用。
> - `FUNDAMENTAL_STAGE_TIMEOUT_SECONDS=8.0` 表示新增基本面阶段的目标预算，不是严格硬 SLA。
> - 若要硬 SLA，请在后续版本升级为子进程隔离执行并在超时后强制终止。

### 其他配置

| 变量名 | 说明 | 默认值 |
|--------|------|--------|
| `STOCK_LIST` | 自选股代码（逗号分隔） | - |
| `ADMIN_AUTH_ENABLED` | Web 登录：设为 `true` 启用多用户登录；首次访问在网页初始化管理员账号（密码至少 10 位），受邀用户可凭一次性邀请码自助注册；忘记密码执行 `python -m src.auth reset_password` | `false` |
| `APP_SECRET_KEY` | 用户 API Key 的 Fernet 加密密钥；不配置时自动生成 `data/.app_secret_key`（0600）。轮换会导致已保存的用户 Key 无法解密 | - |
| `ALLOW_REGISTRATION` | 是否开放邀请码注册（邀请码仍由管理员签发；用户级 Key 与报告隔离已上线，可按需开启） | `false` |
| `USER_ANALYSIS_CONCURRENCY` | 单个登录用户同时运行的分析任务上限，超限直接返回 429 | `2` |
| `USER_DAILY_ANALYSIS_LIMIT` | 单个登录用户每日分析次数上限，`0` 表示不限制 | `50` |
| `ADMIN_ALLOW_GLOBAL_KEY_FALLBACK` | 管理员未配置自己的模型 Key 时是否回退到服务端全局 Key；设为 `false` 后管理员也必须自助配置 | `true` |
| `TRUST_X_FORWARDED_FOR` | 单层可信反向代理部署时设为 `true`，取 `X-Forwarded-For` 最右值作为真实客户端 IP（用于登录限流等）；直连公网时保持 `false` 防伪造。多级代理/CDN 场景下限流 key 可能退化为边缘代理 IP，需额外评估 | `false` |
| `MAX_WORKERS` | 并发线程数 | `3` |
| `MARKET_REVIEW_ENABLED` | 启用大盘复盘 | `true` |
| `MARKET_REVIEW_REGION` | 大盘复盘市场区域：cn(A股)、hk(港股)、us(美股)、both(三市场)，us 适合仅关注美股的用户 | `cn` |
| `TRADING_DAY_CHECK_ENABLED` | 交易日检查：默认 `true`，非交易日跳过执行；设为 `false` 或使用 `--force-run` 可强制执行（Issue #373） | `true` |
| `SCHEDULE_ENABLED` | 启用定时任务 | `false` |
| `POSITION_WATCH_ENABLED` | 独立定时进程内启用持仓信号监控 | `true` |
| `SCHEDULE_TIME` | 定时执行时间 | `18:00` |
| `LOG_DIR` | 日志目录 | `./logs` |

---

## Docker 部署

Dockerfile 使用多阶段构建，前端会在构建镜像时自动打包并内置到 `static/`。
如需覆盖静态资源，可挂载本地 `static/` 到容器内 `/app/static`。
运行中的 `server` 容器默认直接复用 `/app/static` 里的预构建产物，不要求容器内保留 `apps/dsa-web` 源码目录或运行时安装 `npm`；若 WebUI 无法打开，请优先确认 `/app/static/index.html` 是否存在。

当前官方镜像发布地址：

- GHCR：`ghcr.io/mengfanjun020906/stockanalyser:<tag>`
- Docker Hub：`<DOCKERHUB_USERNAME>/stockanalyser:<tag>`（由发布者的 `DOCKERHUB_USERNAME` secret 决定，官方发布为 `mengfanjun020906/stockanalyser`）

### 快速启动

```bash
# 1. 克隆仓库
git clone https://github.com/MengFanjun020906/StockAnalyser.git
cd StockAnalyser

# 2. 配置环境变量
cp .env.example .env
vim .env  # 填入 API Key 和配置

# 3. 启动容器
docker compose --env-file .env -f ./docker/docker-compose.yml up -d server     # Web 服务模式（推荐，提供 API 与 WebUI）
docker compose --env-file .env -f ./docker/docker-compose.yml up -d analyzer   # 定时任务模式
docker compose --env-file .env -f ./docker/docker-compose.yml up -d            # 同时启动两种模式

# 4. 访问 WebUI
# 默认只绑定 127.0.0.1:8000：本机用 SSH 隧道访问，服务器走 Caddy/Nginx 反代
# ssh -L 8000:127.0.0.1:8000 user@服务器IP

# 5. 查看日志
docker compose --env-file .env -f ./docker/docker-compose.yml logs -f server
```

### 直接拉官方镜像运行

如果你不打算在目标机器上保留源码，可以直接拉取官方镜像：

```bash
# Web/API 模式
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

# 定时任务模式
docker run -d \
  --name stockanalyser-analyzer \
  --env-file .env \
  -v "$(pwd)/data:/app/data" \
  -v "$(pwd)/logs:/app/logs" \
  -v "$(pwd)/reports:/app/reports" \
  -v "$(pwd)/.env:/app/.env" \
  mengfanjun020906/stockanalyser:latest
```

如需固定版本或便于回滚，请将 `latest` 替换为具体版本 tag，例如 `v3.13.0`。

### 运行模式说明

| 命令 | 说明 | 端口 |
|------|------|------|
| `docker-compose -f ./docker/docker-compose.yml up -d server` | Web 服务模式，提供 API 与 WebUI | 8000 |
| `docker-compose -f ./docker/docker-compose.yml up -d analyzer` | 定时任务模式，每日自动执行 | - |
| `docker-compose -f ./docker/docker-compose.yml up -d` | 同时启动两种模式 | 8000 |

### Docker Compose 配置

`docker-compose.yml` 使用 YAML 锚点复用配置：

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

services:
  # 定时任务模式
  analyzer:
    <<: *common
    container_name: stock-analyzer

  # FastAPI 模式
  server:
    <<: *common
    container_name: stock-server
    command: ["python", "main.py", "--serve-only", "--host", "0.0.0.0", "--port", "8000"]
    ports:
      - "8000:8000"
```

### `.env` 与数据目录映射说明

无论你使用 `docker run` 还是 Compose，建议同时保留下面两种映射：

- 环境变量注入：`--env-file .env` 或 Compose 的 `env_file`
  作用：把 `.env` 中的键值作为容器启动时的环境变量传入 Python 进程。
- 文件映射：`-v "$(pwd)/.env:/app/.env"` 或 Compose 的 `../.env:/app/.env`
  作用：让容器内的 Web 设置页和后端读写同一份 `.env` 文件，修改后可持久化到宿主机。

推荐同时映射这几个目录：

- `./data:/app/data`：数据库、缓存和运行时数据
- `./logs:/app/logs`：日志输出
- `./reports:/app/reports`：生成的分析报告
- `./strategies:/app/strategies:ro`：自定义策略 YAML（只读挂载）

如果你需要覆盖内置静态资源，还可以额外挂载：

- `./static:/app/static:ro`

### 常用命令

```bash
# 查看运行状态
docker-compose -f ./docker/docker-compose.yml ps

# 查看日志
docker-compose -f ./docker/docker-compose.yml logs -f server

# 停止服务
docker-compose -f ./docker/docker-compose.yml down

# 重建镜像（代码更新后）
docker-compose -f ./docker/docker-compose.yml build --no-cache
docker-compose -f ./docker/docker-compose.yml up -d server
```

### 手动构建镜像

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

## 本地运行详细配置

### 安装依赖

```bash
# Python 3.10+ 推荐
pip install -r requirements.txt

# 或使用 conda
conda create -n stock python=3.10
conda activate stock
pip install -r requirements.txt
```

**智能导入依赖**：`pypinyin`（名称→代码拼音匹配）和 `openpyxl`（Excel .xlsx 解析）已包含在 `requirements.txt` 中，执行上述 `pip install -r requirements.txt` 时会自动安装。若使用智能导入（图片/CSV/Excel/剪贴板）功能，请确保依赖已正确安装；缺失时可能报 `ModuleNotFoundError`。

### 命令行参数

```bash
python main.py                        # 完整分析（个股 + 大盘复盘）
python main.py --market-review        # 仅大盘复盘
python main.py --no-market-review     # 仅个股分析
python main.py --stocks 600519,300750 # 指定股票
python main.py --dry-run              # 仅获取数据，不 AI 分析
python main.py --no-notify            # 不发送推送
python main.py --schedule             # 定时任务模式
python main.py --force-run            # 非交易日也强制执行（Issue #373）
python main.py --debug                # 调试模式（详细日志）
python main.py --workers 5            # 指定并发数
```

---

## 定时任务配置

### GitHub Actions 定时

编辑 `.github/workflows/daily_analysis.yml`:

```yaml
schedule:
  # UTC 时间，北京时间 = UTC + 8
  - cron: '0 10 * * 1-5'   # 周一到周五 18:00（北京时间）
```

常用时间对照：

| 北京时间 | UTC cron 表达式 |
|---------|----------------|
| 09:30 | `'30 1 * * 1-5'` |
| 12:00 | `'0 4 * * 1-5'` |
| 15:00 | `'0 7 * * 1-5'` |
| 18:00 | `'0 10 * * 1-5'` |
| 21:00 | `'0 13 * * 1-5'` |

#### GitHub Actions 非交易日手动运行（Issue #461 / #466）

`daily_analysis.yml` 支持两种控制方式：

- `TRADING_DAY_CHECK_ENABLED`：仓库级配置（`Settings → Secrets and variables → Actions`），默认 `true`
- `workflow_dispatch.force_run`：手动触发时的单次开关，默认 `false`

推荐优先级理解：

| 配置组合 | 非交易日行为 |
|---------|-------------|
| `TRADING_DAY_CHECK_ENABLED=true` + `force_run=false` | 跳过执行（默认行为） |
| `TRADING_DAY_CHECK_ENABLED=true` + `force_run=true` | 本次强制执行 |
| `TRADING_DAY_CHECK_ENABLED=false` + `force_run=false` | 始终执行（定时和手动都不检查交易日） |
| `TRADING_DAY_CHECK_ENABLED=false` + `force_run=true` | 始终执行 |

手动触发步骤：

1. 打开 `Actions → 每日股票分析 → Run workflow`
2. 选择 `mode`（`full` / `market-only` / `stocks-only`）
3. 若当天是非交易日且希望仍执行，将 `force_run` 设为 `true`
4. 点击 `Run workflow`

### 本地定时任务

内建的定时任务调度器支持每天在指定时间（默认 18:00）运行分析。

#### 命令行方式

```bash
# 启动定时模式（启动时立即执行一次，随后每天 18:00 执行）
python main.py --schedule

# 启动定时模式（启动时不执行，仅等待下次定时触发）
python main.py --schedule --no-run-immediately
```

> 说明：定时模式每次触发前都会重新读取当前保存的 `STOCK_LIST`。如果同时传入 `--stocks`，该参数不会锁定后续计划执行的股票列表；需要临时只跑指定股票时，请使用非定时的单次运行命令。
>
> 从 `python main.py --schedule`、`python main.py --serve --schedule` 或等价内置调度模式启动后，WebUI 保存新的 `SCHEDULE_TIME` 会在下一轮调度检查内自动重绑 daily job，无需重启进程；旧的执行时间不会继续保留。

#### 环境变量方式

你也可以通过环境变量配置定时行为（适用于 Docker 或 .env）：

| 变量名 | 说明 | 默认值 | 示例 |
|--------|------|:-------:|:-----:|
| `SCHEDULE_ENABLED` | 是否启用定时任务 | `false` | `true` |
| `POSITION_WATCH_ENABLED` | 是否启用持仓信号监控（A/H 18:00、美股收盘后） | `true` | `false` |
| `SCHEDULE_TIME` | 每日执行时间 (HH:MM) | `18:00` | `09:30` |
| `SCHEDULE_RUN_IMMEDIATELY` | 启动服务时是否立即运行一次 | `true` | `false` |
| `TRADING_DAY_CHECK_ENABLED` | 交易日检查：非交易日跳过执行；设为 `false` 可强制执行 | `true` | `false` |

例如在 Docker 中配置：

```bash
# 设置启动时不立即分析
docker run -e SCHEDULE_ENABLED=true -e SCHEDULE_RUN_IMMEDIATELY=false ...
```

#### 交易日判断（Issue #373）

默认根据自选股市场（A 股 / 港股 / 美股）和 `MARKET_REVIEW_REGION` 判断是否为交易日：
- 使用 `exchange-calendars` 区分 A 股 / 港股 / 美股各自的交易日历（含节假日）
- 混合持仓时，每只股票只在其市场开市日分析，休市股票当日跳过
- 全部相关市场均为非交易日时，整体跳过执行（不启动 pipeline、不发推送）
- 断点续传和 `--dry-run` 的“数据已存在”判断共用同一套“最新可复用交易日”解析逻辑，不再直接使用服务器自然日
- `最新可复用交易日` 会按股票所属市场的本地时区解析：A 股使用 `Asia/Shanghai`，港股使用 `Asia/Hong_Kong`，美股使用 `America/New_York`
- 非交易日（周末 / 节假日）运行时，会回退到最近一个交易日检查本地数据；若该交易日数据已存在，则跳过重复抓取，否则继续补数
- 交易日盘中或收盘前运行时，会以上一个已完成交易日作为复用目标；交易日收盘后运行时，当日数据已存在则可直接跳过，不存在则继续抓取
- 覆盖方式：`TRADING_DAY_CHECK_ENABLED=false` 或 命令行 `--force-run`

#### 使用 Crontab

如果不想使用常驻进程，也可以使用系统的 Cron：

```bash
crontab -e
# 添加：0 18 * * 1-5 cd /path/to/project && python main.py
```

---

## 通知渠道详细配置

### 企业微信

1. 在企业微信群聊中添加"群机器人"
2. 复制 Webhook URL
3. 设置 `WECHAT_WEBHOOK_URL`

### 飞书

> ⚠️ **关键区分**：`FEISHU_WEBHOOK_SECRET`（Webhook 签名密钥）和 `FEISHU_APP_SECRET`（飞书应用 Secret）是两个完全不同的配置，不能互换。

**最小可用配置（无安全限制）：**

```env
FEISHU_WEBHOOK_URL=https://open.feishu.cn/open-apis/bot/v2/hook/your_hook_token
```

**完整步骤：**

1. **在飞书群聊中创建自定义机器人**：
   - 打开目标群聊 → 右上角「群设置」→「群机器人」→「添加机器人」→「自定义机器人」
   - 填写机器人名称，复制生成的 **Webhook URL**（格式：`https://open.feishu.cn/open-apis/bot/v2/hook/...`）
2. 设置 `FEISHU_WEBHOOK_URL`（即上一步复制的 URL）。
3. 查看机器人**安全设置**，根据启用的安全项决定是否需要补充配置：
   - **无额外安全设置**：仅填 `FEISHU_WEBHOOK_URL` 即可。
   - **开启了「签名校验」**：把飞书显示的 secret 填到 `FEISHU_WEBHOOK_SECRET`。两端必须同时启用或同时不填，否则飞书返回签名校验失败。
   - **开启了「关键词」**：把同一个关键词填到 `FEISHU_WEBHOOK_KEYWORD`；系统会自动在每条消息前补上，无需手动修改报告模板。
   - **开启了 IP 白名单**：确保当前运行环境的出口 IP 在白名单中（本地/Docker/GitHub Actions 出口 IP 各不相同）。
4. `FEISHU_APP_ID` / `FEISHU_APP_SECRET` 是飞书应用 / Stream Bot / 云文档模式专用，不会触发群 Webhook 推送，不要用它们替代 `FEISHU_WEBHOOK_URL`。

**常见失败原因：**
- 只填了 `FEISHU_APP_ID` / `FEISHU_APP_SECRET`，没有配置 `FEISHU_WEBHOOK_URL`
- 飞书机器人开启了「签名校验」，但 `FEISHU_WEBHOOK_SECRET` 未配置（或误填为 `FEISHU_APP_SECRET`）
- 飞书机器人开启了「关键词」，但本地没有同步配置 `FEISHU_WEBHOOK_KEYWORD`
- 机器人没有被加入目标群，或群管理员限制了机器人发言
- 飞书侧额外配置了 IP 白名单，但当前运行环境 IP 不在白名单中
- 消息内容超长：飞书单条消息有长度限制，系统会自动分段发送；如需在一个文档内查看完整内容，可配置飞书云文档功能（`FEISHU_APP_ID` / `FEISHU_APP_SECRET` / `FEISHU_FOLDER_TOKEN`）

更完整的图文排查请看 [docs/bot/feishu-bot-config.md](bot/feishu-bot-config.md)。
### Telegram

1. 与 @BotFather 对话创建 Bot
2. 获取 Bot Token
3. 获取 Chat ID（可通过 @userinfobot）
4. 设置 `TELEGRAM_BOT_TOKEN` 和 `TELEGRAM_CHAT_ID`
5. (可选) 如需发送到 Topic，设置 `TELEGRAM_MESSAGE_THREAD_ID` (从 Topic 链接末尾获取)

### 邮件

1. 开启邮箱的 SMTP 服务
2. 获取授权码（非登录密码）
3. 设置 `EMAIL_SENDER`、`EMAIL_PASSWORD`、`EMAIL_RECEIVERS`

支持的邮箱：
- QQ 邮箱：smtp.qq.com:465
- 163 邮箱：smtp.163.com:465
- Gmail：smtp.gmail.com:587

**股票分组发往不同邮箱**（Issue #268，可选）：
配置 `STOCK_GROUP_N` 与 `EMAIL_GROUP_N` 可实现不同股票组的报告发送到不同邮箱，例如多人共享分析时互不干扰。`STOCK_LIST` 仍决定本次实际分析的股票集合，`STOCK_GROUP_N` 应写成 `STOCK_LIST` 的子集；它只影响邮件收件人，不会改变 Telegram、企业微信、Webhook 等其他渠道收到的完整报告。大盘复盘会发往所有配置的邮箱。

> GitHub Actions 限制：截至 2026-03-29，仓库自带 `daily_analysis.yml` 不会自动导入任意编号的 `STOCK_GROUP_N` / `EMAIL_GROUP_N`。因此如果你只在仓库 Secrets / Variables 中新增这些变量，而没有修改 workflow 显式映射，它们不会进入运行进程，看起来就像“分组配置不生效”。

```bash
STOCK_LIST=600519,300750,002594,AAPL
STOCK_GROUP_1=600519,300750
EMAIL_GROUP_1=user1@example.com
STOCK_GROUP_2=002594,AAPL
EMAIL_GROUP_2=user2@example.com
```

### 自定义 Webhook

支持任意 POST JSON 的 Webhook，包括：
- 钉钉机器人
- Discord Webhook
- Slack Webhook
- Bark（iOS 推送）
- 自建服务

设置 `CUSTOM_WEBHOOK_URLS`，多个用逗号分隔。

如需适配 AstrBot、NapCat 或自建服务的特殊 body，可设置 `CUSTOM_WEBHOOK_BODY_TEMPLATE`。该值必须渲染为 JSON object，推荐使用 `$content_json` 避免换行和引号破坏 JSON：

```env
CUSTOM_WEBHOOK_BODY_TEMPLATE={"msg_type":"text","content":$content_json}
```

可用占位符：`$content_json`、`$content`、`$title_json`、`$title`。

### Discord

Discord 支持两种方式推送：

**方式一：Webhook（推荐，简单）**

1. 在 Discord 频道设置中创建 Webhook
2. 复制 Webhook URL
3. 配置环境变量：

```bash
DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/xxx/yyy
```

**方式二：Bot API（需要更多权限）**

1. 在 [Discord Developer Portal](https://discord.com/developers/applications) 创建应用
2. 创建 Bot 并获取 Token
3. 邀请 Bot 到服务器
4. 获取频道 ID（开发者模式下右键频道复制）
5. 配置环境变量：

```bash
DISCORD_BOT_TOKEN=your_bot_token
DISCORD_MAIN_CHANNEL_ID=your_channel_id
```

如果你要接收 Discord Slash Command / Interaction 回调，而不仅是向 Discord 推送消息，还需要在 Discord Developer Portal 的 `General Information -> Public Key` 复制公钥并配置：

```bash
DISCORD_INTERACTIONS_PUBLIC_KEY=your_public_key
```

未配置该公钥时，系统会拒绝所有 Discord 入站 webhook 请求。

### Slack

Slack 支持两种方式推送，同时配置时优先使用 Bot API，确保文本与图片发送到同一频道：

**方式一：Bot API（推荐，支持图片上传）**

1. 创建 Slack App：https://api.slack.com/apps → Create New App
2. 添加 Bot Token Scopes：`chat:write`、`files:write`
3. 安装到工作区并获取 Bot Token (xoxb-...)
4. 获取频道 ID：频道详情 → 底部复制频道 ID
5. 配置环境变量：

```bash
SLACK_BOT_TOKEN=xoxb-...
SLACK_CHANNEL_ID=C01234567
```

**方式二：Incoming Webhook（配置简单，仅文本）**

1. 在 Slack App 管理页面创建 Incoming Webhook
2. 复制 Webhook URL
3. 配置环境变量：

```bash
SLACK_WEBHOOK_URL=https://hooks.slack.com/services/T.../B.../xxx
```

### Pushover（iOS/Android 推送）

[Pushover](https://pushover.net/) 是一个跨平台的推送服务，支持 iOS 和 Android。

1. 注册 Pushover 账号并下载 App
2. 在 [Pushover Dashboard](https://pushover.net/) 获取 User Key
3. 创建 Application 获取 API Token
4. 配置环境变量：

```bash
PUSHOVER_USER_KEY=your_user_key
PUSHOVER_API_TOKEN=your_api_token
```

特点：
- 支持 iOS/Android 双平台
- 支持通知优先级和声音设置
- 免费额度足够个人使用（每月 10,000 条）
- 消息可保留 7 天

### Markdown 转图片（可选）

配置 `MARKDOWN_TO_IMAGE_CHANNELS` 可将报告以图片形式发送至不支持 Markdown 的渠道（telegram, wechat, custom, email, slack）。

**依赖安装**：

1. **imgkit**：已包含在 `requirements.txt`，执行 `pip install -r requirements.txt` 时会自动安装
2. **wkhtmltopdf**（默认引擎）：系统级依赖，需手动安装：
   - **macOS**：`brew install wkhtmltopdf`
   - **Debian/Ubuntu**：`apt install wkhtmltopdf`
3. **markdown-to-file**（可选，emoji 支持更好）：`npm i -g markdown-to-file`，并设置 `MD2IMG_ENGINE=markdown-to-file`

未安装或安装失败时，将自动回退为 Markdown 文本发送。

**单股推送 + 图片发送**（Issue #455）：

单股推送模式（`SINGLE_STOCK_NOTIFY=true`）下，若希望 Telegram 等渠道以图片形式推送，需同时配置 `MARKDOWN_TO_IMAGE_CHANNELS=telegram` 并安装转图工具（wkhtmltopdf 或 markdown-to-file）。个股日报汇总同样支持转图，无需额外配置。

**故障排查**：若日志出现「Markdown 转图片失败，将回退为文本发送」，请检查 `MARKDOWN_TO_IMAGE_CHANNELS` 配置及转图工具是否已正确安装（`which wkhtmltoimage` 或 `which m2f`）。

---

## 数据源配置

系统默认使用 AkShare（免费），也支持其他数据源：

### AkShare（默认）
- 免费，无需配置
- 数据来源：东方财富爬虫

### Tushare Pro
- 需要注册获取 Token
- 更稳定，数据更全
- 设置 `TUSHARE_TOKEN`

### Baostock
- 免费，无需配置
- 作为备用数据源

### YFinance
- 免费，无需配置
- 支持美股/港股数据
- 美股历史数据与实时行情均统一使用 YFinance，以避免 akshare 美股复权异常导致的技术指标错误

### Longbridge（长桥）
- 美股/港股数据兜底，补充 YFinance 缺失的量比、换手率、PE 等字段
- 需从 [open.longbridge.com](https://open.longbridge.com/) 注册并获取 App Key / App Secret / Access Token
- 设置 `LONGBRIDGE_APP_KEY`、`LONGBRIDGE_APP_SECRET`、`LONGBRIDGE_ACCESS_TOKEN`
- 接入点可配 `LONGBRIDGE_HTTP_URL`、`LONGBRIDGE_QUOTE_WS_URL`、`LONGBRIDGE_TRADE_WS_URL`、`LONGBRIDGE_REGION`
- 其余可选参数见官方 [环境变量说明](https://open.longbridge.com/zh-CN/docs/getting-started#环境变量)
- 仅在 YFinance（美股）或 AkShare（港股）返回数据不完整时自动触发，不影响 A 股链路

### 东财接口频繁失败时的处理

若日志出现 `RemoteDisconnected`、`push2his.eastmoney.com` 连接被关闭等，多为东财限流。建议：

1. 在 `.env` 中设置 `ENABLE_EASTMONEY_PATCH=true`
2. 将 `MAX_WORKERS=1` 降低并发
3. 若已配置 Tushare，可优先使用 Tushare 数据源

---

## 高级功能

### Web 研究工作台

首页「研究工作台」沿用 `/agent-trace` 和原会话链接。点击研究示例只填入问题；点击「运行」才会发起分析。点击历史问题可直接阅读记录，「继续」会再次运行。窄屏默认收起历史，桌面端单独记忆折叠偏好。「清空记录」会调用 `DELETE /api/v1/agent/trace/runs/{run_id}` 逐条永久删除服务端 `data/agent_traces/` 下的报告文件，删除后刷新不会恢复；会话行和多轮列表右侧的删除按钮只删除对应一轮，普通用户仅能删除自己的记录，管理员可删除全部。

「结论」优先展示风控允许的动作；有调整时对照原判断，执行方案另列。通过「阅读完整报告」查看正文，点击证据行进入对应分析步骤。会话编号、工具调用与 Token 统计位于「可观测」。候选池出现兜底或数据不完整提示时，请先核对来源和诊断信息，评分仅用于池内排序。

**分析时的消息证据**。A 股选股与单股分析按北京时间向前查七天，只读取已经发布、已入库、当前版本在决策前可见且未过期的公司消息。只给定历史日期时以当天结束为上限，盘中回放应传具体时间。后续修订的旧版本无法还原时跳过。阅读页可向后查看的报道不会带入历史分析。独立哨兵在空窗期结束时唤醒，随后沿用原间隔。

正向消息仍需通过原有评分、映射和利好条件，只补充已有候选。反证和查证材料不作为入池依据。席位、深挖及单股输入包含来源、发布时间、标题、报道阶段和待核实问题。传导链属于假设，澄清与中止不继续推演。快照记录命中与过滤，深挖记录见 `news_audit`，单股本地预读见 `local_news_evidence`。其中 `explicit_headline_matches` 只记录输出中逐字出现的标题（至少六个字符），无法证明模型采纳或改变判断。

「消息信号」按北京时间从新到旧排列，可选日期和分类。点击标题展开正文、来源和反馈。关联置信度按证据分级。财联社随文名单和原文名称或代码吻合时为高，仅按原文公司名匹配时为中。仅有主题时不判断受益股。置信度不衡量消息真伪或上涨概率。详情接口可选 `context=true`，按发布时间前后各 14 天检索已有报道，最多展示 4 条。消息脉络标明共同提及的词，可点开再返回。原文可核对时展示计划、执行、风险提示等阶段，同一主体同类业务可以跨阶段关联，不能据此认定为同一笔交易。合并报道优先核对标题对应的原文。仅公司名匹配的报道单独折叠。澄清或中止时停止推演。可能的传导路径按事件和原文提示待核实环节，不表明因果关系，不参与选股。列表接口使用 `timeline=true` 和 `offset` 分页，返回 `has_more`。原有评分排序、选股、图谱及维护接口保留。

「信号预览」展示最近一根日线的收盘价及日期，不是实时报价。图下可展开评分拆解和行情来源；扫描失败会在顶部提示。「候选池」优先展示列表和异常提示，点击股票查看证据，运行说明移至「数据诊断」。

模拟盘不产生真实委托。回撤状态显示在「风控设置」摘要中，展开后可修改参数；保存后下次结算生效。图表页首次访问时按需加载，若部署更新后提示资源加载失败，请刷新页面。

### 港股支持

使用 `hk` 前缀指定港股代码：

```bash
STOCK_LIST=600519,hk00700,hk01810
```

### ETF 与指数分析

针对指数跟踪型 ETF 和美股指数（如 VOO、QQQ、SPY、510050、SPX、DJI、IXIC），分析仅关注**指数走势、跟踪误差、市场流动性**，不纳入基金管理人/发行方的公司层面风险（诉讼、声誉、高管变动等）。风险警报与业绩预期均基于指数成分股整体表现，避免将基金公司新闻误判为标的本身利空。详见 Issue #274。

### 多模型切换

配置多个模型，系统自动切换：

```bash
# Gemini（主力）
GEMINI_API_KEY=xxx
GEMINI_MODEL=gemini-3-flash-preview

# OpenAI 兼容（备选）
OPENAI_API_KEY=xxx
OPENAI_BASE_URL=https://api.deepseek.com
OPENAI_MODEL=deepseek-v4-flash
# deepseek-chat / deepseek-reasoner 仍兼容，但官方已标记为 2026/07/24 后废弃
```

### 高级模型路由（底层由 LiteLLM 驱动）

详见 [LLM 配置指南](LLM_CONFIG_GUIDE.md)。默认使用时你只需要理解主模型、备选模型和模型渠道；如果进入这一节，说明你要直接使用底层 [LiteLLM](https://github.com/BerriAI/litellm) 路由能力，无需单独启动 Proxy 服务。

**两层机制**：同一模型多 Key 轮换（Router）与跨模型降级（Fallback）分层独立，互不干扰。

**多 Key + 跨模型降级配置示例**：

```env
# 主模型：3 个 Gemini Key 轮换，任一 429 时 Router 自动切换下一个 Key
GEMINI_API_KEYS=key1,key2,key3
LITELLM_MODEL=gemini/gemini-3-flash-preview

# 跨模型降级：主模型全部 Key 均失败时，按序尝试 Claude → GPT
# 需配置对应 API Key：ANTHROPIC_API_KEY、OPENAI_API_KEY
LITELLM_FALLBACK_MODELS=anthropic/claude-3-5-sonnet-20241022,openai/gpt-4o-mini
```

**预期行为**：首次请求用 `key1`；若 429，Router 下次用 `key2`；若 3 个 Key 均不可用，则切换到 Claude，再失败则切换到 GPT。

> ⚠️ `LITELLM_MODEL` 必须包含 provider 前缀（如 `gemini/`、`anthropic/`、`openai/`），
> 否则系统无法识别应使用哪组 API Key。旧格式的 `GEMINI_MODEL`（无前缀）仅用于未配置 `LITELLM_MODEL` 时的自动推断。

**依赖说明**：`requirements.txt` 中保留 `openai>=1.0.0`，因 LiteLLM 内部依赖 OpenAI SDK 作为统一接口；显式保留可确保版本兼容性，用户无需单独配置。

**视觉模型（图片提取股票代码）**：详见 [LLM 配置指南 - Vision](LLM_CONFIG_GUIDE.md#41-vision-模型图片识别股票代码)。

从图片提取股票代码（如 `/api/v1/stocks/extract-from-image`）使用统一视觉模型接入，底层采用 LiteLLM Vision 与 OpenAI `image_url` 格式，支持 Gemini、Claude、OpenAI、DeepSeek 等 Vision-capable 模型。返回 `items`（code、name、confidence）及兼容的 `codes` 数组。

> 兼容性说明：`/api/v1/stocks/extract-from-image` 响应在原 `codes` 基础上新增 `items` 字段。若下游客户端使用严格 JSON Schema 且不接受未知字段，请同步更新 schema。

**智能导入**：除图片外，还支持 CSV/Excel 文件及剪贴板粘贴（`/api/v1/stocks/parse-import`），自动解析代码/名称列，名称→代码解析支持本地映射、拼音匹配及 AkShare 在线 fallback。依赖 `pypinyin`（拼音匹配）和 `openpyxl`（Excel 解析），已包含在 `requirements.txt` 中。

- **AkShare 名称解析缓存**：名称→代码解析使用 AkShare 在线 fallback 时，结果缓存 1 小时（TTL），避免频繁请求；首次调用或缓存过期后会自动刷新。
- **CSV/Excel 列名**：支持 `code`、`股票代码`、`代码`、`name`、`股票名称`、`名称` 等（不区分大小写）；无表头时默认第 1 列为代码、第 2 列为名称。
- **常见解析失败**：文件过大（>2MB）、编码非 UTF-8/GBK、Excel 工作表为空或损坏、CSV 分隔符/列数不一致时，API 会返回具体错误提示。

- **模型优先级**：`VISION_MODEL` > `LITELLM_MODEL` > 根据已有 API Key 推断（`OPENAI_VISION_MODEL` 已废弃，请改用 `VISION_MODEL`）
- **Provider 回退**：主模型失败时，按 `VISION_PROVIDER_PRIORITY`（默认 `gemini,anthropic,openai`）自动切换到下一个可用 provider
- **主模型不支持 Vision 时**：若主模型为 DeepSeek 等非 Vision 模型，可显式配置 `VISION_MODEL=openai/gpt-4o` 或 `gemini/gemini-2.0-flash` 供图片提取使用
- **配置校验**：若配置了 `VISION_MODEL` 但未配置对应 provider 的 API Key，启动时会输出 warning，图片提取功能将不可用

### 调试模式

```bash
python main.py --debug
```

日志文件位置：
- 常规日志：`logs/stock_analysis_YYYYMMDD.log`
- 调试日志：`logs/stock_analysis_debug_YYYYMMDD.log`
- API 服务入口（`python server.py` 或 `python main.py --serve-only`）会把 uvicorn / FastAPI 日志继续写入对应的 `logs/api_server_YYYYMMDD.log` 和调试日志文件。
- WebUI 入口（`python webui.py`）会写入 `logs/web_server_YYYYMMDD.log` 和调试日志文件。

调试日志默认保留项目自身 DEBUG 信息，但会将 LiteLLM 内部日志压低到 `WARNING`，避免流式生成时按 token 写入大量第三方调试日志；如需排查 LiteLLM 内部细节，可在 `.env` 中临时设置 `LITELLM_LOG_LEVEL=DEBUG`。

### SQLite 写入稳态配置

默认文件型 SQLite 会在连接建立时启用 `WAL` 并设置 `busy_timeout`，`save_daily_data()` 也已改为按 `(code, date)` 批量原子 upsert，以降低批量更新和并发回写时的锁竞争。

如需调整，可在 `.env` 中设置：

| 变量 | 默认值 | 说明 |
|------|-------|------|
| `SQLITE_WAL_ENABLED` | `true` | 文件型 SQLite 是否启用 `journal_mode=WAL` |
| `SQLITE_BUSY_TIMEOUT_MS` | `5000` | SQLite 等锁超时（毫秒） |
| `SQLITE_WRITE_RETRY_MAX` | `3` | 遇到 `database is locked` / `database table is locked` 时的最大重试次数 |
| `SQLITE_WRITE_RETRY_BASE_DELAY` | `0.1` | 写入重试基础退避时间（秒，按指数退避递增） |

---

## 回测功能

**每日首选模拟盘**

开启 `AGENT_PAPER_TRADING_ENABLED=true` 并运行 `rtk .venv/bin/python main.py --schedule` 后，现有后台任务每 30 分钟检查，工作日默认 18:00 起用本地日线结算。已有调度进程时无需重复启动。A 跟随 AI，B 跟踪原价格区间。C 和 E 分别使用独立 SQLite 账本 c.db 和 e.db，按北京时间从上个交易日 09:30（含）到本交易日 09:30（不含）读取已完成的成功选股报告。没有可靠完成时间的旧报告仍按目录日期归入下一交易日。仅使用裁决为 wait、monitor 或 open 的首选，条件型首选也做假设模拟，不赋予真实下单权限。同股去重，普通观察股不补位。日线需已同步，缺失行情或任务离线可能造成遗漏。此任务不生成新的选股报告。

**严格模拟盘的次日条件单**

同时启用每日选股和模拟盘后，定时选股在组合配置阶段使用 A 盘的已结算虚拟现金、总权益和持仓。首次使用 `AGENT_PAPER_TRADING_INITIAL_CASH`（默认 10 万元），之后沿用账本，现金为零时不补款。结算有先后顺序，报告会注明余额日期，成交时按实际账本重新检查。账本损坏或无法确认交易日时只生成研究报告。交互选股不注入虚拟资金。

A 盘保留原有明确开仓规则，另支持新定时报告的 `final_report_json.paper_orders`。上个交易日 15:00 至本交易日 09:30 前，以北京时间最新完成的定时报告为准。组合须明确提出条件单和独立模拟仓位，裁决须无修改采纳、保持等待，并在 `approved_paper_codes` 中逐股批准。只有上一交易日的行情、唯一定价情景、完整有效的价格和风险条件才能生成模拟订单。单独的“等待”、一般观察、需要资金或分时确认的计划均不成交。其余账本不读取这些订单。

新选股报告会在结论和候选列表中区分两种等待状态。报告显示“等待入场”时，须逐股看批准结果，其他股票仍可能处于“暂时观望”。

- **等待入场**。A 盘只列已获批的次日条件单，注明有效日、开盘或收盘核验、区间和模拟仓位上限。研究有效期可以更长，模拟订单只在指定交易日有效。手动选股在有可用资金、裁决原样采纳且区间、止损、时效等检查通过时提示自行确认，不自动下单。
- **暂时观望**。到价仅供复查。未录入账户时仍可查看研究计划，观察区间本身不会生成模拟订单。

`final_report_json.entry_status` 和 `decision_plans[代码].entry_status` 分别保存报告和逐股状态，取值为 `pending_entry` 或 `watch_only`。它们记录报告生成时的判断，不能授权交易。结算后在模拟盘的“开仓复盘”查看是否成交及失效原因。历史报告按原文显示。

有效日只核对指定的开盘价或收盘价是否落在区间内，按该价格模拟成交，盘中触价不替代确认。收盘确认前曾触及止损、全天同价、停牌或缺失行情均跳过。开收盘价成交为日线模拟假设，无法反映真实排队和滑点。沿用资金、费用、持仓数、回撤和交易单位限制，条件单的单股比例还受模拟盘默认预算和配置上限限制。未成交当日失效，成交按原有次日可卖、止损和止盈逻辑结算。开仓复盘显示结果，交易来源为 `daily_conditional`。旧报告不追补。比较 A 盘历史表现时应以启用新版的日期分段。

新选股报告的 `final_report_json.decision_plans` 保留组合条件和失效参考，`featured_picks` 记录同一份首选计划。先看「结论」，再从「报告」展开条件与风险。价格和止损冲突时暂停执行，未提供仓位时不默认试仓。定时报告内嵌的裁决和手动分析的独立裁决均可读取。裁决不一致、已过期、明确使用当日或未来行情的首选会被跳过。首选实验只沿用样本和时效约束，C、E 用各自公式计算模拟价格，不能作为正式交易指令。

模拟盘「开仓复盘」读取总览接口的 `execution_history`，展示最近五次有记录的结算日期范围内各标的的成交、价格差、资金或风险限制和报告跳过原因。旧账本无法追溯的原因留空。同一天再次结算会替换当日记录，不回写更早的日期。

单股报告图表保留基准日快照，按需读取本地后续日线，最长覆盖基准日后 90 个自然日。图表接口追加 `forward` 和各方案的失效价、截止日与量价复查进度。两段行情基准价格无法核对时只显示原始行情。均线与量能根据可用日线动态计算，量价确认只用于复核，不更新原裁决或自动下单。

C 仅当日按前收减半个 ATR14 模拟限价回踩。E 按下节的开盘缺口与趋势切换。新仓按模拟成交价下方 1.5 ATR 设止损，计划损失含参考滑点与费用不超过前次净值 0.5%，单股预算至多 15%，最多 3 只，沿用更严格的用户上限。最小交易单位不足时放弃。跳空、跌停和 T+1 可能令实际损失超过预算。买入当日不卖，次日优先处理前收已破止损和日内止损，否则收盘退出。一字价或不可交易时顺延。回撤保护触发后 C、E 停止新开仓但不暂停退出。此规则与固定持有两日的历史试验有差异。

模拟盘接口支持 A、B、C、E。运行 `rtk .venv/bin/python scripts/run_paper_trading.py --report-only` 重建报告。默认 data/paper_trading/report/report.json 的 featured_sessions 记录每日首选、触发和成交，同日重跑替换记录。四账本有共同净值日期后 comparison.common_window 给出共同起止日与区间收益。A、B 和 C、E 的标的范围不同。回滚时恢复此前代码并重启调度，保留独立账本。手动指定 `--book A,B` 只影响该次调用。

**首选股执行对照**

先按下节生成 selection-alpha.json，再运行 `rtk .venv/bin/python scripts/featured_execution.py selection-alpha.json > execution.json`。从各期限 featured 取并集，按日期及股票去重。固定退出从成交当日算起，第 2、3、5、10 日收盘卖出，无额外止损。动态退出从次日起按历史最高收盘价与买价的较大值回撤 1.5 ATR 止损，买价上方 2 ATR 止盈，最迟第 10 日退出。冲突时先止损，跳空低开按更低价。脚本仅做研究，不能生成交易权限。

A 重建原引擎主方案，B 次日开盘，C 前收减半个 ATR 仅挂一天，D 首日收盘突破前 20 日高点后次日开盘，E 开盘偏离前收超过 1 ATR 时放弃，否则在收盘高于上升的 20 日线且高开不超过半个 ATR 时采用 B，其余采用 C。E 假设开盘时能即时执行。net 按原始机会日等权，未成交为零，per_trade 仅按成交笔数计算。因子按信号日折算，单价日简化处理，结果不含资金容量限制。

**用产品历史报告评估选股**

运行 `rtk .venv/bin/python scripts/selection_alpha_replay.py > selection-alpha.json`。可用 `--data` 指向包含 agent_traces、stock_analysis.db、adj_factors.db 和 factor_eval_cache 的数据目录。脚本只读本地数据，缺少中证全指缓存时停止。报告结论区仅展示机会首选与执行首选，正文另列可观察标的。两交易日复核仅为提示，不改变条件单、信号期限、提醒调度或模拟盘。

回放使用成功且裁决为 wait、monitor 或 open 的报告。与首选模拟盘共用内嵌或独立裁决、结构化首选和有效期检查。按上海时间完成后第一个严格晚于完成时间的开盘计算，09:30 整完成顺延，旧记录无精确时间时按目录日期结束后可用处理。中证全指缓存中间缺少本地沪深交易日时停止。观察期到第 2、5、10、20 个交易日收盘。对首选合并去重，同入场日同股票只计一次，先在当日等权再按日期等权。对照中证全指 000985.CSI 同期开收盘，股票用复权因子调整，净超额再计参考买卖费用及滑点。两端一字价、数据缺失和未满窗口分别计数。paired_pp 按同一报告分组求差后按入场日取平均，其中 remaining_pool 只比较原池中的首选与其余原池股票。收益差单位为百分点，不代表经过因子中性化的收益、条件成交或账户回报。相邻持有期可能重叠。

**没有账户时如何读选股报告**

每日选股和交互选股共用同一条研究流程。初筛的“账户适配”沿用原字段 `account_fit`，只衡量风险偏好和持有周期。系统不会把账户摘要自动传给候选发现、初筛、深挖和定价。用户在问题中主动写出的金额仍属于原始问题。

新报告的 `final_report_json.opportunity_plans` 按股票代码保存研究判断。优先看“机会首选”，再看“逐股研究计划”的入场区间、量价确认、不追高边界、止损、论点失效、退出目标、有效期和复查条件。仅缺少退出目标、有效期或复查条件的观察对象仍可能成为机会首选，须先补齐缺口。没有选定唯一定价情景时只保留深挖观察依据。价格冲突时暂停判断，备用定价只使用个股锚点，不会用指数或统计分位替代。

`account_execution` 区分未录入账户、现金未知、无可用现金和现金为正。前三种状态下不计算个人金额，不给出立即开仓或执行首选。现金为正仍需通过市场和风控检查。原版模拟盘按执行计划处理，首选模拟盘仍可独立检验研究首选。旧报告不自动改写。

**决策分项实验**

运行 `rtk .venv/bin/python scripts/decision_experiments.py --output reports/decision-run-01`，每次指定新目录。可传入相同的 `--data`。只读本地 A 股归档，不运行模型、交易或通知。查看 `report.md`，按 `results.json` 中的 audit、ranking、selection、execution 和 singles 逐笔核对取样、初筛、首选、模拟成交和风控。历史档案含内部运行编号，请勿提交。

开仓诊断见 `results.json` 的 `opening` 和每轮 `audit[].opening`。新选股在 `stock_selection.json` 的 `allocation_audit` 中留存组合输出归一化后、市场限制前的动作，市场限制后的动作，以及账户限制后、裁决前的动作和时间，包含降级来源，不增加账户金额。复用的旧组合和来源冲突的记录不用于比较。历史样本用有序的组合与裁决事件，按目录启动时间估计交易时段，缺少市场限制前动作时不能推算实际拦截次数。定时任务成功但选股失败单列。两版市场规则对照只检验同一份假设开仓能否通过市场限制，旧规则固定为 50b6392。没有重新生成模型决策，不改变模拟盘或选股权限。

初筛按现行六项评分上限校验。保留原有淘汰结果，剔除明确降级、有效标的不足两只、参评分数异常和行情不足的轮次。对每轮分别以总分、总分减单项和未淘汰股票等权生成对照，最高分并列时均分。按同日同轮净超额求差，先对当日各轮平均，再对日期平均。未改变排序的日期保留。不重叠检验按最早日期起算。去掉一项评分不能替代关闭整个研究模块。最终单一首选只在同轮参评名单内比较。

执行组固定两日窗口，用同一批首选对比开盘、回调、趋势与回调，分别开启和关闭买入价下方 1.5 倍平均真实波幅的次日保护止损。前 21 根日线沿用模拟盘原价，未来行情按前收日复权因子换算，另列因子不变子集。现金按零收益，参考费用和滑点沿用价格引擎，未模拟账户仓位。单股部分只展示留有风控前后动作的开仓拦截，假设开盘买入仅作对照。结果不能归因于辩论或直接作为调参依据。

**A 股入场点位离线对照**

未成交且后续委托期最低价仍高于限价时，明细中的 `net_rr_at_low` 表示按该最低价计算的参考净盈亏比。`below_minimum_at_low` 汇总低于原门槛的次数。该诊断只用于事后归因。

`rtk .venv/bin/python scripts/pricing_entry_replay.py --windows 12 --stride 5 --details` 只读本地 SQLite。默认取历史计划涉及的股票，支持 `--symbols 600519 002475` 和 `--db`。每股从最近有 37 根后续日线的位置往前取 12 个窗口，间隔 5 根。省略 `--details` 只打印汇总。历史评审按全库记录统计，与回放窗口独立。新报告会区分未收到评审、未启用、未完成和缺少有效维度判决。

- A 用截至当天的 720 根日线重建原版主方案，不补今天的筹码。B 对所有原支撑区域做资格检查，优先选最近的合格区域。
- C、D 各自在 B 上独立尝试一个更近的区域，仅限周线支持。C 要求上升的十日均线靠近五日低点，收盘价高于低点 0.3 至 1 ATR。D 要求至少 1.5 倍前二十日均量、收盘突破此前二十日高点且距离不超过 1 ATR。两者使用各自的价格与趋势或成交量条件替代原多来源聚类，按支撑计算止损，仍须通过原阻力目标和净盈亏比检查。
- E 只改变 B 的确认方式，额外接受触价后在确认期内收阳并收复入场上沿。沿用原次日起限价、涨跌停、T+1 和参考成本。各组均不写入交易计划或模拟盘。
- F 独立评估趋势回踩，不沿用 B 的候选。周线支持、收盘高于上行十日均线时，以三日最低价为下沿，止损再下移 0.25 ATR。目标参考前二十日高点，满足 D 的突破条件时才按前期振幅上推最多 2 ATR，已有更近阻力时取近值。入场上沿按扣费后净盈亏比至少 1.20 反推，同时受现价、区间宽度和止损距离约束。G 仅在 F 上增加 E 的收复确认。
- H 按信号日个股趋势选方案。收盘价高于 20 日线、20 日线高于 60 日线且高于五天前的 20 日线时只用 F。三项都反向时空仓，其余用 C。I 采用 H 的点位，原形态确认当日还需收盘不低于入场上沿。没有选中方案时不补单。

使用 `--sessions` 时，每只股票根据代码哈希固定分配到一个指定交易日，覆盖滚动窗口设置。缺少当日日线直接跳过。以下命令演示两批独立样本的比较，需要本地数据库覆盖所选日期及前后窗口。

```bash
rtk .venv/bin/python scripts/pricing_entry_replay.py --sample-size 120 --sessions 2026-06-01 2026-06-02 --details > early.json
rtk .venv/bin/python scripts/pricing_entry_replay.py --sample-offset 120 --sample-size 120 --sessions 2026-09-01 2026-09-03 --details > late.json
rtk .venv/bin/python scripts/pricing_entry_compare.py early.json late.json
```

比较器拒绝重复股票和前期结果窗口跨入后期的输入。九组统一剔除任一组无法判定的窗口。每次机会使用相同名义金额，空仓或未成交收益计零，`opportunity_bps` 按全部可比较机会取平均，100 基点等于 1%。按信号日合并后，分别剔除绝对收益贡献最高日和相对 A 增益最高日，复算对应指标。前期原值与压力测试后的绝对收益、相对增益须全部为正，再按原值选最高者。仅检查该候选在后期是否重复通过。该筛选不能证明统计显著性，也不会切换正式规则。

扩大样本可用 `rtk .venv/bin/python scripts/pricing_entry_replay.py --sample-size 240 --workers 5 --windows 5 --stride 20 --details`。本地六位 0、3、6 开头代码按 SHA-256 排序，保持数据库不变时使用 `--sample-offset 240 --sample-size 300` 可抽取下一批。数据不足的窗口计入 skipped。历史成交率 `historical_fill_pct` 只按结果明确的有效方案计算，剔除无法评估及日内次序不明的 UNRESOLVED，不能直接用作下一笔的成交概率。确定性价格回测在跳空跌破止损时按开盘价计滑点，止损遇一字跌停时等待可交易日开盘，超出持有窗口仍受阻则标记无法评估。

`distinct_touches` 按股票和触价日去重。`missed_after_rally` 统计有方案且可评估、未成交、第五日收盘较基准上涨至少 3% 的窗口。`mean_net_pct` 只统计已平仓结果，无样本返回 null。窗口可重叠，选股有偏，诊断码可并存，C/D 诊断只描述附加条件。结果不代表组合收益或账户许可。

回测模块自动对历史 AI 分析记录进行事后验证，评估分析建议的准确性。

### 工作原理

1. 选取已过冷却期（默认 14 天）的 `AnalysisHistory` 记录
2. 获取分析日之后的日线数据（前向 K 线）
3. 根据操作建议推断预期方向，与实际走势对比
4. 评估止盈/止损命中情况，模拟执行收益
5. 汇总为整体和单股两个维度的表现指标

### 操作建议映射

| 操作建议 | 仓位推断 | 预期方向 | 胜利条件 |
|---------|---------|---------|---------|
| 买入/加仓/strong buy | long | up | 涨幅 ≥ 中性带 |
| 卖出/减仓/strong sell | cash | down | 跌幅 ≥ 中性带 |
| 持有/hold | long | not_down | 未显著下跌 |
| 观望/等待/wait | cash | flat | 价格在中性带内 |

### 配置

在 `.env` 中设置以下变量（均有默认值，可选）：

| 变量 | 默认值 | 说明 |
|------|-------|------|
| `BACKTEST_ENABLED` | `true` | 每日分析自动回测和定时模式收盘后复盘，关闭仍可手动更新 |
| `BACKTEST_EVAL_WINDOW_DAYS` | `10` | 评估窗口（交易日数） |
| `BACKTEST_MIN_AGE_DAYS` | `14` | 仅回测 N 天前的记录，避免数据不完整 |
| `BACKTEST_ENGINE_VERSION` | `v1` | 引擎版本号，升级逻辑时用于区分结果 |
| `BACKTEST_NEUTRAL_BAND_PCT` | `2.0` | 中性区间阈值（%），±2% 内视为震荡 |

### 自动运行

回测在每日分析流程完成后自动触发（非阻塞，失败不影响通知推送）。也可通过 API 手动触发。

### 评估指标

| 指标 | 说明 |
|------|------|
| `direction_accuracy_pct` | 方向预测准确率（预期方向与实际一致） |
| `win_rate_pct` | 胜率（胜 / (胜+负)，不含中性） |
| `avg_stock_return_pct` | 平均股票收益率 |
| `avg_simulated_return_pct` | 平均模拟执行收益率（含止盈止损退出） |
| `stop_loss_trigger_rate` | 止损触发率（仅统计配置了止损的记录） |
| `take_profit_trigger_rate` | 止盈触发率（仅统计配置了止盈的记录） |

---

## 本地 WebUI 管理界面

WebUI 与 FastAPI API 服务共用同一服务进程，启动后可在浏览器中完成配置管理、手动分析、任务进度查看、历史报告、回测、持仓管理和智能导入等操作。认证、云服务器访问和 API 调用细节见下方说明。

### FastAPI API 服务

FastAPI 提供 RESTful API 服务，支持配置管理和触发分析。

### 启动方式

| 命令 | 说明 |
|------|------|
| `./start_all.sh` | 本地开发一键启动 Neo4j 与 FastAPI 后端，默认 Neo4j `7687`/`7474`、后端 `8000`；后端同时提供 Web 页面与 API，启动前会自动检查并构建前端静态产物；如需跳过 Neo4j，可设置 `START_NEO4J=false`；如需 Vite 热更新，可设置 `START_WEB=true` 额外启动 `5173` |
| `./stop_all.sh` | 停止 `start_all.sh` 启动的本地后端、前端与 Neo4j 容器；如需保留 Neo4j 运行，可设置 `STOP_NEO4J=false` |
| `python main.py --serve` | 启动 API 服务 + 执行一次完整分析 |
| `python main.py --serve-only` | 仅启动 API 服务，手动触发分析 |

### 功能特性

- 📝 **配置管理** - 查看/修改自选股列表
- 📈 **回测验证** - 评估历史分析准确率，查询方向胜率与模拟收益
- 🔗 **API 文档** - 访问 `/docs` 查看 Swagger UI

### API 接口

| 接口 | 方法 | 说明 |
|------|------|------|
| `/api/v1/usage/summary?period=today|month|all` | GET | 按调用类型与模型维度汇总 LLM 调用次数和 Token 用量 |
| `/api/v1/backtest/run` | POST | 触发回测 |
| `/api/v1/backtest/results` | GET | 查询回测结果（分页） |
| `/api/v1/backtest/performance` | GET | 获取整体回测表现 |
| `/api/v1/backtest/performance/{code}` | GET | 获取单股回测表现 |
| `/api/v1/stocks/extract-from-image` | POST | 从图片提取股票代码（multipart，超时 60s） |
| `/api/v1/stocks/parse-import` | POST | 解析 CSV/Excel/剪贴板（multipart file 或 JSON `{"text":"..."}`，文件≤2MB，文本≤100KB） |
| `/api/health` | GET | 健康检查 |
| `/docs` | GET | API Swagger 文档 |

> 说明：Web 首页与问股页面已移除，因此 `/api/v1/analysis/*`、`/api/v1/history/*`、`/api/v1/agent/chat*` 和 `/api/v1/agent/skills` 接口不再提供。股票分析与报告生成仍可通过 CLI、定时任务或 Bot 使用；Agent 链路仍可通过 `POST /api/v1/agent/trace/run` 和 `POST /api/v1/agent/trace/stream` 触发。

**调用示例**：
```bash
# 健康检查
curl http://127.0.0.1:8000/api/health

# 查询今日 LLM 用量
curl "http://127.0.0.1:8000/api/v1/usage/summary?period=today"

# 触发回测（全部股票）
curl -X POST http://127.0.0.1:8000/api/v1/backtest/run \
  -H 'Content-Type: application/json' \
  -d '{"force": false}'

# 触发回测（指定股票）
curl -X POST http://127.0.0.1:8000/api/v1/backtest/run \
  -H 'Content-Type: application/json' \
  -d '{"code": "600519", "force": false}'

# 查询整体回测表现
curl http://127.0.0.1:8000/api/v1/backtest/performance

# 查询单股回测表现
curl http://127.0.0.1:8000/api/v1/backtest/performance/600519

# 分页查询回测结果
curl "http://127.0.0.1:8000/api/v1/backtest/results?page=1&limit=20"
```

### 自定义配置

修改默认端口或允许局域网访问：

```bash
python main.py --serve-only --host 0.0.0.0 --port 8888
```

### 支持的股票代码格式

| 类型 | 格式 | 示例 |
|------|------|------|
| A股 | 6位数字 | `600519`、`000001`、`300750` |
| 北交所 | 8/4/92 开头 6 位 | `920748`、`838163`、`430047` |
| 港股 | hk + 5位数字 | `hk00700`、`hk09988` |
| 美股 | 1-5 字母（可选 .X 后缀） | `AAPL`、`TSLA`、`BRK.B` |
| 美股指数 | SPX/DJI/IXIC 等 | `SPX`、`DJI`、`NASDAQ`、`VIX` |

### 注意事项

- 浏览器访问：`http://127.0.0.1:8000`（或您配置的端口）
- 在云服务器上部署后，不知道浏览器该输入什么地址？请看 [云服务器 Web 界面访问指南](deployment/deploy-webui-cloud.md)
- 分析完成后自动推送通知到配置的渠道
- 此功能在 GitHub Actions 环境中会自动禁用
- 另见 [openclaw Skill 集成指南](integrations/openclaw-skill-integration.md)

---

## 常见问题

### Q: 推送消息被截断？
A: 企业微信/飞书有消息长度限制，系统已自动分段发送。如需完整内容，可配置飞书云文档功能。

### Q: 数据获取失败？
A: AkShare 使用爬虫机制，可能被临时限流。系统已配置重试机制，一般等待几分钟后重试即可。

### Q: 如何添加自选股？
A: 修改 `STOCK_LIST` 环境变量，多个代码用逗号分隔。

### Q: GitHub Actions 没有执行？
A: 检查是否启用了 Actions，以及 cron 表达式是否正确（注意是 UTC 时间）。

---

更多问题请 [提交 Issue](https://github.com/MengFanjun020906/StockAnalyser/issues)

## Agent 工具数据缓存与持久化

- `get_daily_history` 会先尝试复用本地 `stock_daily` 日线缓存；缓存新鲜且至少覆盖报告默认的 30 条记录时，不再重复请求外部数据源。
- 当 Agent 请求的天数多于本地缓存记录数时，工具会返回实际可用记录，并通过 `partial_cache=true`、`requested_days`、`actual_records` 标明这是部分缓存命中。
- 缓存缺失或过期时，工具仍会按原逻辑从数据源获取日线数据；获取成功后会 best-effort 写回 `stock_daily`，保存失败不会阻断 Agent 回复。
- `search_stock_news` 按 7、14、30 天逐级扩展检索：结果必须在标题、摘要或链接中直接出现公司名或证券代码，行情、F10、公告目录等静态入口不算新闻；有可核验发布日期的相关新闻即返回，只有无日期候选时返回 `date_unverified/partial`，不会伪装成“0 条新闻”；各窗口原始数、无关过滤数、静态入口过滤数、过期过滤数与错误写入 `window_attempts`。已核验和日期待核验候选都会 best-effort 写入 `news_intel`，后者保持 `published_date=null`，不能作为近期消息强证据。`search_comprehensive_intel` 继续按自身维度口径持久化。
- `search_openinvest_news` 接入 `vendor/openInvest/services/news_sources` 的多源新闻适配，默认走 `yfinance.Ticker.news` 做 ticker 关联新闻补充；RSS / DDGS 为可选源，其中 DDGS 需要额外安装 `ddgs` 等依赖，缺依赖或单源失败会在 `source_chain` 中说明，不阻断工具返回。
- `get_realtime_quote` 不复用 `stock_daily` 作为实时行情缓存，也不会把盘中实时行情写入日线表；如需实时行情缓存，应单独设计实时行情存储。

## 持仓管理说明

### `/portfolio` 页面可做什么

- 查看全量持仓或切换到单个账户视角。
- 在 `fifo` / `avg` 两种成本法之间切换，查看快照 KPI、风险摘要和 Top Positions 集中度图表。
- 直接在 Web 页面新增账户，或录入交易、现金流水、公司行动等事件。
- 通过 CSV 导入持仓记录，支持先 `dry_run` 预览，再决定是否正式写入。
- 在事件列表中按账户、日期、方向、代码等条件筛选，并对单账户事件做删除修正。

### 相关接口

| 接口 | 方法 | 说明 |
|------|------|------|
| `/api/v1/portfolio/snapshot` | GET | 查询持仓快照 |
| `/api/v1/portfolio/risk` | GET | 查询风险摘要 |
| `/api/v1/portfolio/trades` | GET | 分页查询交易记录 |
| `/api/v1/portfolio/cash-ledger` | GET | 分页查询现金流水 |
| `/api/v1/portfolio/corporate-actions` | GET | 分页查询公司行动 |
| `/api/v1/portfolio/imports/csv/brokers` | GET | 查询内建 CSV 券商解析器 |
| `/api/v1/portfolio/fx/refresh` | POST | 手动刷新汇率缓存 |
| `/api/v1/portfolio/trades/{trade_id}` | DELETE | 删除交易记录 |
| `/api/v1/portfolio/cash-ledger/{entry_id}` | DELETE | 删除现金流水 |
| `/api/v1/portfolio/corporate-actions/{action_id}` | DELETE | 删除公司行动 |

> 查询类接口统一支持 `account_id`、`date_from`、`date_to`、`page`、`page_size` 等常见筛选参数；事件列表会返回统一的 `items`、`total`、`page`、`page_size` 结构。

### 使用行为说明

- CSV 导入内建 `huatai`、`citic`、`cmb` 解析器；若券商列表接口失败，Web 端会自动回退到这些内建选项。
- 导入流程会先把 CSV 解析成标准化记录，再逐条提交到持仓账本；遇到忙碌行会计入 `failed_count`，不会因为单行冲突让整批请求整体失败。
- 交易去重优先使用账户内唯一的 `trade_uid`，缺失时回退到基于日期、代码、方向、数量、价格、费用、税费、币种的确定性哈希。
- 卖出会先校验可用数量，超卖返回 `409 portfolio_oversell`；并发写入冲突时可能返回 `409 portfolio_busy`。
- 持仓快照的 `positions[]` 会返回 `price_source`、`price_date`、`price_stale`、`price_available` 等价格元信息；当天快照优先尝试实时价，实时价缺失时再回退本地历史收盘价，历史 `as_of` 快照不会拉取实时价，也不会再把成本价静默当作现价；缺价持仓会标记 `price_available=false` 并从市值与未实现盈亏汇总中排除。
- 汇率刷新会先尝试在线源；若在线获取失败，则回退到最近一次缓存并标记 `is_stale=true`，避免快照和风险页整体不可用。
- 当 `PORTFOLIO_FX_UPDATE_ENABLED=false` 时，手动刷新接口会明确返回“在线刷新已禁用”，页面不会误导为“当前没有可刷新的汇率对”。
- 风险摘要包含集中度、回撤、止损接近度等信息；`sector_concentration` 会优先尝试按板块归类，失败时降级到 `UNCLASSIFIED`，不会阻断风险结果返回。

### Agent 读取持仓

- Agent 可通过 `get_portfolio_snapshot` 获取面向账户的紧凑持仓摘要，默认包含精简风险块，适合控制 Token 开销。
- 可选参数包括 `account_id`、`cost_method`、`as_of`、`include_positions`、`include_risk`。
- 若风险块生成失败，快照仍会返回；若当前环境未启用持仓模块，工具会返回结构化 `not_supported`。
- 当 `AGENT_ANALYSIS_MODE=planning_execute` 且普通单股 Agent 分析运行时，后端会 best-effort 从 `PortfolioService.get_portfolio_snapshot()` 构造 `AgentUserContext`，把账户、持仓、成本、仓位和浮盈亏上下文注入 Planner；构造失败会回退到无账户上下文，不阻断分析。
- Agent 的 `get_realtime_quote` 会返回 `market_session`、`query_date`、`quote_trade_date`、`price_label`、`change_pct_label` 和 `freshness_note`。当查询日休市或非交易日时，报告必须把价格标注为“最新可用价（截至最近交易日）”，把涨跌幅标注为“最近交易日涨跌幅”，不得写成“今日涨跌幅”。

### Agent Trace 调试界面

金融研究在 `src/agent/research_catalog.py` 声明可用的只读工具组，由问题中的关键词选择，可同时启用多组。实际加载范围还受当前执行器限制。研究计划的 `capabilities` 记录分类，`report_quality.available_tools` 记录本轮可选工具，`report_quality.evidence` 记录各次调用状态及可识别来源。可选不代表已调用或已取得数据。新数据工具需先注册、加入对应组并运行 `tests/test_research_catalog.py`，不会因注册自动向研究开放。

自动模式下，指定股票的事实查询可以进入研究流程。仅因主题名称匹配到股票简称时，关联排名会清除推断出来的单一标的。供应商排名核对供货、合同与交付，送样或否认供货不能单独支持排名。涉及股权的问题才补查基金投向。行业排名按问题选用涨幅榜或跌幅榜，核对去重后的数量。

A 股回购、分红、解禁、质押、增减持、业绩预告与快报、两融、大宗交易及龙虎榜问题按记录类型核对返回的证券代码、日期和相关数值。多项独立记录可先并行查询，再补查缺项。龙虎榜的机构专用席位净额与全部席位合计分开。空结果无法证明事件未发生。多日两融按不同日期计数，不能保证交易日连续或数据源完整。

`report_quality.evidence_audit.steps` 表示证据覆盖范围。仅有 `issuer` 时只核对公司，具体指标依靠模型复核。无专项步骤时，知识讲解、情景推演和一般问答各自沿用原有检查。通过复核不保证每个数字都已独立复算。跨题型离线回归见 `tests/test_research_transfer.py`，模型与外部数据须另行验收。

未指定时间的概念成分或关联排名会按最新口径查询，模型补入的日期不会把查询限制到单一历史来源。明确指定交易日仍只查询当日成分。自动模式能将单个证券的公告原文核对、互动易回复和主营构成问题交给研究流程，显式模式和交易意图优先。纯假设算例不主动检索现实行情，涉及实际报告或最新数据时仍保留外部工具。

研究问答会区分一般规则辨析和指定公司事件核实。未指定公司、时点或来源要求的概念解释可以直接作答。要求引用或给出处时保留检索。已实施现金分红需核对实施状态和不晚于研究日的派息日，另按问题核对税前金额和登记日。

指定 A 股公司、单一年度或累计报告期及支持的科目时，复核会保留利润表、资产负债表及现金流量表各至多 8 行，按证券代码、报告期和披露日期核对。相同金额重复出现只计一次，金额冲突、期间不符或科目缺失会留下核对缺口。文字复核失败但数据齐全时可按元计算后给出亿元对照表。范围字段缺失时无法据此确定合并或母公司口径。供货排名按产品型号和供货阶段核查，有供应商身份但缺少批量交付证据时保留公司原话及出处，停止给出完整排名。专项回归在 `tests/test_research_acceptance.py`。

区间统计支持单股最近 1 至 240 个交易日，以及按名称指定上证指数、深证成指、创业板指、科创50、上证50、沪深300之一的本周、上周、本月、上月。指数按北京时间 15 点划定已收盘日期，核对交易日历和上一交易日基准点位，缺失时不以同号股票代替。个股按返回的相邻有效日线计算，未额外验证停牌和交易日历。多股比较需返回相同日期序列，不单独展示其中一只的走势图。

最大回撤按基准日至区间末的收盘高点到后续低点计算，报告显示下跌幅度，不反映盘中波动。日波动率采用每日简单收益率的样本标准差，年化按 252 个交易日折算。少于两次收益观测时不报告波动率。纯数值问题可由程序直接生成结果，包含解释或其他子问题时保留模型复核。

区间图按原问题的代码和天数选取。简单的单股累计涨幅与上涨天数题可以直接复算收盘数据，此时 `report_quality.recomputed` 为真，区别于模型复核。行业排名合并层级后缀不同但涨幅、市值、涨跌家数及领涨股均一致的重复样本。核对公告时先比较同一文件的多次命中再选摘录。补查预算只剩两步时，优先用已有材料修订，并留一步复核。

复杂研究问题在步数充足时按 `execution_plan` 分阶段取证，每轮只开放当前阶段的工具。关联排名先核查事件与候选范围，用本次取得的概念名单与报道交叉查找公司，再查披露日期、正文或回复。未匹配时优先补搜，名单顺序不代表关联程度。行业归因先取当日榜单，再查相关消息。盈利与主营联合对比先找共同报告期，再补查缺失的公司。各阶段共用最多六轮模型调用，预留复核机会。`evidence_audit.stages` 记录阶段、可用工具和上一步的观察结果。

涉及上市或持股的当前概念排名会从带日期的报道中匹配本地唯一证券简称，也查找未列入概念名单的公司。公告目录按报道前 40 天到后 7 天查询，截止日不超过研究日。符合条件时每轮最多补两家公司目录，在倒数第二次取证时最多补一份澄清或异动公告，最后一次取证按目录补查至多五家公司的正文。补查沿用本轮时间和模型预算。阶段记录中的 `supplemented` 列出程序补查的证券代码。

最后一次取证可在并行批次中补查最多两家深市公司的基金回复。互动易关键词未命中时，系统会补查最新回复首屏，再按代码、日期和正文复核详情。只有与同一公司公告中的基金匹配，且回复明确说明已完成实缴及金额时，才在表中补充实缴信息。实缴不能证明基金的最终投向。

研究记录重新打开时保留未核实状态。回答中的外部来源在新标签页打开，窄屏下公告核对表按公司纵向排列。研究过程展示每项取证的覆盖情况，复核记录默认折叠。旧报告缺少核查明细时仍显示原计划。

上市关联排名会区分投资披露、否定表述和只提及基金的证据。技术适配、基金备案和媒体报道均不能单独支撑该排名。只有同一份公告明确界定唯一标的、并披露公司穿透比例时，系统才会跨页提取该比例。材料不足时按证据类型列出公司、缺口和公告页码，保留不完整状态，跳过已舍弃排名的模型复核。核对表可在 `evidence_audit.investment_rows` 回读。公告只反映披露日信息，未自动核查后续所有股权变化。

行业归因未通过复核时，可保留快照前提到领涨股的当日电报，单独标注证据边界。关联查证会过滤常见的媒体署名与股吧后缀，检索资料按标题去重。行业复核使用结构化的榜单和电报摘要。两家公司按代码询问相差多少个百分点时，财务核对表按提问顺序用原始值相减，缺失值不作零处理。

研究计划中的 `evidence_plan` 按问题列出取证要求。报告质量中的 `evidence_audit` 保留每项覆盖情况、待补公司代码、可能有分歧的来源和停止原因。系统对涉及实际关联的 A 股公司排名逐行核对六位代码与带日期的公告正文或公司回复。询问上市事件时还要检查是否检索到带日期的相关报道，报道中的传闻不等于上市获确认。主营对比核对报告期和分类，区间统计核对交易日数量。缺证时沿用本轮已有资料，最多补查一次。

针对同一代码的持股、合作或订单表述，若不同出处出现相反措辞且至少一方为公告或公司答复，系统会停止补查，隐藏草稿，列出日期和出处并标记回答不完整。该规则用于提示潜在分歧，无法完全区分交易对象、历史变化和复杂否定。通过覆盖检查仅说明查到了相应资料，具体关系仍须结合原文判断。

金融研究中可用以下公司资料工具。明确选股或单股分析沿用原流程。含单个证券代码的核查问题可手动选「金融研究」。

- `research_disclosure` 按证券代码、披露日和关键词查询巨潮公告，先查已有公告目录，再尝试备用目录。只下载匹配日期和证券的巨潮 PDF，复核首页代码。单次最多两份，每份不超过 12 MiB、读取前 100 页、摘录至多三段。报告保留页码链接，否定词提示需复核，不能据此自动判定关系。若独立复核未通过且有否定提示，只展示原文。扫描件无文字时不做图像识别。Docker 运行阶段安装 `poppler-utils`，本机需在 PATH 中提供 `pdftotext`，缺失时仍可查询目录。
- `research_company_reply` 查询深市互动易首页，最多核对两条带公司代码和回复时间的详情。只返回公司回复，不返回提问者信息。关键词可能仅出现在问题中，查无回复不能证明关系不存在。
- `research_segments` 查询沪深 A 股指定报告期单一产品、地区或行业分类的主营收入。优先使用 [Tushare 主营业务构成](https://tushare.pro/document/2?doc_id=81)，缺失时查询东财同口径数据。单次最多 30 项，不合并两处数据，不把分部收入视为单一客户收入。

A 股主题查询可用 `research_theme_members` 按准确名称定位成分。传入交易日仅查东财该日名单。未传日期时查询北京时间当日东财与同花顺最新快照，分别记录来源，优先列出两边均收录的代码，随后按证券代码排序。翻页使用 `next_offset`，每页最多 50 条。同一轮复用名单和失败状态，下一轮重新查询。缺少来源、返回数量不一致或触及东财单次上限时标记部分数据。主题标签仅用作查证线索，不说明股权、订单或受益程度。

询问当天的行业涨跌排名时，金融研究按北京时间核对日期，在同一来源返回的行业样本内按涨跌幅排序。盘中或休市时可能尚无当日数据，此时只说明缺口，不用上一交易日或人气榜代替。区间统计拒绝超限天数和冲突收盘价。财务对比优先按可核对的共同报告期展示，链接无法核实时会移除链接并标记缺口。

「自动识别」可将开放问题交给「金融研究」，也可手动指定。同步和流式请求均支持 `report_intent=qa`，使用默认的 `planning_execute` 模式。明确指定选股或单股任务仍走原流程。打开旧报告后编辑问题会重新自动识别，手动选择的模式优先。

知识解释可以直接回答。其他研究在可用工具内查询行情、板块、财务、公告或公开资料，并对照问题复核，最多补查一次。每轮研究至多使用 6 个模型步骤，也受现有步数与超时配置限制。仅在问题涉及账户且已启用持仓上下文时使用所选范围的持仓；带持仓数据的研究不启用公开搜索。金融研究跳过交易评分、入场计划和信号写入。

「回答」显示正文。「研究过程」显示核对要求、工具返回和缺口。`report_quality.status=incomplete` 表示研究不完整，部分内容可用时仍可能返回 `success=true`。检索资料供核验，不代表每条推断都已证实。区间统计按 1 至 240 个相邻有效收盘价区间计算，展示数据实际起止日。跨年度事件研究需要额外的样本和交易日证据。

打开历史记录时，页面优先获取结论、评分、风控与完整报告。首次打开「链路」或「可观测」时，再按本轮记录编号读取事件、工具明细和选股过程。读取失败可在原页重试，无需重新分析。会话和单轮查询接口可传 `overview=true` 使用这一模式，默认仍返回完整数据。

单股报告接口保留原有的初稿质量字段，另用 `report_quality.review_status` 表示独立评审内容齐全（`complete`）、部分缺失（`partial`）或未完成（`failed`）。`review_missing` 列出正文未呈现的项目。此检查只确认内容覆盖，不证明数据准确或投资判断正确。主方和反方遇到截断分别最多重试一次。复查情景允许引用正文已有的量价小数，不能包含下单指令。

主报告完整度与独立评审分别判断。反方输出截断时自动精简重试一次，仍失败则不调用裁判。主方已生成且引用有效证据的经营分析会注明未经完整复核，历史报告不补造裁决或未来情景。

单股中文研究会核对主营、预期与经营兑现情况。主方补充的经营分析需要引用本轮成功的基本面或消息证据。裁判可写明核心争议和走势修复、分歧延续、走势恶化时的验证条件。未提供的内容不追溯生成。正文遇到可识别的市盈率正负冲突、缺少正式记录的评分或不足十个有效样本的频率估计时，在「数据核对」提示限制。十个样本只是显示下限，不表示结论可靠。

有价格计划的单股报告可查看截至基准日的蜡烛图和成交量，切换日线或周线并显示场景区间。周线按自然周汇总。图下的量价比较始终以报告日为准。登录后通过 `GET /api/v1/agent/trace/runs/{run_id}/chart` 读取有权访问的记录，仅使用本地历史行情。缓存与计划价格不一致时退回场景留存的短期行情，无法匹配则不画图。区间失效后不再标注。

中文研究报告按问题组织内容。入场分析解释时机和失效条件，持仓复盘说明成本、仓位和调整条件，选股报告对比候选并保留独立附录。评审成功后，正文说明双方分歧、裁决依据及复查条件。价格计划单独给出执行状态，观察区间不会触发买入。评审失败时不会补造双方观点。

同步请求、流式完成事件、历史报告和新生成的 `final.md` 使用同一展示逻辑。若正文经过整理，`report_source.md` 另存整理前的完整内容，用于复核和重建历史展示。已有归档不会因阅读被改写。交易权限、评分和信号仍由原始结构化数据决定。

- Web 侧边栏的“链路”页面面向开发者排查 Agent 执行链路，调用 `POST /api/v1/agent/trace/run` 执行调试请求；页面支持在同一个 session 内连续追问，也可以点击「新建会话」开启独立对话。
- 页面运行按钮默认走 `POST /api/v1/agent/trace/stream` SSE：上下文、Planner、thinking、工具开始、工具完成、最终完成/失败会实时追加到页面，避免长时间运行时前端黑箱等待。
- 页面支持选择持仓账户、报告意图、风险偏好、持有周期、单票上限、总权益仓位上限、最大回撤、默认止损和用户画像备注；顶部 `Context In Use` 会直接展示本次注入的账户、目标持仓、成本、仓位、浮盈亏和画像摘要，避免只能翻 JSON 判断是否用到了真实持仓。
- 修改历史问题时，如果正文中唯一明确的股票代码与配置中的旧代码不同，页面会省略旧代码并使用问题中的标的；直接 API 请求仍携带冲突代码时，普通和流式接口均在取数前返回 `422 / trace_target_conflict`。代码别名会先标准化，多标的比较不按单股冲突处理。
- 已保存的 Trace 若问题标的与原配置/上下文标的不一致，读取时将报告标为 `target_mismatch`，隔离错误价格、评分、风控和裁决，原始 artifact 保留。此类 Trace 不允许续跑复用旧证据（`409 / resume_trace_target_conflict`），需按正确标的重新运行。
- 页面会把最近 30 次 Trace 的轻量摘要保存在当前浏览器的 localStorage，并通过 `GET /api/v1/agent/trace/threads` 按 session 聚合展示历史会话；同一会话内的多轮运行可在驾驶舱顶部切换查看，也可点击「继续」或「继续此 Trace」在同一 session 内追加一轮。每轮结束会写入规则抽取的 `session_memory.json`（上一轮问题、关键事实卡片、结论和风险门），下一轮开始时自动注入上下文，但要求重新取证，不直接照搬旧结论。`GET /api/v1/agent/trace/runs/{run_id}` 可按单轮 artifact 回看完整记录；`DELETE /api/v1/agent/trace/runs/{run_id}` 会永久删除该轮 artifact 目录（写 `trace.run.delete` 审计，非法 run_id 返回 400，非本人记录返回 404）。后端仍会清理 `trace-*` 临时会话消息，避免污染正常会话历史。
- 左侧「历史」栏可以折叠成 56px 窄条（只保留展开按钮和记录条数），折叠后主区域变宽，便于整屏观察链路、评分和报告；折叠状态写入 localStorage 的 `dsa.agentTrace.historyCollapsed.v1`，刷新后保留。窄屏下折叠等同于收起历史列表，仍保留「新建分析」入口。
- 每次 Trace 同时会在后端写入本地调试产物目录 `data/agent_traces/<timestamp>-<session_id>/`，包含 `request.json`、`context.json`、`planner.json`、`events.ndjson`、`tool_calls.json`、`evidence_ledger.json`、`report_quality.json`、`debate.json`、`composite_verdict.json`、`risk_gate.json`、`session_memory.json`、`final.md`、`todo.md` 和 `summary.json`；当 `watchlist_scan` 使用阶段化选股流水线时，还会写入 `stock_selection.json`、`selection_context.json`、`final_report.json` 以及各阶段 JSON 产物，便于复盘候选发现、初筛、深度分析、组合配置、反方审查和 Judge 裁决。选股链路还会落盘 `candidate_evidence.json` 和 `candidate_evidence.md`，按策略、消息、资金、基本面四类各最多 2 只候选保存统一证据包，供后续规划和排障复用；候选级取证并行执行，若同一股票在多个维度重复出现，则以前序维度为准跳过重复项并继续向后补位。页面状态栏会展示本次 `Artifact` 路径。该目录在 `/data/` 下，默认不会提交到 Git。
- planning prompt 包含独立的 `Execute Protocol`：要求执行器把工具结果落入 Evidence Ledger，记录失败降级、停止条件和最终输出审计门槛；`planner.json` 和 `todo.md` 会记录主/辅维度、初始假设、工具预期结果、下游使用方式、失败降级、停止条件和 replan 策略，`todo.md` 初始写入计划，执行结束后会补充工具成功/失败、参数、结果预览和 Execute 复核状态。
- planning_execute 工具证据形成后会进入对抗式 Debate：主观点 Agent、强制反方 Agent 和 Judge Agent 共用同一份 Evidence Bundle；Judge 使用关闭推理的紧凑结构化协议，只接收四维证据摘要、真实工具引用和数学场景，必须分别输出技术、资金、基本面和消息面对价格计划的绝对结论。四维意见只允许保持或降低执行权限，不能修改数学价格。Trace 记录 Judge 的结束原因、正文字符数、推理字符数和 completion tokens，避免“消耗 token 但无正文”被误报为普通 JSON 解析失败。
- 单股主报告在进入 Debate 前执行完整度校验，检查最小信息量、Markdown 结构、交易计划、策略 4/缠论评分和风险缺失。首次输出不完整时只重试一次；重试仍失败则生成明确标注的确定性降级报告并写入 `report_quality.json`，但数学价格计划和 Debate 仍继续执行，避免报告表现层故障切断决策层。Judge 收到数学场景时必须覆盖技术面、资金面、基本面和消息面的结构化 `plan_verdict`；Primary、Opposing 或 Judge 的 JSON 为空、截断或无法严格解析时，Debate 标记失败且不追加到最终报告，页面直接展示失败原因。
- 修复前的历史 Trace 若已保存完整评分 snapshot 但缺少临时分或正式化原因码，API 读取时按确定性评分器补充 `provisional_score`、临时分项、`formalization_reason_codes` 和非阻断的 `quality_warning_codes`，并标记 `read_time_enrichment.persisted = false`；磁盘 artifact、正式分数、信号等级和 Risk Gate 均不改变。若旧 `debate.json` 同时记录了解析错误和 `success=true`，读取时会将 Debate 只读隔离为失败、恢复原始主报告并显示“历史报告需重跑”，不再把保守 fallback 伪装成有效 Judge 裁决。
- 已成功保存结构化 Judge 裁决的 Trace 在读取时会按当前中文模板重新渲染 Debate 附录，使其直接展示“支持执行、证据混合、反对执行、硬否决”等绝对价格计划结论；该刷新只改变 HTTP 展示文本，不重调模型、不修改判决或落盘 artifact。
- Trace 的“确定性评分”会逐项展示 Strategy4 的阈值、当前值以及通过、未通过或数据缺失原因；缠论部分会说明每个已触发信号是计入买入分、因周线未收盘暂不计分，还是仅作为卖出/退出风险提示，避免只看到 `0` 分却无法判断原因。
- 单股 Trace 还会按技术面、资金面、消息面、基本面展示证据覆盖：列出实际调用的工具、可用/部分可用状态和缺口。报告修复器与 Debate 使用同一份按维度均衡的证据选择；历史报告若把已有工具结果写成“完全缺失”，页面会标记为证据不一致并建议重跑，不会回写旧 artifact。
- 开发调试模式下，`Debate Judge` 还会展示同一 session 内的原始主报告输出、Primary/Opposing/Judge 原始 JSON 输出和最终合并输出；这些内容用于调试模型可见输出，不展示隐藏思维链。
- 默认调试 Prompt 使用真实用户问题示例，例如“我持有 600519，帮我分析未来走势，适合继续拿长线吗？”，而不是面向开发者的内部链路描述。
- 页面把 Planner 压缩为 `Execution Thesis` 摘要，把事件流压缩为可点击的 `Evidence Timeline`，点击任一事件可查看完整载荷；最终输出使用大尺寸 Markdown 渲染窗口，适合阅读完整报告。
- 出于安全与可解释性边界，页面展示的是可验证的 plan/execute 事实、工具证据和输出依据，不展示模型隐藏思维链。
- 已持仓 `position_review` 输出必须包含 1-3 个月与 6-12 个月的上行/下行情景、可复盘价格或条件、分层持仓策略、加仓/减仓/止损条件和复查节奏。
- 未持仓 `entry_analysis` 输出采用可见 Planning -> Execute -> 入场决策格式，必须包含计划摘要、证据摘要、入场决策表格、理想/次优入场区间、禁止追高线、首仓比例、加仓条件、止损位、目标位、淘汰条件和复查触发。

### Agent 后验复盘界面

同时启用 `BACKTEST_ENABLED` 和 `NEWS_SIGNAL_OUTCOME_SETTLEMENT_ENABLED` 后，收盘例程会从存档补算消息事件，单独记录 `news` 任务。只使用本地日线、复权因子和中证全指缓存。运行 `python scripts/analyze_news_outcomes.py` 查看已到期的公司信号统计。入池前提及不代表当时采纳。详见[消息复盘口径](architecture/news-event-foundation.md)。

在 `python main.py --schedule` 或 Docker 的 `analyzer` 服务中启用 `BACKTEST_ENABLED` 后，无需打开网页。后台启动时检查一次，此后每 30 分钟检查一次。按北京时间 15:30 和上交所交易日历确定最近应完成的交易日，主库当日日线达到全市场同步门槛后运行。周末、节假日和重启时会检查最近一场交易，已成功的项目不会重复计算。

- 全部历史报告按 7、30 个交易日重新评估。每日选股模式还会补算已到期的历史分析，按原有冷却期、窗口和每批 200 条的规则执行。
- 网页单股分析若未生成选股格式的报告，复盘读取归档的风控允许动作。仅纳入已完成、质量合格或修复通过、标的一致且动作可识别的入场、持仓和风险分析。问答和降级正文不推测交易方向。
- 候选池扫描最近 200 个有快照的日期，只补当天最新快照中未成功评估的股票。下一交易日缺指数行情时按需同步中证全指缓存，缺行情时保留待补状态，不借用更晚的交易日。
- 入场回测使用已有沪深 5 分钟行情，按需通过 Baostock 补到已收盘的交易日。分钟线同步超时或数据不全时仍用现有行情更新回测，补齐后刷新。页面上的重建、同步按钮保留。
- 任务进度记录在 `data/agent_reviews/automatic_reviews.json`。异常后依次间隔 30、60、120 分钟重试，此后最多间隔 6 小时。可在定时任务日志中过滤 `[AutoReview]` 查看各项状态。复盘服务不调用模型、不推送消息，不修改交易决策或模拟仓位。若当日日线尚未到齐，后台可以继续处理上一交易日已登记的未完成任务。分钟行情源不支持北交所（含 920 代码），这类标的计入跳过数量。

- Web 侧边栏「研究 → 后验复盘」（`/agent-verdict-reviews`）面向复盘场景，回答“Agent 过去的判断事后看对不对”，与信号预览的「影子评估」不是同一套数据：前者扫描历史 Agent Trace 与本地 `StockDaily`，后者评估信号触发后的表现，两者样本来源、标签口径和统计方式都不同，不能混算。
- 页面数据来自 `data/agent_reviews/verdict_review.jsonl`，由上述任务自动更新。也可运行 `scripts/build_agent_verdict_reviews.py` 或使用页面上的「重建样本」。裁决复盘只读取本地报告和日线。
- 每条样本按落盘的决策方向在 7 / 30 个交易日后回看，标签为 `hit`（命中）、`missed_up`（错过上涨）、`avoided_down`（避开下跌）、`wrong_direction`（方向错误）、`no_edge`（无明显优势）、`neutral_ok`（中性）或 `insufficient_data`（数据不足）。
- 页面支持按链路（选股 / 单股）、标签和股票代码筛选；顶部展示样本数、完成率、平均后验收益和链路覆盖，并单独列出窗口状态（已完成 / 待评估 / 数据不足 / 评估异常）。
- 收益口径：平均后验收益**只统计窗口已完成的样本**，收益优先取 30 日、其次 7 日；`pending` 和 `insufficient_data` 只计入样本数，不参与均值，避免未来行情不足时把未成熟样本算成收益。
- 复盘结果保持离线只读，不注入 Agent prompt、Judge、候选权重或 Risk Gate，也不会反写线上决策。
- 历史拼写别名 `/agent-verdict-reviewsz` 永久重定向到正式页面 `/agent-verdict-reviews`。
