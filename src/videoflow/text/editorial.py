"""Editorial text per language: one title and one 25-45-word description, written by the reviewer model and
checked in code (word count, no full stop in the title, 'Liverpool FC'). Up to three retries with the problems."""
from __future__ import annotations

import re

from ..house_rules import HouseRules

SCHEMA = {"type": "object", "required": ["title", "description"],
          "properties": {"title": {"type": "string"}, "description": {"type": "string"}}}


def problems(title: str, desc: str, liverpool: bool) -> list[str]:
    p = []
    n = len(desc.split())
    if not title.strip():
        p.append("title is empty")
    if title.strip().endswith("."):
        p.append("title must not end with a full stop")
    if not 25 <= n <= 45:
        p.append(f"description has {n} words; it must have 25 to 45 words")
    if liverpool:
        for label, text in (("title", title), ("description", desc)):
            if re.search(r"\bLiverpool\b(?! FC)", text):
                p.append(f"write 'Liverpool FC', never just 'Liverpool', in the {label}")
    return p


def write(transcript: str, lang: str, reviewer, rules: HouseRules, speaker: str = "", context: str = "") -> dict:
    liverpool = "liverpool" in f"{transcript} {speaker} {context}".lower()
    system = "\n".join(x for x in [
        rules.role,
        f"Write the editorial for a football video in {rules.name(lang)}: one title and one description.",
        f"Speaker: {speaker}" if speaker else "",
        f"Facts given by the editor (use ONLY these, never invent a place, date or fixture): {context or 'none'}",
        "- Title: the protagonist's name and the main point, informative, no clickbait, no full stop."
        + (" Single quotes for quotations." if lang == "en-GB" else ""),
        "- Description: ONE paragraph of 25 to 45 words: who speaks, about what, and the essence of what they say.",
        "- Do not open with 'Speaking to' or 'Speaking from'.",
        "- Injuries, criticism or poor form: positive framing (clarification, professionalism, the future). No crisis or rift.",
        "- Always 'Liverpool FC' in title and description." if liverpool else "",
        f"- Style: {rules.lang_style.get(lang, '')}",
    ] if x)
    user = f"Transcript:\n{transcript[:6000]}"
    best, last = {"title": "", "description": ""}, ["no answer"]
    for _ in range(4):
        d = reviewer.json(system, user + (f"\n\nFix these problems in your previous answer: {'; '.join(last)}"
                                          if last != ["no answer"] else ""), SCHEMA)
        if not d:
            continue
        t, s = " ".join(str(d.get("title", "")).split()), " ".join(str(d.get("description", "")).split())
        last, best = problems(t, s, liverpool), {"title": t, "description": s}
        if not last:
            break
    return {**best, "words": len(best["description"].split()), "problems": last}


def markdown(project: str, entries: dict[str, dict]) -> str:
    """Same layout and labels as the team's existing editorial files."""
    out = [f"# {project} — Editorial", ""]
    for lang, e in entries.items():
        out += [f"## {lang}", f"**Título:** {e['title']}", f"**Descrição:** {e['description']}", ""]
    return "\n".join(out)
