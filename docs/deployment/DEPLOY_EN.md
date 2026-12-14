# Deployment Guide

This document explains how to deploy the StockAnalyser to a server.

## Deployment Options Comparison

| Option | Pros | Cons | Recommended For |
|------|------|------|----------|
| **Docker Compose** ⭐ | One-click deploy, isolated environment, easy migration, easy upgrade | Requires Docker installation | **Recommended**: Most scenarios |
| **Direct Deployment** | Simple, no extra dependencies | Environment dependencies, migration difficulties | Temporary testing |
| **Systemd Service** | System-level management, auto-start on boot | Complex configuration | Long-term stable operation |
| **Supervisor** | Process management, auto-restart | Requires additional installation | Multi-process management |

**Conclusion: Docker Compose is recommended for the fastest and most convenient migration!**

---

## Option 1: Docker Compose Deployment (Recommended)

### 1. Install Docker

```bash
# Ubuntu/Debian
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER

# CentOS
sudo yum install -y docker docker-compose
sudo systemctl start docker
sudo systemctl enable docker
```

### 2. Prepare Configuration Files

```bash
# Clone code (or upload code to server)
git clone <your-repo-url> /opt/stock-analyzer
cd /opt/stock-analyzer

# Copy and edit configuration file
cp .env.example .env
vim .env  # Fill in real API Keys and configuration
```

### 3. One-Click Start

```bash
# Initialize third-party submodules (Sequoia-X / alphasift / graphiti)
git submodule update --init --recursive

# Build and start (analyzer + sentinel + web server)
docker compose --env-file .env -f ./docker/docker-compose.yml up -d

# Graphiti: Neo4j is required; embedding is either remote (recommended on 4G) or local Ollama
docker compose --env-file .env -f ./docker/docker-compose.yml --profile graphiti up -d neo4j
# Remote embedding (4G): set GRAPHITI_EMBEDDING_MODEL / BASE_URL / API_KEY in .env, no Ollama needed
# Local embedding (8G+):
# docker compose --env-file .env -f ./docker/docker-compose.yml --profile graphiti up -d ollama
# docker exec stock-graphiti-ollama ollama pull mxbai-embed-large

# View logs
docker compose --env-file .env -f ./docker/docker-compose.yml logs -f

# View running status
docker compose --env-file .env -f ./docker/docker-compose.yml ps
```

> All compose commands in this document assume `--env-file .env` so that ports and other
> variables are interpolated from the repository root `.env`.

#### 3.1 Access Security (Required)

Compose binds API / Neo4j / Ollama / PostgreSQL to `127.0.0.1` only. Do **not** expose
port 8000 to the public internet. Use a reverse proxy plus login authentication:

```text
Browser → Caddy/Nginx (443, automatic HTTPS) → 127.0.0.1:8000
```

Minimum `.env` settings:

```bash
# Enable web login. First visit initializes the admin account (password >= 10 chars).
ADMIN_AUTH_ENABLED=true
# Fernet key used to encrypt per-user API keys. Keep it stable; rotating it breaks stored keys.
# Generate: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
APP_SECRET_KEY=replace-with-generated-key
# Allow invite-code self registration (default false; per-user key isolation is live)
ALLOW_REGISTRATION=false
# Per-user analysis concurrency and daily quota (429 when exceeded)
USER_ANALYSIS_CONCURRENCY=2
USER_DAILY_ANALYSIS_LIMIT=50
# Whether admins without their own model key may fall back to the global key
ADMIN_ALLOW_GLOBAL_KEY_FALLBACK=true
CORS_ALLOW_ALL=false
CORS_ORIGINS=https://your-domain
TRUST_X_FORWARDED_FOR=true
SCHEDULE_RUN_IMMEDIATELY=false
```

Multi-user mode:

- The legacy `.admin_password_hash` file is migrated into the `app_users` table on first start; the old password keeps working.
- Each user fills in their own model and API key under Settings → AI Model → "My model settings". Normal users without a key get HTTP 403 instead of consuming the server key.
- Market data, news and candidate pools stay shared; analysis traces/reports are scoped per user, admins see everything.
- Invite codes are single-use, expire after 24 hours by default, and are stored as SHA-256 digests only.
- Admins can manage accounts and issue invites from the "Users & invites" card under Settings → System, or with curl:

