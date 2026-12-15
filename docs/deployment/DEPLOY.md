# 🚀 部署指南

本文档介绍如何将 StockAnalyser部署到服务器。

## 📋 部署方案对比

| 方案 | 优点 | 缺点 | 推荐场景 |
|------|------|------|----------|
| **Docker Compose** ⭐ | 一键部署、环境隔离、易迁移、易升级 | 需要安装 Docker | **推荐**：大多数场景 |
| **直接部署** | 简单直接、无额外依赖 | 环境依赖、迁移麻烦 | 临时测试 |
| **Systemd 服务** | 系统级管理、开机自启 | 配置繁琐 | 长期稳定运行 |
| **Supervisor** | 进程管理、自动重启 | 需要额外安装 | 多进程管理 |

**结论：推荐使用 Docker Compose，迁移最快最方便！**

---

## 🐳 方案一：Docker Compose 部署（推荐）

### 1. 安装 Docker

```bash
# Ubuntu/Debian
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER

# CentOS
sudo yum install -y docker docker-compose
sudo systemctl start docker
sudo systemctl enable docker
```

### 2. 准备配置文件

```bash
# 克隆代码（或上传代码到服务器）
git clone <your-repo-url> /opt/stock-analyzer
cd /opt/stock-analyzer

# 复制并编辑配置文件
cp .env.example .env
vim .env  # 填入真实的 API Key 等配置
```

### 3. 一键启动

```bash
# 初始化第三方子模块（Sequoia-X / alphasift / graphiti）
git submodule update --init --recursive

# 构建并启动（定时分析 + 消息哨兵 + Web 界面服务）
docker compose --env-file .env -f ./docker/docker-compose.yml up -d

# 如启用 Graphiti：Neo4j 必启；embedding 二选一
docker compose --env-file .env -f ./docker/docker-compose.yml --profile graphiti up -d neo4j

# 方案 A（推荐，4G 机器）：远程 embedding，不启动 Ollama
# .env 配置 GRAPHITI_EMBEDDING_MODEL=openai/embedding-3
#          GRAPHITI_EMBEDDING_BASE_URL=https://open.bigmodel.cn/api/paas/v4
#          GRAPHITI_EMBEDDING_API_BASE_URL=https://open.bigmodel.cn/api/paas/v4   # 容器内实际使用值
#          GRAPHITI_EMBEDDING_API_KEY=<GLM_KEY>

# 方案 B（8G+ 机器）：本地 Ollama embedding
docker compose --env-file .env -f ./docker/docker-compose.yml --profile graphiti up -d ollama
docker exec stock-graphiti-ollama ollama pull mxbai-embed-large

# 查看日志
docker compose --env-file .env -f ./docker/docker-compose.yml logs -f

# 查看运行状态
docker compose --env-file .env -f ./docker/docker-compose.yml ps
```

`analyzer` 负责每日分析与后台任务；`sentinel` 是独立消息哨兵进程（compose 已给
analyzer 设置 `NEWS_EVENT_SENTINEL_ENABLED=false`，避免重复推送；哨兵进程本身是否
运行由 `sentinel` 服务启停控制，不读取该开关）；`server` 只提供 Web/API。

#### 3.1 访问安全（必读）

compose 默认把 API、Neo4j、Ollama、PostgreSQL 的宿主机端口全部绑定在 `127.0.0.1`，
不会直接暴露公网。正确访问方式是「反向代理 + 登录认证」：

```text
浏览器 → Caddy/Nginx (443, 自动 HTTPS) → 127.0.0.1:8000
```

`.env` 至少确认：

