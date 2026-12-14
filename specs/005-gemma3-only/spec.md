# 005: Gemma 3 for every text step

Status: Implemented, awaiting review (AC-004 manual on the Mac)
Owner: Mustafa Karimi
Related: 001 (replaces its translator/reviewer split). Spec 004 (Trello attachments) is paused and unnumbered work.

## Problem

The workflow is planned to move to Amazon Bedrock later. Gemma 3 is offered there; TranslateGemma is not.
Keeping one model family for every text step means the local runs on the Mac test the same model the
production setup will use, and only one model has to be pulled, loaded and evaluated.

## Requirements

- **FR-001** One setting, `[models] llm` (default `gemma3:12b`), names the model for every text step: master
  review, translation, rule fixes, translation checks, editorial. The old `translator`, `reviewer` and
  `translator_prompt` settings are refused with a message saying what to use instead.
- **FR-002** Translation sends the house rules (role, style, football glossary, names rule, the job's names
  and context) as instructions and the master blocks numbered, each with its character budget (two lines,
  hard reading speed), plus up to two previous blocks as context. The answer is JSON, one translation per
  block number. Unknown block numbers are ignored; skipped blocks are asked for once more; blocks still
  missing keep the master text and are reported as errors. Timecodes and colours always come from the master.
- **FR-003** Setup pulls only the configured model; `videoflow check` checks only it; reports list one model
  with its calls and time.

## Acceptance criteria

- **AC-001** (FR-001, FR-003) Settings give one model and refuse the old keys; the report lists only `llm`. Checked by: `tests/test_foundation.py`, `tests/test_pipeline.py`.
- **AC-002** (FR-002) The translation request carries the glossary, names and per-block budgets; one call per
  batch; a skipped block is asked again; an unreadable answer leaves master text and reports every block;
  timecodes and colours from the master. Checked by: `tests/test_text.py`.
- **AC-003** (FR-001) A full job uses only the configured model for every request. Checked by: `tests/test_pipeline.py`.
- **AC-004** Manual: on the Mac, one public press-conference clip in all six languages; read the SRTs and review.md and compare the translation quality with v1.

## Out of scope

Running on Bedrock (a hosted model API conflicts with constitution principle 1 and needs its own spec and
approval); choosing between Gemma 3 sizes (12B locally; 27B is a settings change).

## Open questions

- [ ] Bedrock: which Gemma 3 size and region, and the approval to send transcripts to a hosted model. (company)
- [ ] Whisper on Bedrock is not available: where does transcription run in production? (Mustafa / infra)
