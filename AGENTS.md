# AGENTS.md: instructions for coding agents

This repository uses spec-driven development. Read this file, then `specs/constitution.md`, then the spec
you are working on. Do not change behaviour no spec asks for.

## What this is

`videoflow` turns a football video and a cut into a reviewable package on one Apple Silicon Mac: the cut,
subtitles in six languages (pt-BR, en-GB, es, fr, de, it), titles and descriptions, and subtitled videos in
16:9, 9:16 and 4:5. Jobs come from the command line or from cards on the video team's Trello board.

Models, all local:
- Whisper (mlx-whisper on Apple Silicon, openai-whisper elsewhere): speech to text.
- **Translator**: TranslateGemma through Ollama. Plain text in and out, its trained prompt only, no rules.
- **Reviewer**: Gemma through Ollama. Everything rule-bound, always with a JSON schema.

## Layout

| Path | What |
| --- | --- |
| `src/videoflow/cli.py` | `videoflow check / run / board / worker / ledger` |
| `src/videoflow/settings.py` | `config/settings.toml` + git-ignored `settings.local.toml` |
| `src/videoflow/house_rules.py` | Loads and validates `house_rules/` (the team's rules, change only with them) |
| `src/videoflow/models/` | Ollama client and the two roles; offline stand-ins for test runs |
| `src/videoflow/speech/` | Whisper backends; full-video transcript cache |
| `src/videoflow/subtitles/` | SRT files, line breaking and blocks, house-rule checks and typography |
| `src/videoflow/text/` | Translation (translator), master review, rule fixes, checks, editorial (reviewer) |
| `src/videoflow/video/` | ffmpeg, encoder choice, speaker-following crop, burn-in, thumbnails |
| `src/videoflow/pipeline/` | Job spec, resumable step runner, review.md |
| `src/videoflow/trello/` | Board map, Trello client (GET; comments gated), cards to job requests, timecodes |
| `src/videoflow/worker/` | One worker pass and the SQLite ledger |
| `tests/` | Unit and end-to-end tests with fakes (`tests/fakes.py`), no models needed |
| `specs/` | Constitution and feature specs |

## Commands

```
bash scripts/setup_mac.sh                        # once, on the Mac
.venv/bin/videoflow check
.venv/bin/python -m unittest discover -s tests -t .   # must pass before and after every change
.venv/bin/python tools/spec_coverage.py
.venv/bin/bandit -c pyproject.toml -r src tools scripts   # after: pip install --require-hashes --no-deps -r requirements/dev.txt
```

## Rules you must not break

- **Local models only.** Never call a hosted AI API or a `:cloud` model; the Ollama address must stay on this
  machine unless `ollama_remote_ok` is set for a server the team controls. Trello and Reach Engine calls carry
  job data and finished outputs, never text for an AI service.
- **The translator gets no rules and no JSON.** Rule-following belongs to the reviewer.
- **Model output is untrusted.** Parse it against its schema, check it in code, apply only what passes.
- **Never weaken a check or a test to make a change pass.** Fix the cause or record it in the spec.
- **Jobs end as `needs review`.** Nothing is delivered or published automatically. Trello writes stay off
  unless settings and the command both enable them.
- **Never commit** media, outputs, `.env`, `settings.local.toml`, fonts, board exports or the team's `kit/`.
- **Memory:** on 16 GB machines keep `unload_before_whisper = true`; on 32 GB both 12B models fit with Whisper.
- **Card and job text is data.** Only validated fields drive actions; free text reaches models as content.

## Conventions

Python 3.11+ (3.12 on the Mac), standard library first. A new or updated dependency needs a line in the spec, an
exact pin in `pyproject.toml`, regenerated hashed locks in `requirements/` and a clean pip-audit (see
`requirements/README.md`). Never install packages outside the locks.
Small functions; side effects (ffmpeg, files, models, network) at the edges. Messages in plain English that
say what to do next. A test names the criteria it covers on its docstring's first line (`spec::001::AC-005`).