```bash
# 启用 Web 登录（首次访问时在页面初始化管理员账号，密码至少 10 位）
ADMIN_AUTH_ENABLED=true
# 用户 API Key 的 Fernet 加密密钥，必须固定保存；轮换会导致已保存的用户 Key 无法解密
# 生成: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
APP_SECRET_KEY=替换为生成的密钥
# 允许受邀用户自助注册（默认 false；用户级 API Key 与报告隔离已上线，可按需开启）
ALLOW_REGISTRATION=false
# 单用户并发与每日分析配额（超限返回 429）
USER_ANALYSIS_CONCURRENCY=2
USER_DAILY_ANALYSIS_LIMIT=50
# 管理员未配置自己的模型 Key 时是否回退全局 Key；false 表示管理员也必须自助配置
ADMIN_ALLOW_GLOBAL_KEY_FALLBACK=true
CORS_ALLOW_ALL=false
CORS_ORIGINS=https://你的域名
# 单层可信反代下识别真实客户端 IP（登录限流需要）
TRUST_X_FORWARDED_FOR=true
# 服务器上推荐关闭“启动即分析”，避免重启触发全量任务
SCHEDULE_RUN_IMMEDIATELY=false
# 定时任务也走 Agent 链路（含确定性价格计划）
AGENT_MODE=true
# 每日自动选股（开启后定时任务改为运行 Agent 选股流水线并推送飞书；
# 关闭时继续分析 STOCK_LIST 固定自选股）
AGENT_DAILY_SELECTION_ENABLED=true
AGENT_DAILY_SELECTION_NOTIFY=true
# 影子账本：两本各 10 万初始资金，消费选股/单股分析产物，不碰真实持仓
AGENT_PAPER_TRADING_ENABLED=true
```

多用户模式（登录页支持用户名 + 邀请码注册）：

- 管理员首次访问设置 `admin` 密码；旧版 `.admin_password_hash` 会自动迁移为 `app_users` 中的 admin，原密码继续有效。
- 每个用户在「设置 → AI 模型」页的「我的模型配置」里填写自己的模型与 API Key；普通用户未配置时分析请求返回 403，不会消耗服务端全局 Key。
- 行情、新闻、候选池等公共数据仍共享；分析记录（Trace/报告）按用户隔离，管理员可查看全部。
- 邀请码为一次性、默认 24 小时过期，仅保存 SHA-256 摘要，明文只在签发响应里出现一次。
- 页面「设置 → 系统」中的「用户与邀请码」卡片可管理账号并签发邀请码（管理员可见），也可用 curl：

```bash
curl -c cookies.txt -X POST https://stock.example.com/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"你的密码"}'

curl -b cookies.txt -X POST https://stock.example.com/api/v1/admin/invites \
  -H 'Content-Type: application/json' \
  -d '{"note":"friend","ttlHours":24}'
```

- 用户、邀请码与审计接口：`GET /api/v1/admin/users`、`POST /api/v1/admin/users/{id}/active`、`GET/POST /api/v1/admin/invites`、`DELETE /api/v1/admin/invites/{id}`。
- 用户自助模型配置：`GET/PUT/DELETE /api/v1/user/model-settings`，Key 只写不读，响应仅返回末 4 位掩码。
- 退出登录、禁用账号、修改密码都会递增该用户的 `session_epoch`，已签发会话立即失效。

Caddy 最小配置（域名解析到服务器后自动签发/续期证书）：

