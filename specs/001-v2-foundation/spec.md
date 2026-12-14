# 001: v2 foundation: Apple Silicon, two-model setup, Trello worker

Status: Implemented, awaiting review and the manual checks AC-013 and AC-014 on the company Mac.
The two-model setup (translator TranslateGemma + reviewer Gemma: FR-001 roles, FR-005, AC-005) is superseded
by spec 005: Gemma 3 does every text step.
Owner: Mustafa Karimi
Related: v1 repository `AI-Video-Workflow` (reference only, no code imported); project notes "Trello + Reach
Engine integration plan"

## Problem

v1 ran on a Windows laptop (RTX 5060, 8 GB) that cannot reach the staging Trello board or Reach Engine, used
one small model (qwen3.5:4b) for both translation and rule checks, and had grown by accretion (one 370-line
script, `--reuse` and `--burn-only` flags for resuming). v2 runs on the company Mac (M1 Max, 32 GB), which
can reach staging. It splits the language work between a translation model and a rules model and is
organised as a package with explicit, resumable steps and a Trello worker.

## Requirements

- **FR-001** Models per role come from `config/settings.toml` (overridable per machine in the git-ignored
  `settings.local.toml`): `translator` (default `translategemma:12b`) and `reviewer` (default `gemma3:12b`),
  plus Ollama host, context size and keep-alive. Cloud models are refused at load time and in the client.
- **FR-002** The video team's rules load from `house_rules/` (same three files as v1, unchanged), are
  validated with errors naming the file and key, and their version hash is written into every report.
- **FR-003** Whisper runs behind one interface with two backends: `mlx-whisper` on Apple Silicon (default
  there) and `openai-whisper` elsewhere. The full source video is transcribed once and cached by content
  hash; language is detected on the cut and restricted to the house languages.
- **FR-004** The master is built from the words inside the cut (house limits: 2 lines, 40/42 characters,
  1-6 s, pause > 0.8 s splits). The reviewer fixes names, terms and punctuation; a change that does not fit
  the block or rewrites too much is listed, not applied. Journalist questions are marked only with `--questions`.
- **FR-005** Translation uses TranslateGemma's trained prompt (in settings) and nothing else: blocks go one
  per line in batches of 8; when the line count does not match, each block is translated alone. Timecodes
  and question colours always come from the master; typography and wrapping are applied in code.
- **FR-006** The reviewer rewrites translated blocks that break a rule (too long, above the hard reading
  speed, a required name or a master number missing). A rewrite is applied only when it removes a problem
  without adding one; blocks it cannot fix are listed.
- **FR-007** Every SRT is checked against the house rules (errors and warnings). The reviewer suggests
  translation fixes per block without changing anything. The team's validator runs when present.
- **FR-008** Editorial: a title and a 25-45-word description per language, checked in code, up to 3 retries.
- **FR-009** Outputs per job: horizontal 1920x1080, vertical 1080x1920 and 4:5 1080x1350; narrow formats
  crop to follow the speaker per shot (YuNet). Jobs without subtitles render clean versions. Encoder:
  `auto` (NVENC when present, else libx264 CRF 18), `libx264` or `videotoolbox` (bitrate-based), with
  libx264 as the fallback.
- **FR-010** A job runs as steps (transcribe, cut, master, translate, check, editorial, render). Finished
  steps are recorded in `report.json`; a re-run continues, `--redo STEP` reruns from a step; a failure
  records the step and error and deletes nothing.
