#!/usr/bin/env bash
# SQLite / 配置 / 报告的一致性备份与恢复脚本
#
# 用法:
#   bash scripts/backup_data.sh                          # 备份到 backups/
#   bash scripts/backup_data.sh --with-reports           # 额外打包 reports/
#   bash scripts/backup_data.sh --output /opt/backups    # 指定备份目录
#   bash scripts/backup_data.sh --restore backups/xxx.tar.gz [--force]
#
# 说明:
#   - SQLite 使用 `.backup` 在线备份，自动处理 WAL，无需停服；
#   - 覆盖主库、候选池库、基本面库、模拟盘账本与 Sequoia 候选行情库；
#   - .env 会一并打包（含密钥），备份文件权限固定为 600，请妥善保管；
#   - Neo4j 图数据不在此脚本内：图可由 SQLite 中的新闻卡片和确定性边重建，
#     如需迁移请使用 neo4j-admin dump（需停库）或直接把 neo4j_data 卷一起迁移；
#   - 默认保留最近 14 天备份，可用 BACKUP_RETENTION_DAYS 调整。

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

OUTPUT_DIR="$REPO_ROOT/backups"
WITH_REPORTS=false
RESTORE_ARCHIVE=""
FORCE=false

while [ $# -gt 0 ]; do
    case "$1" in
        --with-reports) WITH_REPORTS=true ;;
        --output) OUTPUT_DIR="$2"; shift ;;
        --restore) RESTORE_ARCHIVE="$2"; shift ;;
        --force) FORCE=true ;;
        -h|--help)
            sed -n '2,20p' "$0"
            exit 0
            ;;
        *)
            echo "未知参数: $1" >&2
            exit 2
            ;;
    esac
    shift
done

log()  { echo "[$(TZ='Asia/Shanghai' date '+%H:%M:%S')] $*"; }
die()  { echo "[ERROR] $*" >&2; exit 1; }

command -v sqlite3 >/dev/null 2>&1 || die "缺少 sqlite3，请先安装（Ubuntu: apt install sqlite3）"
command -v tar >/dev/null 2>&1 || die "缺少 tar"

if [ -n "$RESTORE_ARCHIVE" ]; then
    [ -f "$RESTORE_ARCHIVE" ] || die "备份文件不存在: $RESTORE_ARCHIVE"
    if [ "$FORCE" != true ]; then
        log "恢复会覆盖 data/ 与 .env，确认请加 --force"
        exit 1
    fi
    log "停止服务，避免恢复过程中写入……"
    docker compose --env-file .env -f ./docker/docker-compose.yml stop analyzer sentinel server >/dev/null 2>&1 || true
    log "解压 $RESTORE_ARCHIVE -> $REPO_ROOT"
    tar -xzf "$RESTORE_ARCHIVE" --strip-components=1 -C "$REPO_ROOT"

    if [ -f "$REPO_ROOT/postgres.sql.gz" ] && grep -q '^DATABASE_URL=postgresql' "$REPO_ROOT/.env"; then
        PG_USER="$(grep '^POSTGRES_USER=' "$REPO_ROOT/.env" | tail -1 | cut -d= -f2-)"
        PG_DB="$(grep '^POSTGRES_DB=' "$REPO_ROOT/.env" | tail -1 | cut -d= -f2-)"
        log "恢复 PostgreSQL: ${PG_DB:-stockanalyser}"
        gunzip -c "$REPO_ROOT/postgres.sql.gz" | \
            docker compose --env-file .env -f ./docker/docker-compose.yml exec -T postgres \
            psql -U "${PG_USER:-stockanalyser}" -d "${PG_DB:-stockanalyser}" >/dev/null \
            || die "PostgreSQL 恢复失败"
        rm -f "$REPO_ROOT/postgres.sql.gz"
    fi

    log "恢复完成，启动服务……"
    docker compose --env-file .env -f ./docker/docker-compose.yml start analyzer sentinel server >/dev/null 2>&1 || true
    log "如使用 Neo4j，请确认图数据卷是否需要同步恢复（见 DEPLOY.md）"
    exit 0
