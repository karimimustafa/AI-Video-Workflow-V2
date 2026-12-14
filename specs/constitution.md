# Constitution

The principles every spec, plan and change in this repository respects. A spec that needs to break one says
so explicitly and is approved by a person first.

1. **Footage and text stay local.** Partner footage, transcripts and subtitles are processed only by
   open-weight models running on machines we control. No commercial AI services, no hosted model APIs, no
   `:cloud` models. Network calls to the team's own non-AI systems for job tracking and delivery (Trello,
   Reach Engine) carry job data and finished outputs only.
2. **Known model sources, checked licences.** Whisper weights are OpenAI's release (on Apple Silicon in the
   MLX conversion published on Hugging Face, see spec 001); Gemma 3 comes from the official Ollama library under
   Google's Gemma Terms of Use; YuNet comes from opencv_zoo (MIT). Licences are checked
   before production use.
3. **One language model.** Gemma 3 does every text step: master review, translation, rule fixes,
   translation checks and editorial (spec 005). One model family keeps local runs and a later move to
   Amazon Bedrock (which offers Gemma 3) the same; that move needs principle 1 revisited first.
4. **The team's rules win.** `house_rules/` holds the video team's languages, glossary, subtitle limits and
   burn style. They change only with the team's approval; code follows them.
5. **Code owns structure, models own wording.** Cuts, timecodes, block counts, colours, file names,
   validation and rendering are deterministic code. Every model answer is parsed and checked before use,
   and a change that fails the check is not applied.
6. **A person reviews everything.** Every job ends as `needs review` with a `review.md` listing what the
   models changed, what they suggested and every rule warning. Nothing is published or delivered automatically.
7. **Never lose work.** A failed step deletes nothing; re-runs continue from the last finished step.
8. **Tested without models.** Every feature has tests that run with fakes for Whisper and Ollama and
   synthetic media; they pass before merge, and `tools/spec_coverage.py` maps every criterion to a test.
9. **Small, reversible steps.** One spec per feature, small commits that name the spec.
10. **Plain outputs.** Outputs keep the video team's folder layout and names (`legendas/`, `_legendado`).