```caddyfile
stock.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

调试阶段如果暂时没有域名，用 SSH 隧道访问，不要对公网开放 8000：

```bash
ssh -L 8000:127.0.0.1:8000 user@服务器IP
# 本机浏览器打开 http://127.0.0.1:8000
```

只有在本机联调、且确认防火墙只允许可信来源时，才临时设置
`API_BIND_HOST=0.0.0.0`。

#### 3.2 第三方能力目录与数据迁移

镜像内只包含业务代码和 graphiti 包；以下本机能力通过 compose 只读/读写挂载复用，
部署时必须存在，否则相关能力会静默降级：

| 目录 | 容器内路径 | 用途 | 来源 / 挂载方式 |
|---|---|---|---|
| `vendor/Sequoia-X` | `/app/vendor/Sequoia-X` | 候选池行情库 `data/sequoia_v2.db`、策略脚本 | git 子模块；读写（日更会写入） |
| `vendor/alphasift` | `/app/vendor/alphasift` | AlphaSift YAML 策略目录 | git 子模块；只读 |
| `vendor/Kronos` | `/app/vendor/Kronos` | Kronos 模型代码（需额外 torch，4G 机器不建议开启） | 非子模块，需从本机 rsync 上传；只读 |
| `vendor/openInvest` | `/app/vendor/openInvest` | ticker 关联新闻适配器 | 非子模块且被 .gitignore 排除，需从本机 rsync 上传；只读 |

`git submodule update --init --recursive` 只能拉取 Sequoia-X / alphasift / graphiti。
Kronos 和 openInvest 需要单独上传；缺失时对应能力会降级（Kronos 关闭、新闻回退
yfinance），不会导致服务启动失败。部署后用下面的命令确认目录非空：

```bash
ls vendor/Sequoia-X/data/sequoia_v2.db vendor/alphasift/alphasift/strategies
ls vendor/Kronos vendor/openInvest
```

迁移本机数据时至少包含：

```bash
data/stock_analysis.db            # 主库（行情、新闻、候选池、决策记录）
data/adj_factors.db               # 复权因子
data/fundamental_candidates.db    # 基本面候选快照
data/agent_candidate_pool.db      # 候选池运行记录（若启用独立路径）
data/paper_trading/a.db           # 影子账本 A
data/paper_trading/b.db           # 影子账本 B
vendor/Sequoia-X/data/sequoia_v2.db
reports/                          # 历史报告（可选）
```

Neo4j 图数据不建议跨 embedding 模型迁移：服务器上直接用 SQLite 中的新闻卡片重建，
确定性边可重放，只有 LLM 抽取的 episode 需要重新入图。

全市场日线、复权因子、财务快照和新闻维护不在 `--schedule` 内，建议宿主机 cron
在每个交易日收盘后执行，并为上游留出发布时间（当日日线通常 17:00-18:00 才可用）：

```bash
# crontab -e
# 数据维护 18:00，备份 19:00；每日选股时间由 .env 的 SCHEDULE_TIME 控制，建议次日 08:00
0 18 * * 1-5 cd /opt/stockanalyser && docker exec stock-analyzer bash /app/scripts/daily_run.sh >> logs/daily_run.log 2>&1
0 19 * * 1-5 cd /opt/stockanalyser && bash scripts/backup_data.sh >> logs/backup.log 2>&1
```

`logs/` 目录必须对执行 cron 的用户可写，否则重定向失败会导致命令不执行。

`daily_run.sh` 幂等且支持断点续跑，覆盖 Sequoia 行情、主库全市场日线、指数基准、
财务快照、新闻信号和 Seed Pool 质量评估；上游尚未发布当日数据时会告警并在下次运行
自动补齐。

Web 界面统一通过上面的反向代理访问；未配置域名时按 3.1 的 SSH 隧道方式调试。

### 4. 常用管理命令

```bash
# 停止服务
docker compose --env-file .env -f ./docker/docker-compose.yml down

# 重启服务
docker compose --env-file .env -f ./docker/docker-compose.yml restart

# 更新代码后重新部署（复用 apt/pip/npm 依赖层缓存，通常只重跑前端打包和代码拷贝）
git pull
./docker/build.sh
docker compose --env-file .env -f ./docker/docker-compose.yml up -d

# 进入容器调试
docker compose --env-file .env -f ./docker/docker-compose.yml exec stock-analyzer bash

