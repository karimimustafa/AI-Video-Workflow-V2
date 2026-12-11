# Locked dependencies (spec 002)

Every Python package is pinned to an exact version with SHA-256 hashes, so installs are repeatable and a
tampered download is refused.

| File | For | Install with |
| --- | --- | --- |
| `mac.txt` | Apple Silicon Mac, Python 3.12, macOS 14+ (videoflow + MLX Whisper) | `scripts/setup_mac.sh` |
| `ci.txt` | Tests on Linux, Python 3.12 (no Whisper) | `pip install --require-hashes --no-deps -r requirements/ci.txt` |
| `dev.txt` | Security tools: pip-audit, bandit (any platform) | `pip install --require-hashes --no-deps -r requirements/dev.txt` |

Direct dependencies are pinned in `pyproject.toml`; the lock files add every transitive package.
`videoflow check` reports any installed package that differs from the lock.

## Updating

1. Change the version in `pyproject.toml` (or `dev.in`) to a stable release (no alpha, beta or rc).
2. Regenerate the locks with [uv](https://docs.astral.sh/uv/):

```
MACOSX_DEPLOYMENT_TARGET=14.0 uv pip compile pyproject.toml --extra mac --python-platform aarch64-apple-darwin \
    --python-version 3.12 --generate-hashes --no-header --upgrade -o requirements/mac.txt
uv pip compile pyproject.toml --python-platform x86_64-unknown-linux-gnu --python-version 3.12 \
    --generate-hashes --no-header --upgrade -o requirements/ci.txt
uv pip compile requirements/dev.in --universal --python-version 3.12 --generate-hashes --no-header --upgrade \
    -o requirements/dev.txt
```

3. Audit and test before committing:

```
for f in requirements/mac.txt requirements/ci.txt requirements/dev.txt; do
  pip-audit -r "$f" --disable-pip --require-hashes
done
bandit -c pyproject.toml -r src tools scripts
python -m unittest discover -s tests -t .
```

Note: `--upgrade` matters. Without it uv keeps the versions already in the output file.

## Not covered by these locks

- Homebrew tools (Python 3.12, ffmpeg, Ollama): Homebrew installs its current stable release. `videoflow check`
  shows what is installed.
- Ollama models are pulled by tag (`translategemma:12b`, `gemma3:12b`); `ollama list` shows the digest in use.
- The `torch` extra (openai-whisper for non-Mac machines) is pinned in `pyproject.toml` but has no lock file;
  the Mac does not use it.
