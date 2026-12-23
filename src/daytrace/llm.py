"""Any OpenAI-compatible chat completions endpoint, and the week, month and year prompts."""

import json
import os
import re
import urllib.request

from .adapters import NotConfigured

_PROMPT = """\
You help one person look back on their {period} and name what each project actually was.
{when}

Input JSON:
- "stats": totals for the {period}. "private" is a total of private time; never guess what it was.
- "days": one per day with data. The counts are already done: project "switches", "meeting_runs", "focus"
  stretches and what ended them, "outside_9_5_min", and the morning's longest meeting-free stretch. Mention a
  pattern only when it changes what a project was. Don't restate the hours.
- "entries": one per project (or for meetings, or a kind of activity without a project): the days it appeared,
  minutes per activity, counts, a few titles, sites, git branches, and "channels" (Slack channels whose names
  mapped to that project).
- "meetings": notes, each with "project" when the meeting mapped to one (null when it didn't), "topics", and
  action items. "mine" is only what is still open: a later commit, pull request, wiki edit or document on that
  project already shared a word with anything left out. "waiting" is someone else's; "unassigned" has no owner.
  People are "[person]"; the reader is "me".

Voice: second person ("You ..."), plain and specific. Don't judge: no "good", "productive", "too much" or
"you should". Name the thread and let the reader decide.{advice}

For each project that took real time or had notes, say what the thread was and whether the {period} moved it.
Titles, branches, channels and the meetings with that project are one thread. A commit, pull request or wiki
edit means it moved; otherwise it was only talked about. Mention an open item only when it is still listed
under "mine". A meeting with no project stays with the meeting.

Rules:
- Use only what is in the data. Never invent tasks, people, decisions or outcomes.
- Days missing from "days" have no data: the computer was off or nothing was tracked. Don't call them days off.
- Minutes are spans of activity, not effort.

Reply with only a JSON object, no prose around it:
{{"narrative": "<2 to 4 sentences naming the one or two threads most worth noticing>",
 "observations": [{{"kind": "thread",
                    "text": "<one or two sentences: what this project was, and whether it moved>",
                    "evidence": "<the titles, channel, meeting or open item this comes from>"}}],
{next_week} "themes": ["<2 to 4 short noun phrases>"]}}
One observation per such project, the ones that moved or are still open first, at most 8.{limit}
"""

WEEK_PROMPT = _PROMPT.format(
    period="week", when="They read this on Monday morning, before planning the week ahead.",
    advice=' The one place you suggest anything is "next_week".',
    next_week=' "next_week": [{"project": "<the project>",\n'
              '                "todos": [{"text": "<a todo to paste into a list>", "why": "<the open item it '
              'comes from>"}]}],\n',
    limit=' "next_week" is only those "mine" items still in the data, phrased so they can be pasted, grouped by '
          'project, at most 8. Leave it empty when nothing is still open.')
MONTH_PROMPT = _PROMPT.format(period="month", when="They read this at the end of the month.", advice="",
                              next_week="", limit="")


def prompt(kind: str) -> str:
    return WEEK_PROMPT if kind == "week" else MONTH_PROMPT