```bash
curl -c cookies.txt -X POST https://stock.example.com/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"your-password"}'

curl -b cookies.txt -X POST https://stock.example.com/api/v1/admin/invites \
  -H 'Content-Type: application/json' \
  -d '{"note":"friend","ttlHours":24}'
```

- Admin APIs: `GET /api/v1/admin/users`, `POST /api/v1/admin/users/{id}/active`, `GET/POST /api/v1/admin/invites`, `DELETE /api/v1/admin/invites/{id}`.
- Logout, account disable and password change bump the user's `session_epoch`, invalidating issued sessions immediately.

Caddy example:

```caddyfile
stock.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

Without a domain, use an SSH tunnel instead of opening 8000 publicly:

```bash
ssh -L 8000:127.0.0.1:8000 user@server-ip
# open http://127.0.0.1:8000 locally
```

Set `API_BIND_HOST=0.0.0.0` only for temporary local debugging with a restricted firewall.

#### 3.2 Third-Party Directories and Data Migration

The image contains business code and the graphiti package only. These host directories are
mounted into the containers; missing directories cause silent capability degradation:

| Directory | Container path | Purpose | Source |
|---|---|---|---|
| `vendor/Sequoia-X` | `/app/vendor/Sequoia-X` | Sequoia price DB and scripts | git submodule (read-write) |
| `vendor/alphasift` | `/app/vendor/alphasift` | AlphaSift YAML strategies | git submodule (read-only) |
| `vendor/Kronos` | `/app/vendor/Kronos` | Kronos model code (needs torch) | not a submodule; upload manually |
| `vendor/openInvest` | `/app/vendor/openInvest` | ticker news adapters | not a submodule; upload manually |

Migrate at least: `data/stock_analysis.db`, `data/adj_factors.db`,
`data/fundamental_candidates.db`, `data/agent_candidate_pool.db`,
`data/paper_trading/a.db`, `data/paper_trading/b.db`,
`vendor/Sequoia-X/data/sequoia_v2.db` and optionally `reports/`.

Do not migrate Neo4j across embedding models: rebuild deterministic edges from the SQLite
news cards and re-ingest episodes on the server.

### 4. Common Management Commands

```bash
# Stop services
docker compose --env-file .env -f ./docker/docker-compose.yml down

# Restart services
docker compose --env-file .env -f ./docker/docker-compose.yml restart

# Redeploy after code update (reuses apt/pip/npm dependency layers; usually only the
# frontend build and code-copy layers rerun)
git pull
./docker/build.sh
docker compose --env-file .env -f ./docker/docker-compose.yml up -d

# Enter container for debugging
docker compose --env-file .env -f ./docker/docker-compose.yml exec stock-analyzer bash

# Manually run analysis once
docker compose --env-file .env -f ./docker/docker-compose.yml exec stock-analyzer python main.py --no-notify
```

`./docker/build.sh` builds `server`, `analyzer` and `sentinel` by default. All three share the same Dockerfile, so building only `server` leaves scheduled analysis and the sentinel running old code. Pass explicit service names (e.g. `./docker/build.sh server`) when you only need one of them.

The script pins `DEBIAN_MIRROR` / `PIP_INDEX_URL` so repeated builds keep identical build args and reuse the Docker layer cache. For mainland China servers (or any slow mirror):

```bash
DEBIAN_MIRROR=mirrors.aliyun.com \
PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/ ./docker/build.sh
```

Only use `NO_CACHE=1 ./docker/build.sh` when `requirements.txt`, `package-lock.json`, the base images or the Dockerfile change, or when the cache is clearly broken. Do not add `--no-cache` to routine redeploys: it forces a full re-download of system packages and Python dependencies.

### 5. Data Persistence and Backup

Data is saved to host directories: `./data/`, `./logs/`, `./reports/`.

```bash
# Consistent online SQLite backup (main DB, paper-trading ledgers, Sequoia DB, .env)
bash scripts/backup_data.sh --with-reports

# Restore (overwrites data/ and .env, requires --force)
bash scripts/backup_data.sh --restore backups/stockanalyser_xxx.tar.gz --force
```

`sqlite3 .backup` handles WAL safely; do not copy `*.db-wal` directly.
Neo4j graph data is not included and can be rebuilt from SQLite news cards.

---

## Option 2: Direct Deployment

### 1. Install Python Environment

```bash
# Install Python 3.10+
sudo apt update
sudo apt install -y python3.10 python3.10-venv python3-pip