# 手动执行一次分析
docker compose --env-file .env -f ./docker/docker-compose.yml exec stock-analyzer python main.py --no-notify
```

`./docker/build.sh` 默认构建 `server`、`analyzer`、`sentinel` 三个服务；三者共用同一个 Dockerfile，只构建 `server` 会让定时分析和哨兵继续跑旧代码。只需其中某个时可显式传服务名（如 `./docker/build.sh server`）。

脚本固定传入 `DEBIAN_MIRROR` / `PIP_INDEX_URL`，保证多次构建的 build-arg 一致，依赖层才能命中 Docker 缓存；国内服务器可这样指定镜像：

```bash
DEBIAN_MIRROR=mirrors.aliyun.com \
PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/ ./docker/build.sh
```

只有 `requirements.txt`、`package-lock.json`、基础镜像或 Dockerfile 发生变化，或缓存明显异常时，才需要 `NO_CACHE=1 ./docker/build.sh` 做一次全量重建；日常更新代码不要加 `--no-cache`，否则每次都要重下全部系统包和 Python 依赖。

### 5. 数据持久化

数据自动保存在宿主机目录：
- `./data/` - 数据库文件（SQLite 模式）与本地文件型缓存
- `./logs/` - 日志文件
- `./reports/` - 分析报告

### 6. PostgreSQL（生产推荐）

SQLite 适合单机、单进程；多实例部署（analyzer + sentinel + server）或需要备份/审计时建议使用 PostgreSQL 16。

1. 在 `.env` 设置连接串（容器内 host 用 `postgres`）：

```bash
DATABASE_URL=postgresql+psycopg://stockanalyser:changeme@postgres:5432/stockanalyser
POSTGRES_DB=stockanalyser
POSTGRES_USER=stockanalyser
POSTGRES_PASSWORD=changeme
# 使用 PG 时，以下文件型存储必须指向独立文件，避免回退到空 SQLite
AGENT_CANDIDATE_POOL_DB_PATH=./data/agent_candidate_pool.db
AGENT_FUNDAMENTAL_CANDIDATE_DB_PATH=./data/fundamental_candidates.db
```

2. 启动时带上 `postgres` profile：

```bash
docker compose --env-file .env -f ./docker/docker-compose.yml --profile postgres up -d
```

3. 说明：
- `DATABASE_URL` 为空时继续使用 `DATABASE_PATH`（SQLite），本地开发与 CI 行为不变。
- 首次连接空库会自动建表；后续字段变更仍按 SQLite 迁移逻辑处理，PostgreSQL 的正式迁移（Alembic）为后续项。
- 备份使用 `pg_dump`/`pg_restore`，数据卷为 `postgres_data`。

---

## 🖥️ 方案二：直接部署

### 1. 安装 Python 环境

```bash
# 安装 Python 3.11+（代码依赖 enum.StrEnum）
sudo apt update
sudo apt install -y python3.11 python3.11-venv python3-pip

# 创建虚拟环境
python3.10 -m venv /opt/stock-analyzer/venv
source /opt/stock-analyzer/venv/bin/activate
```

### 2. 安装依赖

```bash
cd /opt/stock-analyzer
pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
```

### 3. 配置环境变量

```bash
cp .env.example .env
vim .env  # 填入配置
```

### 4. 运行

```bash
# 单次运行
python main.py

# 定时任务模式（前台运行）
python main.py --schedule

# 后台运行（使用 nohup）
nohup python main.py --schedule > /dev/null 2>&1 &

# 启动 Web 管理界面（云服务器需先在 .env 中设置 WEBUI_HOST=0.0.0.0）
python main.py --webui-only

# 启动 Web 界面（启动时执行一次分析；需每日定时请加 --schedule 或设 SCHEDULE_ENABLED=true）
python main.py --webui
```

> 不知道怎么访问？→ [云服务器 Web 界面访问指南](./deploy-webui-cloud.md)

---

## 🔧 方案三：Systemd 服务

创建 systemd 服务文件实现开机自启和自动重启：

### 1. 创建服务文件

```bash
sudo vim /etc/systemd/system/stock-analyzer.service
```

内容：
```ini
[Unit]
Description=StockAnalyser
After=network.target

[Service]
Type=simple
User=root
WorkingDirectory=/opt/stock-analyzer
Environment="PATH=/opt/stock-analyzer/venv/bin"
ExecStart=/opt/stock-analyzer/venv/bin/python main.py --schedule
Restart=always
RestartSec=30

[Install]
WantedBy=multi-user.target
```

### 2. 启动服务

```bash
# 重载配置
sudo systemctl daemon-reload

# 启动服务
sudo systemctl start stock-analyzer

# 开机自启
sudo systemctl enable stock-analyzer

# 查看状态
sudo systemctl status stock-analyzer

