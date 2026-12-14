#!/usr/bin/env bash
# 固定参数的镜像构建入口。
#
# Docker 的 apt / pip / npm 依赖层只有在 build-arg 完全一致时才能命中缓存，
# 手工敲 docker compose build 很容易漏掉或改动镜像参数，导致每次都重下依赖。
# 统一走这个脚本可以让日常重建只重跑代码拷贝和前端打包。
#
# 用法：
#   ./docker/build.sh                                  # 默认构建 server analyzer sentinel
#   ./docker/build.sh server                           # 只构建指定服务
#   DEBIAN_MIRROR=mirrors.aliyun.com \
#     PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/ ./docker/build.sh
#   NO_CACHE=1 ./docker/build.sh                       # 依赖或基础镜像变更时一次性全量重建
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

DEBIAN_MIRROR="${DEBIAN_MIRROR:-deb.debian.org}"
PIP_INDEX_URL="${PIP_INDEX_URL:-https://pypi.org/simple}"

services=("$@")
if [ ${#services[@]} -eq 0 ]; then
  # server / analyzer / sentinel 共用同一个 Dockerfile，漏建会让定时任务继续跑旧代码。
  services=(server analyzer sentinel)
fi

build_args=(
  --env-file .env
  -f docker/docker-compose.yml
  build
  --build-arg "DEBIAN_MIRROR=${DEBIAN_MIRROR}"
  --build-arg "PIP_INDEX_URL=${PIP_INDEX_URL}"
)
if [ "${NO_CACHE:-0}" = "1" ]; then
  build_args+=(--no-cache)
fi

docker compose "${build_args[@]}" "${services[@]}"