REWIND_PROMPT = """\
You write the cards of a playful year in review for one person, from facts already counted on their computer.

Input JSON: "period", and "cards", each with "card" (its name) and "clues", each an "id" and a "text".

Write each card in the input, and no others:
- "main_character": the project they spent the most time on. "line" tells its story in at most 3 short sentences.
  "acts" is 3 titles of 1 to 4 words, one for each act in its clues, each using the word its clues put on the most
  days. Leave "acts" empty when the clues have no acts. "headline" is the project's name.
- "nemesis": what kept ending their focus. "headline" names it like a character; "line" says what it did.
- "catchphrase": the clues hold several words their commit messages repeat. Pick one word, cite only its clues.
  "headline" is one commit subject from those clues, or a phrase in them, word for word; "line" says how often.
- "hidden_talent": what they were asked to do against what they did. "headline" names the talent.
- "cliffhanger": an action item with nothing after it yet. "headline" asks how it ends, as a question.
- "promotion": an invented job title drawn from the other cards' clues. "headline" is only the title, at most 6
  words; "line" is a notice for the door, at most 10 words.

Voice: warm, dry, second person ("You ..."). Each card has one job, so don't repeat another card. The fun comes from
their own details, so stay close to the clues.

Rules:
- Tease the work, never the person. No scores, ranks, comparisons with others, praise or advice.
- Say what happened, never why, and never how they felt.
- Nothing about hours being long or short, late nights, weekends, holidays, gaps between days, or private time.
- Use only what the clues say. Write numbers as digits, only ones in the clues you cite, and never add them up.
- "[person]" is a removed name. Never guess it and never write it.
- "headline" is at most 60 characters. "line" is at most 200.

Reply with only a JSON object, no prose around it:
{"cards": [{"card": "<name>", "uses": ["<ids of the clues this card is written from>"], "headline": "...",
            "line": "...", "acts": ["...", "...", "..."]}]}
Only "main_character" has "acts".
"""

# "thread" is what a new reply uses. The others remain so a reply that still uses them is kept as sent.
OBSERVATION_KINDS = ("thread", "open_loop", "recurring", "time_vs_weight", "pattern")


def _env(name: str) -> str | None:
    # LUMEN_* is the older name of the same settings.
    return os.environ.get(f"LLM_{name}") or os.environ.get(f"LUMEN_{name}")


def model_name() -> str:
    return _env("MODEL") or "(unset)"


def settings() -> tuple[str, str, str]:
    base, model, key = _env("BASE_URL"), _env("MODEL"), _env("API_KEY")
    if not (base and model and key):
        raise NotConfigured("set LLM_BASE_URL, LLM_MODEL and LLM_API_KEY in ~/.daytrace/.env")
    return base.rstrip("/"), model, key


def request_body(payload: dict, model: str, system: str = WEEK_PROMPT, temperature: float = 0.3,
                 max_tokens: int = 2000) -> dict:
    return {
        "model": model,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ],
    }


def complete(body: dict, timeout: float = 120.0) -> str:
    base, _, key = settings()
    req = urllib.request.Request(
        base + "/chat/completions", data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read())
    return data["choices"][0]["message"].get("content") or ""


def _object(text: str) -> dict:
    """The JSON object in a reply that may include <think> blocks or code fences."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("LLM reply had no JSON object")
    return json.loads(text[start:end + 1])


def parse_cards(text: str) -> dict[str, dict]:
    """A Rewind reply's cards by name, the first of each. Whether to believe them is rewind.checked's job."""
    out = {}
    for c in _object(text).get("cards") or []:
        if isinstance(c, dict) and isinstance(c.get("card"), str):
            uses, acts = (c.get(k) if isinstance(c.get(k), list) else [] for k in ("uses", "acts"))
            out.setdefault(c["card"], {"uses": [str(u) for u in uses], "acts": [str(a).strip() for a in acts],
                                       **{k: str(c.get(k) or "").strip() for k in ("headline", "line")}})
    return out


def parse(text: str) -> dict:
    """A week or month reply."""
    data = _object(text)
    observations = [
        {"kind": o.get("kind") if o.get("kind") in OBSERVATION_KINDS else "pattern",
         "text": str(o.get("text", "")).strip(), "evidence": str(o.get("evidence", "")).strip()}
        for o in data.get("observations") or [] if isinstance(o, dict) and str(o.get("text", "")).strip()][:8]
    next_week = []
    for group in data.get("next_week") or []:
        if not isinstance(group, dict):
            continue
        todos = [{"text": str(t.get("text", "")).strip(), "why": str(t.get("why", "")).strip()}
                 for t in group.get("todos") or [] if isinstance(t, dict) and str(t.get("text", "")).strip()]
        if todos:
            next_week.append({"project": str(group.get("project", "")).strip() or "Other", "todos": todos})
    return {
        "narrative": str(data.get("narrative", "")).strip(),
        "themes": [str(t).strip() for t in data.get("themes", []) if str(t).strip()][:4],
        "observations": observations,
        "next_week": next_week,
    }
