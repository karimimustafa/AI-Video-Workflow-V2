# 002: Locked dependencies and security checks

Status: Implemented. FR-001, FR-003, FR-004 and FR-005 are superseded by spec 003 (Pixi); FR-002 stands.
Owner: Mustafa Karimi
Related: 001

## Problem

Before the first setup on the company Mac, installs must be repeatable and verifiable: unpinned packages can
change between machines or be tampered with on the way. The code and every package also need a security scan,
and those scans must keep running on every change.

## Requirements

- **FR-001** Direct dependencies are pinned to exact stable versions in `pyproject.toml`. Hashed lock files list
  every transitive package: `requirements/mac.txt` (Apple Silicon, Python 3.12, macOS 14+), `requirements/ci.txt`
  (Linux tests) and `requirements/dev.txt` (pip-audit, bandit). No pre-releases.
- **FR-002** The Ollama address must be http(s) on this machine (loopback). Another machine is allowed only with
  `[models] ollama_remote_ok = true`. Checked when settings load and in every Ollama call.
- **FR-003** CI installs only from the hashed locks, pins GitHub Actions to commit SHAs, and runs pip-audit on all
  three lock files and bandit on the code.
- **FR-004** `videoflow check` reports installed packages that differ from the lock, and a macOS older than 14.
- **FR-005** `scripts/setup_mac.sh` refuses macOS older than 14 and installs with `--require-hashes` from the lock.

## Acceptance criteria

- **AC-001** Superseded by spec 003. Was: (FR-001) Every lock entry is an exact, non-pre-release pin with hashes; pyproject pins match the locks. Checked by: `tests/test_security.py`.
- **AC-002** (FR-002) Local addresses pass; file:, other schemes and remote hosts are refused unless allowed. Checked by: `tests/test_security.py`.
- **AC-003** Superseded by spec 003. Was: (FR-003) CI actions pinned to commit SHAs; installs use `--require-hashes`; pip-audit and bandit run. Checked by: `tests/test_security.py`.
- **AC-004** Superseded by spec 003. Was: (FR-004) The lock comparison names each differing or missing package. Checked by: `tests/test_security.py`.
- **AC-005** Superseded by spec 003. Was: (FR-005) Manual: on the Mac, `bash scripts/setup_mac.sh` installs from the lock and `videoflow check` shows "Python packages match the lock".

## Results on 11 Dec 2026

- pip-audit (PyPI advisory database) on `mac.txt` (37 packages), `ci.txt` (2) and `dev.txt` (33): no known vulnerabilities.
  The OSV database could not be reached from the build environment; CI uses the same PyPI database.
- bandit 1.9.4 on `src`, `tools`, `scripts`: 0 issues after fixes. Fixed: Ollama `urlopen` calls could follow
  `file:` or remote URLs from settings (now checked: FR-002); `sysctl` called by partial path (now absolute).
  Skipped with reasons in `pyproject.toml`: B404/B603 (subprocess with argument lists, no shell, ffmpeg resolved
  with `shutil.which`, input files checked to exist).
- Secret scan (detect-secrets): no secrets. The only hits are Trello list and field IDs in
  `config/trello_board.json` (24-character hex object IDs, not credentials).
- Tests: all pass on Python 3.12 with the exact `ci.txt` versions (numpy 2.5.5, opencv-python-headless 5.1.0.95).

## Out of scope

Pinning Homebrew packages and Ollama model digests (see `requirements/README.md`); a lock for the non-Mac `torch` extra.

## Open questions

- [ ] Record the Ollama model digests after the first pull on the Mac and check them in `videoflow check`? (Mustafa)