# Create virtual environment
python3.10 -m venv /opt/stock-analyzer/venv
source /opt/stock-analyzer/venv/bin/activate
```

### 2. Install Dependencies

```bash
cd /opt/stock-analyzer
pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
```

### 3. Configure Environment Variables

```bash
cp .env.example .env
vim .env  # Fill in configuration
```

### 4. Run

```bash
# Single run
python main.py

# Scheduled task mode (foreground)
python main.py --schedule

# Background run (using nohup)
nohup python main.py --schedule > /dev/null 2>&1 &
```

---

## Option 3: Systemd Service

Create systemd service file for auto-start on boot and auto-restart:

### 1. Create Service File

```bash
sudo vim /etc/systemd/system/stock-analyzer.service
```

Contents:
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

### 2. Start Service

```bash
# Reload configuration
sudo systemctl daemon-reload

# Start service
sudo systemctl start stock-analyzer

# Enable auto-start on boot
sudo systemctl enable stock-analyzer

# View status
sudo systemctl status stock-analyzer

# View logs
journalctl -u stock-analyzer -f
```

---

## Configuration Guide

### Required Configuration

| Config Item | Description | How to Get |
|--------|------|----------|
| `GEMINI_API_KEY` | Required for AI analysis | [Google AI Studio](https://aistudio.google.com/) |
| `STOCK_LIST` | Watchlist | Comma-separated stock codes |
| `WECHAT_WEBHOOK_URL` | WeChat push | WeChat Work group bot |

### Optional Configuration

| Config Item | Default | Description |
|--------|--------|------|
| `SCHEDULE_ENABLED` | `false` | Enable scheduled tasks |
| `POSITION_WATCH_ENABLED` | `true` | Enable position-signal monitoring in the separate scheduler process; A/H at 18:00 and US after market close |
| `SCHEDULE_TIME` | `18:00` | Daily execution time |
| `MARKET_REVIEW_ENABLED` | `true` | Enable market review |
| `ANYSEARCH_API_KEY` | - | Unified news and web search (optional) |

---

## Proxy Configuration

If server is in mainland China, accessing Gemini API requires proxy:

### Docker Method

Edit `docker-compose.yml`:
```yaml
environment:
  - http_proxy=http://your-proxy:port
  - https_proxy=http://your-proxy:port
```

### Direct Deployment Method

Edit top of `main.py`:
```python
os.environ["http_proxy"] = "http://your-proxy:port"
os.environ["https_proxy"] = "http://your-proxy:port"
```

---

## Monitoring & Maintenance

### View Logs

```bash
# Docker method
docker-compose -f ./docker/docker-compose.yml logs -f --tail=100

# Direct deployment
tail -f /opt/stock-analyzer/logs/stock_analysis_*.log
```

### Health Check

```bash
# Check process
ps aux | grep main.py

# Check recent reports
ls -la /opt/stock-analyzer/reports/
```

### Routine Maintenance

```bash
# Clean old logs (keep 7 days)
find /opt/stock-analyzer/logs -mtime +7 -delete

