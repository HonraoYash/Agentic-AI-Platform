#!/usr/bin/env bash
# dev.sh — one-command dev environment
# Usage:  ./dev.sh          → kill stale processes, start backend + frontend
#         ./dev.sh stop     → kill everything cleanly
#         ./dev.sh restart  → stop then start

set -e

BACKEND_PORT=8000
FRONTEND_PORT=5173
ROOT="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="$ROOT/backend"
FRONTEND_DIR="$ROOT/frontend"

# ── helpers ───────────────────────────────────────────────────────────────────
kill_port() {
  local port=$1
  local pids
  pids=$(lsof -ti :"$port" 2>/dev/null || true)
  if [ -n "$pids" ]; then
    echo "  Killing process(es) on :$port → PIDs $pids"
    echo "$pids" | xargs kill -9 2>/dev/null || true
    sleep 0.4
  fi
}

stop_all() {
  echo "Stopping dev servers…"
  kill_port $BACKEND_PORT
  kill_port $FRONTEND_PORT
  # Also kill any suspended jobs from this shell session
  pkill -f "uvicorn main:app" 2>/dev/null || true
  pkill -f "vite"             2>/dev/null || true
  echo "Done."
}

start_all() {
  echo ""
  echo "══════════════════════════════════════════"
  echo "  Agentic AI Platform — dev environment"
  echo "══════════════════════════════════════════"

  # ── Backend ──────────────────────────────────────────────────────────────
  echo ""
  echo "▶  Backend  →  http://localhost:$BACKEND_PORT"
  cd "$BACKEND_DIR"
  # Activate venv if it exists
  if [ -f "venv/bin/activate" ]; then
    source venv/bin/activate
  fi
  uvicorn main:app --reload --port $BACKEND_PORT &
  BACKEND_PID=$!

  # Give uvicorn a moment to bind before starting frontend
  sleep 1.5

  # ── Frontend ─────────────────────────────────────────────────────────────
  echo ""
  echo "▶  Frontend →  http://localhost:$FRONTEND_PORT"
  cd "$FRONTEND_DIR"
  npm run dev &
  FRONTEND_PID=$!

  echo ""
  echo "Both servers running. Press Ctrl+C to stop everything."
  echo ""

  # ── Graceful shutdown on Ctrl+C ──────────────────────────────────────────
  trap 'echo ""; echo "Shutting down…"; kill $BACKEND_PID $FRONTEND_PID 2>/dev/null; exit 0' INT TERM

  wait $BACKEND_PID $FRONTEND_PID
}

# ── entry point ───────────────────────────────────────────────────────────────
case "${1:-start}" in
  stop)
    stop_all
    ;;
  restart)
    stop_all
    sleep 0.5
    start_all
    ;;
  start|*)
    stop_all
    start_all
    ;;
esac
