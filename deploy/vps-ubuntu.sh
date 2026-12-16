#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [ ! -f .env ]; then
  cp .env.example .env
  echo "Created .env from .env.example. Add your credentials, then rerun this script."
  exit 2
fi
if ! command -v docker >/dev/null 2>&1; then
  echo "Docker Engine and Docker Compose plugin are required. Install them from https://docs.docker.com/engine/install/ubuntu/"
  exit 3
fi
docker compose up -d --build
docker compose ps
