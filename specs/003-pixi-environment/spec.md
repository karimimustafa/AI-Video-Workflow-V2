# 003: One locked environment with Pixi

Status: Implemented, awaiting review (AC-006 manual on the Mac)
Owner: Mustafa Karimi
Related: 002 (replaces its pip lock files; its local-only Ollama rule stands)

## Problem

Spec 002 locked the Python packages, but Python itself and ffmpeg still came from Homebrew at whatever version
was current. An ffmpeg update could change how subtitles are burned in or how video is encoded without anyone
noticing. Pixi locks Python, ffmpeg and every Python package together, for the Mac and for CI, in one file.

## Requirements

- **FR-001** `pixi.toml` pins exact versions: Python 3.12.16 and ffmpeg 9.1.0 (GPL build: x264 and libass)
  from conda-forge through `conda.anaconda.org`; mlx-whisper 0.4.3 on the Mac; pip-audit, bandit and PyYAML in
  the `dev` environment; videoflow from this checkout with its pins from `pyproject.toml`. `pixi.lock`
  records every package (conda and PyPI, `osx-arm64` with macOS 15+ and `linux-64`) with its sha256.
- **FR-006** Every PyPI package in the lock is a ready-made wheel that runs on the minimum macOS; nothing is
  compiled during install. (Added after the first Mac setup tried to compile OpenCV 5.1.0.95, which ships
  macOS 15+ wheels only, because the lock then targeted macOS 14.)
- **FR-002** `pixi run -e dev audit` (`tools/audit_lock.py`) fails when a locked package has no hash and runs
  pip-audit on every PyPI package in the lock; conda packages are listed for review.
- **FR-003** CI installs with `setup-pixi` (pinned commit, Pixi 0.86.0, `locked: true`) and runs tests,
  spec coverage and `security` (audit + bandit) with `--locked`. `scripts/setup_mac.sh` uses only Homebrew
  (Pixi, Ollama) and `pixi install --locked`; no piped install scripts.
- **FR-004** `videoflow check` reports when it runs outside the Pixi environment, when ffmpeg is not the locked
  one, and when an installed Python package differs from `pixi.lock`.
- **FR-005** The `requirements/` lock files of spec 002 are removed (one source of truth).

## Acceptance criteria

- **AC-001** (FR-001, FR-005) Every lock entry except videoflow has a sha256; no PyPI pre-releases; the pins in
  `pixi.toml` are exact and the channel is conda.anaconda.org; pyproject pins equal the locked versions;
  ffmpeg is the GPL build; quoted versions in the lock are read correctly. Checked by: `tests/test_security.py`.
- **AC-002** (FR-002) The audit tool finds no unhashed package and builds hashed requirements without videoflow. Checked by: `tests/test_security.py`.
- **AC-003** (FR-003) CI actions pinned to commit SHAs, `locked: true`, three `pixi run --locked` steps including
  security; the setup script uses `pixi install --locked` and no piped installer. Checked by: `tests/test_security.py`.
- **AC-004** (FR-004) The lock comparison reads `pixi.lock` and names a differing package. Checked by: `tests/test_security.py`.
- **AC-007** (FR-006) The lock holds no source packages and no Mac wheel needs a newer macOS than the declared minimum. Checked by: `tests/test_security.py`.
- **AC-005** (FR-003) Manual: GitHub CI passes after the push (test and security steps).
- **AC-006** (FR-003, FR-004) Manual: on the Mac, `bash scripts/setup_mac.sh` finishes and `pixi run check` shows the Pixi environment, ffmpeg from it with libass and VideoToolbox, and "Python packages match pixi.lock".

## Results on 11 Dec 2026

- `pixi.lock` (Pixi 0.86.0, lock format 7): 240 conda packages and 66 PyPI packages across both platforms and
  environments, all with sha256.
- pip-audit on the 66 PyPI packages: no known vulnerabilities. bandit: 0 issues.
- Tests: 39 passed inside the locked `dev` environment on linux-64 (Python 3.12.16, ffmpeg 9.1.0 with libass).

## Out of scope

Ollama and its models (a background app, installed with Homebrew; models pulled by tag); a vulnerability
database for conda packages.

## Open questions

- [ ] Does the conda-forge ffmpeg on osx-arm64 include VideoToolbox? (`pixi run check` on the Mac shows it; only
      needed for `encoder = "videotoolbox"`.)
- [ ] The ffmpeg build is GPL (x264). Fine for internal processing; confirm with the company if binaries are ever
      shipped to others.
