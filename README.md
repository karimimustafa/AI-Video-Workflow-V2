# AI Video Workflow v2

Football clips to reviewable, subtitled cut-downs on one Apple Silicon Mac, with local models only.

Give it a video and a cut (or let it take a card from the video team's Trello board) and it produces:

- the cut, re-encoded frame-accurately
- subtitles in pt-BR, en-GB, es, fr, de and it (`legendas/`), checked against the team's house rules
- a title and a 25-45-word description per language
- subtitled videos in 16:9, 9:16 and 4:5, with the narrow formats following the speaker's face
- `review.md`: everything a person should check before anything is delivered

## How it works

```
source video ──► Whisper (full video, cached) ──► words in the cut ──► master subtitles
                                                                         │  Gemma 3: names, terms, questions
                                                                         ▼
                                       Gemma 3: translation, one language at a time
                                                                         │  Gemma 3: rewrites blocks that break a rule
                                                                         ▼
                 house-rule checks + model suggestions + editorial ──► render 16:9 / 9:16 / 4:5 ──► review.md
```

One language model, **Gemma 3 12B** (`gemma3:12b` in Ollama), does every text step: master review,
translation (with the house rules and football glossary in its instructions), rewriting blocks that break a
rule, translation checks and editorial. Gemma 3 is also offered on Amazon Bedrock, where the workflow is
planned to run later.

Every model answer is checked in code before it is used, and timecodes, block counts and colours never come
from a model. Each job runs as resumable steps: a re-run continues where the last one stopped.

## Setup (Apple Silicon Mac)

```
git clone https://github.com/karimimustafa/AI-Video-Workflow-V2.git
cd AI-Video-Workflow-V2
bash scripts/setup_mac.sh
```

Needs macOS 15 or newer and Homebrew. The script installs Pixi and Ollama with Homebrew, builds the environment
from `pixi.lock` (Python 3.12.16, ffmpeg 9.1.0 and every Python package at exact versions, hashes checked),
pulls the model and runs `pixi run check`. See `docs/dependencies.md`. Put the licensed Formular font
files in `assets/fonts/`. With 32 GB, Gemma 3 12B and Whisper fit in memory together.

Per-machine changes go in `config/settings.local.toml` (git-ignored), for example:

```toml
[models]
llm = "gemma3:27b"           # better quality; about 17 GB, so keep unload_before_whisper = true
[video]
encoder = "videotoolbox"     # much faster renders, bitrate-based quality
```

## Use

Run every command through Pixi (`pixi run videoflow ...`), or open a shell in the environment once with
`pixi shell` and leave the prefix off:

```
pixi shell

# one job from a local video
videoflow run "presser.mp4" --in 00:10:38 --out 00:11:52 --name Arteta-Saka \
    --speaker "Mikel Arteta, Arsenal manager" --names "Bukayo Saka,Arsenal" --questions

videoflow run presser.mp4 --in 10:38 --out 11:52 --name Arteta-Saka --redo render --focus-x 0.35
videoflow run match.mp4 --in 1:02:10 --out 1:02:55 --name Goal --no-subtitles --formats vertical,4x5

# Trello (needs .env with TRELLO_API_KEY and TRELLO_TOKEN)
videoflow board                      # every card in the trigger lane and why it is or is not ready
videoflow worker                     # dry run: what the worker would take next
videoflow worker --go                # run it (source from media/<asset id>.mp4 until Reach Engine fetch exists)
videoflow ledger                     # cards already taken; --release CARD_ID to allow a retry
```

Outputs go to `output/<job>/`: `<job>.mp4`, `legendas/`, `horizontal/`, `vertical/`, `4x5/`,
`<job>_editorial.md`, `report.json`, `review.md`. Jobs always end as **needs review**.

## Development

```
pixi run test                 # tests
pixi run coverage             # every acceptance criterion has a test
pixi run -e dev security      # pip-audit on pixi.lock + bandit on the code
```

Tests need only ffmpeg and OpenCV: Whisper and Ollama are faked. See `AGENTS.md` and `specs/`.

## Status

Spec 001 is implemented and tested with fakes. Still to do: the first real run on the Mac (AC-013), Reach
Engine fetch and delivery, bumpers and watermark, and the open questions in `specs/001-v2-foundation/spec.md`.
