#!/usr/bin/env bash
# A voice stack for trying things out that never touches the one behind the web UI.
#
#   scripts/voice_dev.sh start     the API on :8001 and a voice worker, both on the sazon_dev database
#   scripts/voice_dev.sh stop
#
# The Docker stack's database (sazon_prod) is the one the recruiter page shows, so a test call made
# against it leaves test candidates there. This one uses the database in .env (sazon_dev) and its own
# agent name, so a call started here is never picked up by the Docker worker, or the other way round.
# Needs `docker compose up -d db` for Postgres. Logs and pids go to .dev-voice/ (ignored by git).
set -euo pipefail
cd "$(dirname "$0")/.."
dir=.dev-voice
export VOICE_AGENT_NAME=sazon-voice-dev
case "${1:-}" in
  start)
    mkdir -p "$dir"
    if grep -q '_prod' <<<"$(grep '^DATABASE_URL=' .env)"; then
      echo ".env points at a prod database; refusing to start a dev stack on it" >&2; exit 1
    fi
    nohup uv run --extra voice python -m sazon_screening.web --port 8001 >"$dir/api.log" 2>&1 &
    echo $! >"$dir/api.pid"
    nohup uv run --extra voice python -m sazon_screening.voice start >"$dir/worker.log" 2>&1 &
    echo $! >"$dir/worker.pid"
    echo "dev API on http://127.0.0.1:8001, worker '$VOICE_AGENT_NAME'; logs in $dir/"
    echo "try: uv run --extra voice python scripts/voice_caller.py"
    ;;
  stop)
    for name in api worker; do
      [ -f "$dir/$name.pid" ] && pkill -P "$(cat "$dir/$name.pid")" 2>/dev/null || true
      [ -f "$dir/$name.pid" ] && kill "$(cat "$dir/$name.pid")" 2>/dev/null || true
      rm -f "$dir/$name.pid"
    done
    echo stopped
    ;;
  *) echo "usage: $0 start|stop" >&2; exit 2 ;;
esac