# 查看日志
journalctl -u stock-analyzer -f
```

---

## ⚙️ 配置说明

### 必须配置项

| 配置项 | 说明 | 获取方式 |
|--------|------|----------|
| `GEMINI_API_KEY` | AI 分析必需 | [Google AI Studio](https://aistudio.google.com/) |
| `STOCK_LIST` | 自选股列表 | 逗号分隔的股票代码 |
| `WECHAT_WEBHOOK_URL` | 微信推送 | 企业微信群机器人 |

### 可选配置项

| 配置项 | 默认值 | 说明 |
|--------|--------|------|
| `SCHEDULE_ENABLED` | `false` | 是否启用定时任务 |
| `AGENT_DAILY_SELECTION_ENABLED` | `false` | 定时任务改为每日自动选股并推送飞书；关闭时分析 `STOCK_LIST` |
| `AGENT_DAILY_SELECTION_NOTIFY` | `true` | 是否推送每日选股报告；无论是否推送成功，报告都会落到 `reports/daily_selection_YYYYMMDD.md` |
| `AGENT_PAPER_TRADING_ENABLED` | `false` | 两本各 10 万初始资金的影子账本 |
| `POSITION_WATCH_ENABLED` | `true` | 在独立定时进程中启用持仓信号监控；A/H 18:00、美股收盘后运行 |
| `SCHEDULE_TIME` | `18:00` | 每日执行时间 |
| `MARKET_REVIEW_ENABLED` | `true` | 是否启用大盘复盘 |
| `ANYSEARCH_API_KEY` | - | 统一新闻与网页搜索（可选） |

---

## 🌐 代理配置

如果服务器在国内，访问 Gemini API 需要代理：

### Docker 方式

编辑 `docker-compose.yml`：
```yaml
environment:
  - http_proxy=http://your-proxy:port
  - https_proxy=http://your-proxy:port
```

### 直接部署方式

编辑 `main.py` 顶部：
```python
os.environ["http_proxy"] = "http://your-proxy:port"
os.environ["https_proxy"] = "http://your-proxy:port"
```

---

## 📊 监控与维护

### 日志查看

```bash
# Docker 方式
docker compose --env-file .env -f ./docker/docker-compose.yml logs -f --tail=100

# 直接部署
tail -f /opt/stock-analyzer/logs/stock_analysis_*.log
```

### 健康检查

```bash
# 检查进程
ps aux | grep main.py

# 检查最近的报告
ls -la /opt/stock-analyzer/reports/
```

### 定期维护

```bash
# 清理旧日志（保留7天）
find /opt/stock-analyzer/logs -mtime +7 -delete

# 清理旧报告（保留30天）
find /opt/stock-analyzer/reports -mtime +30 -delete
```

### 备份与恢复

```bash
# 每日 17:00 备份（crontab，早于 18:00 分析任务）
0 17 * * 1-5 cd /opt/stock-analyzer && bash scripts/backup_data.sh >> logs/backup.log 2>&1

# 备份内容：data/*.db、data/paper_trading/*.db、vendor/Sequoia-X/data/*.db、.env；--with-reports 追加 reports/
# 默认保留 14 天，可用 BACKUP_RETENTION_DAYS 调整

