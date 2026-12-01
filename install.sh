#!/usr/bin/env sh
set -eu

REPO="kayceelyoDev/Affy"
IMAGE="ghcr.io/kayceelyodev/affy:latest"
DEFAULT_PORT=18091
USE_DOCKER=0
NO_RUN=0
DEMO_FLAG=""
PORT="$DEFAULT_PORT"

while [ "$#" -gt 0 ]; do
  case "$1" in
    --docker) USE_DOCKER=1 ;;
    --no-run) NO_RUN=1 ;;
    --demo) DEMO_FLAG="--demo" ;;
    --port)
      shift
      PORT="${1:-$DEFAULT_PORT}"
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
  shift
done

is_port_busy() {
  p="$1"
  if command -v lsof >/dev/null 2>&1; then
    lsof -iTCP:"$p" -sTCP:LISTEN >/dev/null 2>&1
    return $?
  elif command -v ss >/dev/null 2>&1; then
    ss -ltn | grep -q ":${p} "
    return $?
  fi
  return 1
}

pick_free_port() {
  p="$1"
  max=$((p + 100))
  while [ "$p" -lt "$max" ]; do
    if ! is_port_busy "$p"; then
      echo "$p"
      return 0
    fi
    p=$((p + 1))
  done
  echo "$1"
}

if [ "$USE_DOCKER" -eq 1 ]; then
  if ! command -v docker >/dev/null 2>&1; then
    echo "Docker is not installed. Re-run without --docker for native installation." >&2
    exit 1
  fi
  if ! docker info >/dev/null 2>&1; then
    echo "Docker daemon is not running. Start Docker Desktop / Docker Engine and retry." >&2
    exit 1
  fi
  FREE_PORT="$(pick_free_port "$PORT")"
  echo "Pulling $IMAGE..."
  docker pull "$IMAGE"
  if docker ps -a --format '{{.Names}}' | grep -qx "affy"; then
    echo "Replacing existing 'affy' container (preserving affy_data volume)..."
    docker rm -f affy >/dev/null
  fi
  docker run -d \
    --name affy \
    --restart unless-stopped \
    -p "127.0.0.1:${FREE_PORT}:8091" \
    -v affy_data:/app/data \
    "$IMAGE" >/dev/null
  echo ""
  echo "Affy is running at: http://127.0.0.1:${FREE_PORT}"
  echo "Manage container: docker logs -f affy | docker stop affy | docker start affy"
  exit 0
fi

# Native Dockerless install via uv
if ! command -v uv >/dev/null 2>&1; then
  echo "Installing uv package manager..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
fi

if ! command -v uv >/dev/null 2>&1; then
  echo "Could not locate uv after installation. Add ~/.local/bin to PATH and retry." >&2
  exit 1
fi

WHEEL_URL=""
if command -v curl >/dev/null 2>&1; then
  RELEASE_JSON="$(curl -fsSL "https://api.github.com/repos/${REPO}/releases/latest" 2>/dev/null || true)"
  WHEEL_URL="$(printf '%s' "$RELEASE_JSON" | grep -oE 'https://[^"]+\.whl' | head -n 1 || true)"
fi

echo "Installing Affy (Python 3.12 isolated environment)..."
if [ -n "$WHEEL_URL" ]; then
  uv tool install --python 3.12 --force "$WHEEL_URL"
else
  uv tool install --python 3.12 --force "git+https://github.com/${REPO}.git"
fi

export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
AFFY_BIN="$(command -v affy || true)"
if [ -z "$AFFY_BIN" ] && [ -x "$HOME/.local/bin/affy" ]; then
  AFFY_BIN="$HOME/.local/bin/affy"
fi

if [ -z "$AFFY_BIN" ]; then
  echo "Affy installed, but 'affy' was not found on PATH. Open a new terminal and run: affy"
  exit 0
fi

echo ""
echo "Affy installed successfully!"
echo "Next time, just run: affy"

if [ "$NO_RUN" -eq 0 ]; then
  exec "$AFFY_BIN" --port "$PORT" $DEMO_FLAG
fi