fi

mkdir -p "$OUTPUT_DIR"
STAMP="$(TZ='Asia/Shanghai' date '+%Y%m%d_%H%M%S')"
WORK_DIR="$(mktemp -d)"
trap 'rm -rf "$WORK_DIR"' EXIT

SNAPSHOT_DIR="$WORK_DIR/stockanalyser"
mkdir -p "$SNAPSHOT_DIR/data" "$SNAPSHOT_DIR/logs"

# 1) SQLite 在线一致性备份（含 WAL）
backup_sqlite() {
    local src="$1"
    local dest="$2"
    mkdir -p "$(dirname "$dest")"
    sqlite3 "$src" ".backup '$dest'" || die "SQLite 备份失败: $src"
    log "  sqlite: $src"
}

shopt -s nullglob
DB_FILES=(
    "$REPO_ROOT"/data/*.db
    "$REPO_ROOT"/data/paper_trading/*.db
    "$REPO_ROOT"/vendor/Sequoia-X/data/*.db
)
for db in "${DB_FILES[@]}"; do
    [ -f "$db" ] || continue
    rel="${db#"$REPO_ROOT"/}"
    backup_sqlite "$db" "$SNAPSHOT_DIR/$rel"
done

# 2) 配置文件
if [ -f "$REPO_ROOT/.env" ]; then
    cp "$REPO_ROOT/.env" "$SNAPSHOT_DIR/.env"
    chmod 600 "$SNAPSHOT_DIR/.env"
    log "  .env"
fi

# 2b) PostgreSQL 主库（当 .env 配置了 DATABASE_URL=postgresql... 且容器在运行时）
if [ -f "$REPO_ROOT/.env" ] && grep -q '^DATABASE_URL=postgresql' "$REPO_ROOT/.env"; then
    PG_USER="$(grep '^POSTGRES_USER=' "$REPO_ROOT/.env" | tail -1 | cut -d= -f2-)"
    PG_DB="$(grep '^POSTGRES_DB=' "$REPO_ROOT/.env" | tail -1 | cut -d= -f2-)"
    PG_USER="${PG_USER:-stockanalyser}"
    PG_DB="${PG_DB:-stockanalyser}"
    if docker ps --format '{{.Names}}' 2>/dev/null | grep -qx 'stock-postgres'; then
        docker compose --env-file .env -f ./docker/docker-compose.yml exec -T postgres \
            pg_dump --clean --if-exists -U "$PG_USER" "$PG_DB" | gzip > "$SNAPSHOT_DIR/postgres.sql.gz" \
            || die "PostgreSQL 备份失败"
        log "  postgres: $PG_DB"
    else
        log "  警告: DATABASE_URL 使用 PostgreSQL，但 stock-postgres 未运行，已跳过 PG 备份"
    fi
fi

# 3) 可选报告（直接并入快照，恢复时随包还原）
if [ "$WITH_REPORTS" = true ] && [ -d "$REPO_ROOT/reports" ]; then
    cp -a "$REPO_ROOT/reports" "$SNAPSHOT_DIR/reports"
    log "  reports/"
fi

ARCHIVE="$OUTPUT_DIR/stockanalyser_${STAMP}.tar.gz"
tar -czf "$ARCHIVE" -C "$WORK_DIR" stockanalyser
chmod 600 "$ARCHIVE"
log "备份完成: $ARCHIVE ($(du -h "$ARCHIVE" | cut -f1))"

# 4) 清理过期备份
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"
find "$OUTPUT_DIR" -maxdepth 1 -name 'stockanalyser_*.tar.gz' -mtime "+$RETENTION_DAYS" -delete 2>/dev/null || true
log "已清理超过 ${RETENTION_DAYS} 天的旧备份（保留策略: BACKUP_RETENTION_DAYS）"
