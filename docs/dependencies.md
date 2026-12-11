# Dependencies (spec 003)

Everything videoflow runs on, except Ollama, comes from one lock file: `pixi.lock`.

| What | Where it is pinned | Source |
| --- | --- | --- |
| Python 3.12.16 | `pixi.toml` | conda-forge (conda.anaconda.org) |
| ffmpeg 9.1.0, GPL build (x264, libass) | `pixi.toml` | conda-forge |
| numpy 2.5.5, opencv-python-headless 5.1.0.95 | `pyproject.toml` (videoflow's own requirements) | PyPI |
| mlx-whisper 0.4.3 (Mac only) | `pixi.toml` | PyPI |
| pip-audit 2.10.1, bandit 1.9.4, PyYAML 6.0.4 (`dev` environment) | `pixi.toml` | PyPI |
| every indirect package | `pixi.lock`, with sha256 | |
| Ollama and its models | not locked: Homebrew, `ollama pull <tag>` | |

Platforms: `osx-arm64` (macOS 14 or newer) and `linux-64` (CI).
Environments: `default` (run the workflow) and `dev` (adds the security tools).

## Daily use

```
pixi install --locked        # build or repair the environment exactly as locked
pixi run check               # machine check, including "Python packages match pixi.lock"
pixi run videoflow run ...   # or: pixi shell, then videoflow ...
```

`--locked` stops with an error if `pixi.toml` and `pixi.lock` disagree, instead of quietly re-resolving.

## Updating a version

1. Change the exact pin (`==x.y.z`, stable releases only) in `pixi.toml`, or in `pyproject.toml` for numpy and
   opencv-python-headless.
2. `pixi lock` (or `pixi update <package>`), then review the diff of `pixi.lock`.
3. `pixi run -e dev security` and `pixi run test` must pass. CI runs both on every push.
4. Commit `pixi.toml`, `pyproject.toml` and `pixi.lock` together.

## Security checks

- `pixi run -e dev audit`: every package in the lock must have a sha256; pip-audit checks all PyPI packages
  in the lock against the PyPI advisory database. Conda packages (Python, ffmpeg and their native libraries)
  are listed; no scanner covers them, so review their changes when the lock changes.
- `pixi run -e dev bandit`: static security scan of the code (`[tool.bandit]` in `pyproject.toml` lists the
  two skipped checks and why).
- The channel is `https://conda.anaconda.org/conda-forge`, and the conda-to-PyPI name map is off
  (`conda-pypi-map = false`): only Python and ffmpeg come from conda-forge, no Python packages.