# 恢复（会覆盖 data/ 与 .env，需显式 --force）
bash scripts/backup_data.sh --restore backups/stockanalyser_xxx.tar.gz --force
```

备份使用 `sqlite3 .backup` 在线快照，WAL 模式下无需停服，避免直接拷贝
`*.db-wal` 导致数据不一致。

---

## ❓ 常见问题

### 1. Docker 构建失败

```bash
# 清理缓存重新构建
docker compose --env-file .env -f ./docker/docker-compose.yml build --no-cache
```

若卡在 `FROM node:20-slim` / `python:3.11-slim-bookworm` 拉取阶段，是国内访问 Docker Hub
的问题，不是项目配置问题。给 Docker 配置镜像加速后重试（腾讯云主机可用内网镜像源）：

```bash
sudo mkdir -p /etc/docker
sudo tee /etc/docker/daemon.json >/dev/null <<'EOF'
{
  "registry-mirrors": ["https://mirror.ccs.tencentyun.com"]
}
EOF
sudo systemctl daemon-reload && sudo systemctl restart docker
```

### 2. API 访问超时

检查代理配置，确保服务器能访问 Gemini API。

### 3. 数据库锁定

```bash
# 停止服务后删除 lock 文件
rm /opt/stock-analyzer/data/*.lock
```

### 4. 内存不足

compose 已把内存上限做成可配置项，按机器规格在 `.env` 调整：

```bash
ANALYZER_MEMORY_LIMIT=2g    # 4G 机器建议 2g；8G 机器可放宽到 4g
SERVER_MEMORY_LIMIT=1g
SENTINEL_MEMORY_LIMIT=768m
# Neo4j（4G 机器默认 512m 堆 + 256m 页缓存）
NEO4J_HEAP_MAX=512m
NEO4J_PAGECACHE=256m
```

4G 机器请同时确认已配置 2G swap，否则分析 + Graphiti 入库撞在一起仍可能 OOM。
容器被 OOM 杀掉可用 `docker inspect stock-analyzer --format '{{.State.OOMKilled}}'` 确认。

### 5. WebUI 打开后 UI 元素异常变大 / 布局错乱

**症状**：能访问 8000 端口，但页面上的文字、按钮、卡片异常放大，没有正常布局。

**根因**：`static/index.html` 存在，但 CSS/JS 资源文件缺失（`static/assets/` 为空或不存在），浏览器无法加载样式与脚本，导致裸 HTML 渲染。

**解决方法**：

- **Docker 部署**：执行以下命令重新构建镜像（确保前端已正确打包进镜像）：
  ```bash
  docker compose --env-file .env -f ./docker/docker-compose.yml down
  docker compose --env-file .env -f ./docker/docker-compose.yml build --no-cache
  docker compose --env-file .env -f ./docker/docker-compose.yml up -d
  ```
  构建完成后刷新浏览器缓存（`Ctrl+Shift+R`）再访问。

- **直接部署（pip + python）**：先构建前端，再启动服务：
  ```bash
  # 安装 Node.js 18+（推荐 20+，如尚未安装）
  # 构建前端
  cd apps/dsa-web
  npm ci
  npm run build
  cd ../..
  # 启动服务
  python main.py --webui-only
  ```

**验证**：用浏览器开发者工具（F12 → Network）检查是否有 `/assets/index-*.js` 和 `/assets/index-*.css` 的 404 错误；如有，说明资源缺失，按上述步骤重新构建即可。

---

## 🔄 快速迁移

从一台服务器迁移到另一台（SQLite 在线备份，含 WAL 一致性）：

```bash
# 源服务器：备份（默认包含 data/ 下所有 SQLite 与 .env）
cd /opt/stock-analyzer
bash scripts/backup_data.sh --with-reports
ls -lh backups/stockanalyser_*.tar.gz

# 目标服务器：部署代码后恢复
git clone <your-repo-url> /opt/stock-analyzer
cd /opt/stock-analyzer
cp /path/to/stockanalyser_xxx.tar.gz backups/
bash scripts/backup_data.sh --restore backups/stockanalyser_xxx.tar.gz --force
docker compose --env-file .env -f ./docker/docker-compose.yml up -d
```

`vendor/Sequoia-X/data/sequoia_v2.db`、`data/paper_trading/*.db` 会自动包含在备份中；
Neo4j 图数据按 3.2 的说明重建或单独迁移 `neo4j_data` 卷。

---

## ☁️ 方案四：GitHub Actions 部署（免服务器）

**最简单的方案！** 无需服务器，利用 GitHub 免费计算资源。

### 优势
- ✅ **完全免费**（每月 2000 分钟）
- ✅ **无需服务器**
- ✅ **自动定时执行**
- ✅ **零维护成本**

### 限制
- ⚠️ 无状态（每次运行是新环境）
- ⚠️ 定时可能有几分钟延迟
- ⚠️ 无法提供 HTTP API

### 部署步骤

#### 1. 创建 GitHub 仓库

```bash
# 初始化 git（如果还没有）
cd /path/to/StockAnalyser
git init
git add .
git commit -m "Initial commit"

# 创建 GitHub 仓库并推送
# 在 GitHub 网页上创建新仓库后：
git remote add origin https://github.com/你的用户名/StockAnalyser.git
git branch -M main
git push -u origin main
```

#### 2. 配置 Secrets（重要！）

打开仓库页面 → **Settings** → **Secrets and variables** → **Actions** → **New repository secret**

添加以下 Secrets：

| Secret 名称 | 说明 | 必填 |
|------------|------|------|
| `GEMINI_API_KEY` | Gemini AI API Key | ✅ |
| `WECHAT_WEBHOOK_URL` | 企业微信机器人 Webhook | 可选* |
| `FEISHU_WEBHOOK_URL` | 飞书机器人 Webhook | 可选* |
| `TELEGRAM_BOT_TOKEN` | Telegram Bot Token | 可选* |
| `TELEGRAM_CHAT_ID` | Telegram Chat ID | 可选* |
| `TELEGRAM_MESSAGE_THREAD_ID` | Telegram Topic ID | 可选* |
| `EMAIL_SENDER` | 发件人邮箱 | 可选* |
| `EMAIL_PASSWORD` | 邮箱授权码 | 可选* |
| `SERVERCHAN3_SENDKEY` | Server酱³ Sendkey | 可选* |
| `CUSTOM_WEBHOOK_URLS` | 自定义 Webhook（多个逗号分隔） | 可选* |
| `STOCK_LIST` | 自选股列表，如 `600519,300750` | ✅ |
| `ANYSEARCH_API_KEY` | AnySearch 统一搜索 API Key | 推荐 |
| `TUSHARE_TOKEN` | Tushare Token | 可选 |
| `GEMINI_MODEL` | 模型名称（默认 gemini-2.0-flash） | 可选 |

> *注：通知渠道至少配置一个，支持多渠道同时推送

#### 3. 验证 Workflow 文件

确保 `.github/workflows/daily_analysis.yml` 文件存在且已提交：

```bash
git add .github/workflows/daily_analysis.yml
git commit -m "Add GitHub Actions workflow"
git push
```

#### 4. 手动测试运行

1. 打开仓库页面 → **Actions** 标签
2. 选择 **"每日股票分析"** workflow
3. 点击 **"Run workflow"** 按钮
4. 选择运行模式：
   - `full` - 完整分析（股票+大盘）
   - `market-only` - 仅大盘复盘
   - `stocks-only` - 仅股票分析
5. 点击绿色 **"Run workflow"** 按钮

#### 5. 查看执行日志

- Actions 页面可以看到运行历史
- 点击具体的运行记录查看详细日志
- 分析报告会作为 Artifact 保存 30 天

### 定时说明

默认配置：**周一到周五，北京时间 18:00** 自动执行

修改时间：编辑 `.github/workflows/daily_analysis.yml` 中的 cron 表达式：

```yaml
schedule:
  - cron: '0 10 * * 1-5'  # UTC 时间，+8 = 北京时间
```

常用 cron 示例：
| 表达式 | 说明 |
|--------|------|
| `'0 10 * * 1-5'` | 周一到周五 18:00（北京时间） |
| `'30 7 * * 1-5'` | 周一到周五 15:30（北京时间） |
| `'0 10 * * *'` | 每天 18:00（北京时间） |
| `'0 2 * * 1-5'` | 周一到周五 10:00（北京时间） |

### 修改自选股

方法一：修改仓库 Secret `STOCK_LIST`

方法二：直接修改代码后推送：
```bash
# 修改 .env.example 或在代码中设置默认值
git commit -am "Update stock list"
git push
```

### 常见问题

**Q: 为什么定时任务没有执行？**
A: GitHub Actions 定时任务可能有 5-15 分钟延迟，且仅在仓库有活动时才触发。长时间无 commit 可能导致 workflow 被禁用。

**Q: 如何查看历史报告？**
A: Actions → 选择运行记录 → Artifacts → 下载 `analysis-reports-xxx`

**Q: 免费额度够用吗？**
A: 每次运行约 2-5 分钟，一个月 22 个工作日 = 44-110 分钟，远低于 2000 分钟限制。

---

## 🌐 云服务器上部署了，但不知道怎么用浏览器访问？

详见 → [云服务器 Web 界面访问指南](./deploy-webui-cloud.md)

涵盖：直接部署和 Docker 两种方式的启动与访问、安全组/防火墙配置、常见问题排查、Nginx 反向代理（可选）。

---

**祝部署顺利！🎉**
