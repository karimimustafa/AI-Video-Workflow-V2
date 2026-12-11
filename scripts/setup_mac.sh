#!/usr/bin/env bash
# One-time setup on an Apple Silicon Mac. Run from the repository folder:
#   bash scripts/setup_mac.sh
# Installs Pixi (Homebrew, if missing) and builds the environment from pixi.lock: Python, ffmpeg and every Python
# package at the locked versions, hashes checked. Installs Ollama (if missing) with Homebrew, pulls the two
# models named in config/settings.toml, and runs `videoflow check`.
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ "$(uname -s)" != "Darwin" || "$(uname -m)" != "arm64" ]]; then
  echo "This script is for Apple Silicon Macs."
  exit 1
fi
MACOS_MAJOR="$(sw_vers -productVersion | cut -d. -f1)"
if (( MACOS_MAJOR < 15 )); then
  echo "macOS 15 (Sequoia) or newer is needed: the locked packages (OpenCV, PyTorch, MLX) are built for it. This Mac has $(sw_vers -productVersion)."
  exit 1
fi

if ! command -v brew >/dev/null; then
  echo "Homebrew is needed first: https://brew.sh (one command in Terminal), then run this script again."
  exit 1
fi

# 1. Pixi (Homebrew; pixi.toml requires 0.86.0 or newer).
command -v pixi >/dev/null || brew install pixi

# 2. The environment, exactly as locked. --locked stops if pixi.toml and pixi.lock disagree.
pixi install --locked

# 3. Ollama runs as a background app, outside Pixi.
command -v ollama >/dev/null || brew install ollama
if ! curl -s -o /dev/null http://localhost:11434/api/tags; then
  brew services start ollama 2>/dev/null || (ollama serve >/tmp/ollama.log 2>&1 &)
  for _ in $(seq 1 20); do curl -s -o /dev/null http://localhost:11434/api/tags && break; sleep 1; done
fi

read -r TRANSLATOR REVIEWER < <(pixi run --locked python -c "from videoflow import settings; s = settings.load(); print(s.get('models', 'translator'), s.get('models', 'reviewer'))")
ollama pull "$TRANSLATOR"
ollama pull "$REVIEWER"

[[ -f .env ]] || cp .env.example .env
echo
echo "The first transcription downloads the Whisper turbo weights (about 1.6 GB) from Hugging Face."
pixi run --locked check || true
