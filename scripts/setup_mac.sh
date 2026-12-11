#!/usr/bin/env bash
# One-time setup on an Apple Silicon Mac. Run from the repository folder:
#   bash scripts/setup_mac.sh
# Installs (with Homebrew) Python 3.12, ffmpeg and Ollama when missing, creates .venv, installs the locked Python
# packages (exact versions, hashes checked), pulls the two models named in config/settings.toml, runs `videoflow check`.
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ "$(uname -s)" != "Darwin" || "$(uname -m)" != "arm64" ]]; then
  echo "This script is for Apple Silicon Macs. Elsewhere: python3 -m venv .venv && .venv/bin/pip install -e '.[torch]'"
  exit 1
fi
MACOS_MAJOR="$(sw_vers -productVersion | cut -d. -f1)"
if (( MACOS_MAJOR < 14 )); then
  echo "macOS 14 (Sonoma) or newer is needed: the locked PyTorch and MLX packages are built for it. This Mac has $(sw_vers -productVersion)."
  exit 1
fi
if ! command -v brew >/dev/null; then
  echo "Homebrew is needed first: https://brew.sh (one command in Terminal), then run this script again."
  exit 1
fi

for pkg in python@3.12 ffmpeg; do
  brew list "$pkg" >/dev/null 2>&1 || brew install "$pkg"
done
if ! command -v ollama >/dev/null; then
  brew install ollama
fi
# Start the Ollama server if it is not answering yet (the Ollama app does this too).
if ! curl -s -o /dev/null http://localhost:11434/api/tags; then
  brew services start ollama || (ollama serve >/tmp/ollama.log 2>&1 &)
  for _ in $(seq 1 20); do curl -s -o /dev/null http://localhost:11434/api/tags && break; sleep 1; done
fi

PY="$(brew --prefix python@3.12)/bin/python3.12"
[[ -d .venv ]] || "$PY" -m venv .venv
# Exact versions with checked hashes (requirements/mac.txt), then videoflow itself without touching them.
.venv/bin/python -m pip install --require-hashes --no-deps -r requirements/mac.txt
.venv/bin/python -m pip install --no-deps --no-build-isolation -e .

read -r TRANSLATOR REVIEWER < <(.venv/bin/python -c "from videoflow import settings; s = settings.load(); print(s.get('models', 'translator'), s.get('models', 'reviewer'))")
ollama pull "$TRANSLATOR"
ollama pull "$REVIEWER"

[[ -f .env ]] || cp .env.example .env
echo
echo "The first transcription downloads the Whisper turbo weights (about 1.6 GB) from Hugging Face."
.venv/bin/videoflow check || true
