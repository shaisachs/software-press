#!/usr/bin/env sh

set -e

docker compose down
docker compose --env-file .env.prod build
docker compose --env-file .env.prod run --rm db-migrate
docker compose --env-file .env.prod up -d
