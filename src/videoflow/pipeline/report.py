"""review.md: what a person must look at before anything is delivered."""
from __future__ import annotations


def _cell(s) -> str:
    return str(s).replace("|", "/").replace("\n", " ")


def review_markdown(rep: dict) -> str:
    job = rep.get("job", {})
    models = rep.get("models", {})
    L = [f"# Review: {job.get('name', '?')}", "",
         f"Status: **{rep.get('status')}**" + (f" (failed at {rep['failed_step']}: {rep.get('error')})" if rep.get("failed_step") else ""),
         "",
         f"Source: {job.get('video', '?').split('/')[-1]} {job.get('start')}s to {job.get('end')}s | "
         f"spoken language: **{rep.get('master_language', '?')}** | rules {rep.get('rules_version')}",
         "Models: " + ", ".join(f"{role} {m['model']} ({m['calls']} calls, {m['seconds']}s)" for role, m in models.items()),
         ""]
    if job.get("card"):
        L += [f"Trello card: {job['card'].get('url', job['card'].get('id'))}", ""]
    t = rep.get("transcript")
    if t:
        L += [f"Transcript: {'reused' if t['cached'] else 'made'} with Whisper ({t['backend']}, {t['device']}), "
              f"language {t['language']}", ""]
    m = rep.get("master_review")
    if m:
        L += ["## Master", ""]
        L += [f"Journalist questions (yellow): {', '.join(map(str, m['questions'])) or 'none'}"
              + (f"; not marked: {', '.join(map(str, m['questions_dropped']))}" if m.get("questions_dropped") else "")
              if m.get("questions_enabled") else "Journalist questions: not marked (use --questions for press conferences)", ""]
        if m["corrections"]:
            L += ["Corrections applied:", "", "| Block | Before | After | Reason |", "| --- | --- | --- | --- |"]
            L += [f"| {c['block']} | {_cell(c['before'])} | {_cell(c['after'])} | {_cell(c['reason'])} |" for c in m["corrections"]]
            L.append("")
        if m["rejected"]:
            L += ["Changes NOT applied (check by ear):", "", "| Block | Current | Suggested | Why |", "| --- | --- | --- | --- |"]
            L += [f"| {c['block']} | {_cell(c['before'])} | {_cell(c['after'])} | {_cell(c['reason'])} |" for c in m["rejected"]]
            L.append("")
        if m["doubtful"]:
            L += ["Doubtful words:", ""] + [f"- block {d['block']}: **{d['word']}** {d['note']}" for d in m["doubtful"]] + [""]
    for lang, e in rep.get("languages", {}).items():
        L += [f"## {lang}: {e.get('file')}", ""]
        if "errors" in e:
            L += [f"House rules: {e['errors']} errors, {e['warnings']} warnings"] + [f"- {x}" for x in e.get("issues", [])]
        fx = e.get("rule_fixes") or {}
        if fx.get("fixed"):
            L += ["", "Rewritten by the reviewer model to meet a rule:", "", "| Block | Translation | Now | Problem |", "| --- | --- | --- | --- |"]
            L += [f"| {f['block']} | {_cell(f['before'])} | {_cell(f['after'])} | {', '.join(f['problems'])} |" for f in fx["fixed"]]
        if e.get("translated_alone"):
            L += ["", f"Translated block by block (batch answer did not line up): {', '.join(map(str, e['translated_alone']))}"]
        if e.get("suggestions"):
            L += ["", "Reviewer suggestions (nothing changed):", "", "| Block | Type | Problem | Suggestion | Accept? |",
                  "| --- | --- | --- | --- | --- |"]
            L += [f"| {s['block']} | {s['type']} | {_cell(s['problem'])} | {_cell(s['suggestion'])} | [ ] |" for s in e["suggestions"]]
        L.append("")
    if rep.get("editorial"):
        L += ["## Editorial", ""] + [f"- {l}: {e['words']} words" + (f" ({'; '.join(e['problems'])})" if e["problems"] else "")
                                    for l, e in rep["editorial"].items()] + [""]
    if rep.get("team_validator"):
        L += ["## Team validator", "", "```", *rep["team_validator"]["output"], "```", ""]
    if rep.get("videos"):
        L += ["## Videos", ""] + [f"- {v['file']} ({v['size_mb']} MB, {v['encoder']})" for v in rep["videos"].values()]
        if rep.get("thumbnail"):
            L.append(f"- {rep['thumbnail']} (clean frame)")
        L += ["", "Check the stills in `_work/`: speaker inside the crop, at most 2 subtitle lines, nothing cut off.", ""]
    return "\n".join(L)
