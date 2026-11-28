#!/usr/bin/env sh

set -e

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"

DATABASE_URL="${DATABASE_URL:-postgresql://sp_user:sp_password@postgres:5432/software_press}"
export DATABASE_URL

echo "Applying database migrations..."
sh "$SCRIPT_DIR/migrate.sh"

export OLLAMA_HOST=http://ollama:11434

echo "Waiting for Ollama..."

until ollama list >/dev/null 2>&1
do
  sleep 2
done

MODEL="${OLLAMA_MODEL:-qwen2.5:0.5b}"

if ollama list | grep -q "$MODEL"; then
  echo "Model already installed: $MODEL"
else
  echo "Pulling model: $MODEL"
  ollama pull "$MODEL"
fi

echo "Bootstrap complete."