- **FR-011** Trello: the board map (`config/trello_board.json`, staging IDs from v1's analysis) is checked
  against the board; cards become job requests with a status (ready, waiting, needs_input, out_of_scope)
  and reasons; credentials travel in the Authorization header only. Card comments are possible only when
  `allow_writes = true` and the run passes `--write`; POSTs are never retried.
- **FR-012** Worker: one pass takes the top-most ready card not yet in the SQLite ledger, finds the source
  as `<paths.media>/<asset id>.<ext>` (until Reach Engine fetch exists), is a dry run unless `--go`, records
  claimed/done/failed, and composes the card comment.
- **FR-013** `videoflow check` reports what is missing on the machine, each line with the fix.
- **FR-014** `scripts/setup_mac.sh` installs everything on an Apple Silicon Mac and pulls the configured models.

## Acceptance criteria

- **AC-001** (FR-001) Settings give the two roles and per-machine overrides; cloud models are refused; the
  translator gets one plain user message, the reviewer a system message and a JSON schema. Checked by: `tests/test_foundation.py`.
- **AC-002** (FR-002) House rules load, tag languages, and a broken file names file and key. Checked by: `tests/test_foundation.py`.
- **AC-003** (FR-003) Backend chosen by platform and settings; detection restricted to house languages; a
  second cut of the same video reuses the transcript. Checked by: `tests/test_foundation.py`, `tests/test_pipeline.py`.
- **AC-004** (FR-004) Blocks follow the house limits; corrections applied or rejected as specified; questions
  only when enabled. Checked by: `tests/test_text.py`, `tests/test_pipeline.py`.
- **AC-005** Superseded by spec 005. Was: (FR-005) The translator prompt has no house rules; one call per batch; a line-count mismatch
  falls back to single blocks; timecodes and colours from the master. Checked by: `tests/test_text.py`.
- **AC-006** (FR-006) A fix that removes the problem is applied; one that drops a required name is not and is
  listed. Checked by: `tests/test_text.py`.
- **AC-007** (FR-007) Checks report the specified errors and warnings; suggestions change nothing; an
  unreadable reviewer answer is reported. Checked by: `tests/test_text.py`, `tests/test_pipeline.py`.
- **AC-008** (FR-008) Editorial passes the word-count, title and Liverpool FC checks or lists the problems. Checked by: `tests/test_text.py`.
- **AC-009** (FR-009) All three formats render at the right size; clean versions for language-free jobs;
  encoder order as specified; shot planning holds the crop per shot. Checked by: `tests/test_video.py`, `tests/test_pipeline.py`.
- **AC-010** (FR-010) A re-run does nothing new; `--redo render` reruns only render; a failed step keeps the
  earlier outputs and the next run continues from it. Checked by: `tests/test_pipeline.py`.
- **AC-011** (FR-011) Card statuses and reasons, timecode forms, board check, header auth, gated and
  unretried comments. Checked by: `tests/test_trello.py`, `tests/test_pipeline.py`.
- **AC-012** (FR-012) Missing media reported; dry run changes nothing; `--write` refused without
  `allow_writes`; `--go` runs the job to `needs review`; the card is not taken twice. Checked by: `tests/test_pipeline.py`.
- **AC-013** (FR-003, FR-005, FR-006, FR-009) Manual: on the M1 Max, one public press-conference clip runs end to end with mlx-whisper and gemma3:12b; review the six SRTs, the 16:9 and 9:16 videos and the timings in report.json.
- **AC-014** (FR-013, FR-014) Manual: on a fresh Mac account, `bash scripts/setup_mac.sh` ends with `videoflow check` reporting Ready (font optional).

## Out of scope

Reach Engine fetch and delivery; bumpers and watermark; the language-free match-action crop that follows the
ball; posting card comments on the production board; translation-quality evaluation against past Trint SRTs.

## Open questions

- [ ] Company approval to install and run this on the company Mac, and for staging access (Valery / infra).
- [ ] Constitution 2: are the MLX-converted Whisper weights (`mlx-community/whisper-large-v3-turbo`, converted
      from OpenAI's release) acceptable, or should they be converted in-house from OpenAI's files? (Mustafa / team)
- [ ] Gemma Terms of Use acceptable for this use (Gemma 3). (company)
- [ ] Confirm the Ollama tag `gemma3:12b` on the Mac. (Mustafa, on the Mac)
- [ ] 4:5 house style: v2 uses the vertical subtitle settings (26 characters, 12% margin). (video team)
- [ ] VideoToolbox quality: is 12 Mb/s enough, or keep libx264 CRF 18 as the default? (video team)
- [ ] Timecode format on cards: HH:MM:SS or MM:SS:FF. (video team)