# Clean old reports (keep 30 days)
find /opt/stock-analyzer/reports -mtime +30 -delete
```

---

## FAQ

### 1. Docker build failed

```bash
# Clear cache and rebuild
docker-compose -f ./docker/docker-compose.yml build --no-cache
```

### 2. API access timeout

Check proxy configuration, ensure server can access Gemini API.

### 3. Database locked

```bash
# Stop service then delete lock file
rm /opt/stock-analyzer/data/*.lock
```

### 4. Insufficient memory

Adjust memory limits in `docker-compose.yml`:
```yaml
deploy:
  resources:
    limits:
      memory: 1G
```

---

## Quick Migration

Migrate from one server to another:

```bash
# Source server: Package
cd /opt/stock-analyzer
tar -czvf stock-analyzer-backup.tar.gz .env data/ logs/ reports/

# Target server: Deploy
mkdir -p /opt/stock-analyzer
cd /opt/stock-analyzer
git clone <your-repo-url> .
tar -xzvf stock-analyzer-backup.tar.gz
docker-compose -f ./docker/docker-compose.yml up -d
```

---

## Option 4: GitHub Actions Deployment (Serverless)

**The simplest option!** No server needed, leverages GitHub's free compute resources.

### Advantages
- ✅ **Completely free** (2000 minutes/month)
- ✅ **No server needed**
- ✅ **Auto-scheduled execution**
- ✅ **Zero maintenance cost**

### Limitations
- ⚠️ Stateless (fresh environment each run)
- ⚠️ Scheduled timing may have few minutes delay
- ⚠️ Cannot provide HTTP API

### Deployment Steps

#### 1. Create GitHub Repository

```bash
# Initialize git (if not already)
cd /path/to/StockAnalyser
git init
git add .
git commit -m "Initial commit"

# Create GitHub repo and push
# After creating new repo on GitHub web:
git remote add origin https://github.com/your-username/StockAnalyser.git
git branch -M main
git push -u origin main
```

#### 2. Configure Secrets (Important!)

Go to repo page → **Settings** → **Secrets and variables** → **Actions** → **New repository secret**

Add these Secrets:

| Secret Name | Description | Required |
|------------|------|------|
| `GEMINI_API_KEY` | Gemini AI API Key | ✅ |
| `WECHAT_WEBHOOK_URL` | WeChat Work Bot Webhook | Optional* |
| `FEISHU_WEBHOOK_URL` | Feishu Bot Webhook | Optional* |
| `TELEGRAM_BOT_TOKEN` | Telegram Bot Token | Optional* |
| `TELEGRAM_CHAT_ID` | Telegram Chat ID | Optional* |
| `TELEGRAM_MESSAGE_THREAD_ID` | Telegram Topic ID | Optional* |
| `EMAIL_SENDER` | Sender email | Optional* |
| `EMAIL_PASSWORD` | Email authorization code | Optional* |
| `SERVERCHAN3_SENDKEY` | ServerChan v3 Sendkey | Optional* |
| `CUSTOM_WEBHOOK_URLS` | Custom Webhook (comma-separated for multiple) | Optional* |
| `STOCK_LIST` | Watchlist, e.g., `600519,300750` | ✅ |
| `ANYSEARCH_API_KEY` | AnySearch unified search API key | Recommended |
| `TUSHARE_TOKEN` | Tushare Token | Optional |
| `GEMINI_MODEL` | Model name (default gemini-2.0-flash) | Optional |

> *Note: Configure at least one notification channel, multiple channels supported for simultaneous push

#### 3. Verify Workflow File

Ensure `.github/workflows/daily_analysis.yml` file exists and is committed:

```bash
git add .github/workflows/daily_analysis.yml
git commit -m "Add GitHub Actions workflow"
git push
```

#### 4. Manual Test Run

1. Go to repo page → **Actions** tab
2. Select **"StockAnalyser Daily Analysis"** workflow
3. Click **"Run workflow"** button
4. Select run mode:
   - `full` - Full analysis (stocks + market)
   - `market-only` - Market review only
   - `stocks-only` - Stock analysis only
5. Click green **"Run workflow"** button

#### 5. View Execution Logs

- Actions page shows run history
- Click specific run record to view detailed logs
- Analysis reports are saved as Artifacts for 30 days

### Schedule Details

Default configuration: **Monday to Friday, 18:00 Beijing Time** auto-execution

Modify time: Edit cron expression in `.github/workflows/daily_analysis.yml`:

```yaml
schedule:
  - cron: '0 10 * * 1-5'  # UTC time, +8 = Beijing time
```

Common cron examples:
| Expression | Description |
|--------|------|
| `'0 10 * * 1-5'` | Mon-Fri 18:00 (Beijing) |
| `'30 7 * * 1-5'` | Mon-Fri 15:30 (Beijing) |
| `'0 10 * * *'` | Daily 18:00 (Beijing) |
| `'0 2 * * 1-5'` | Mon-Fri 10:00 (Beijing) |

### Modify Watchlist

Method 1: Modify repo Secret `STOCK_LIST`

Method 2: Modify code directly then push:
```bash
# Modify .env.example or set default value in code
git commit -am "Update stock list"
git push
```

### FAQ

**Q: Why isn't the scheduled task running?**
A: GitHub Actions scheduled tasks may have 5-15 minute delays, and only trigger when repo has activity. Long periods without commits may cause workflow to be disabled.

**Q: How to view historical reports?**
A: Actions → Select run record → Artifacts → Download `analysis-reports-xxx`

**Q: Is the free quota enough?**
A: Each run takes about 2-5 minutes, 22 workdays per month = 44-110 minutes, well below the 2000 minute limit.

---

**Wishing you a smooth deployment!**
