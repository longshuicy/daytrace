"""Rewind: a year as eight cards. Every card is counted here first, from evidence it can point at; an LLM may then
reword some of them, from a request the user reviewed, and its words are checked against the evidence they cite.

A card is a dict: "card", "headline", "line" (what it says), "clues" (its receipts, and exactly what a request would
send), "dates" (the days they come from), "note" (what those days are), "data" (figures for its picture), "caption"
and "anonymous" (for the picture to share; the latter without project, meeting or site names), "by" (the model that
wrote it, or None when it was counted). Private time is in none of it.
"""

import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from . import dayjson, egress, episodes, llm, patterns, period
from .adapters.outlook import without_names
from .models import parse_iso
from .report import day_bounds
from .store import Store
from .summarize import TRACE, People, SummaryResult, _meeting_notes, distinctive, period_key

MIN_DAYS = 20            # days with data before there is a Rewind
WRITTEN = ("main_character", "nemesis", "catchphrase", "hidden_talent", "cliffhanger", "promotion")
COUNTED = TRACE | {"issue", "review", "release"}  # whose titles are read
DID = {"commit": ("commit",), "review": ("review",), "wiki": ("wiki edit",),
       "issue opened": ("issue opened", "issues opened"), "issue closed": ("issue closed", "issues closed"),
       "pr opened": ("PR opened", "PRs opened"),
       "pr merged": ("PR merged", "PRs merged")}  # what an act can be counted by
MIN_ACT_DAYS, MIN_DID = 4, 5
ACTS = ("one", "two", "three")
MAX_WEEKS = 14           # a longer span is drawn by month
MIN_HERO = 5 * 60        # minutes a project needs to be the main character
MIN_STRETCHES = 10       # focus stretches needed to say what ends them
MIN_MEETING_DAYS = 3     # days a meeting must have ended a stretch on
MEETING_START = timedelta(minutes=5)  # a meeting starting this soon after a stretch is what ended it
MIN_WORD_COMMITS, MIN_WORD_DAYS = 5, 4
WORDS, EXAMPLES = 3, 6   # catchphrase candidates, and commits shown for each
MIN_TALENT, TALENT_RATIO = 8, 3
MIN_OPEN_DAYS = 14
MIN_ENDED = 5            # stretches something must have ended to be the nemesis
MIN_NEW = 2 * 60         # minutes a project needs to be introduced in the credits
MAX_HEADLINE, MAX_LINE, MAX_ACT = 70, 260, 32
ENDERS = (("meeting", "Meetings"), ("comms", "Mail and chat"), ("switch", "Another task"), ("break", "Breaks"),
          ("stopped", "Nothing tracked after"))
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
# What commit subjects are made of anyway, so no one's catchphrase.
_COMMON = frozenset("""
add added adds adding update updated updates updating change changed changes remove removed removes delete deleted
make makes made move moved rename renamed merge merged branch pull request main master develop feat feature chore
docs test tests testing refactor style build bump version release code file files improve improved support allow
handle ensure instead only show when with without from into that this than then them they their there have will
more less after before also create created issue issues each every over under between same other some using
used uses user users need needs now not new use via and the for initial commit commits revert set sets
""".split())
# What a branch or title says about doing, not about what it is on.
_VERBS = frozenset("""
fix fixed fixes let adopt pull read run set use make end fail failed because doesn never non sent bring own across
stop start show hide get need first single safe local common initial prevent avoid correct cleanup clean wip its all
are was one two way per app apps when issue pull request document based address align patch
""".split())
_FINAL = re.compile(r"\b(last|final|finally|actually|really|again)\b", re.I)
# (what it is, the traces that count, what an action item asking for it says, noun, what the items are about)
TALENTS = (
    ("wiki", re.compile(r"\b(wiki|pages?|docs?|document(?:ation)?|write[- ]?up|runbook|guide|readme)\b", re.I),
     "wiki edit", "docs"),
    ("review", re.compile(r"\b(reviews?|pull requests?|PRs?)\b", re.I), "review", "reviews"),
    ("issue", re.compile(r"\b(issues?|tickets?|bugs?)\b", re.I), "issue update", "issues"),
)
# Subjects the prompt rules out; a card that raises one anyway is replaced.
_OFF_LIMITS = re.compile(r"\b(late[- ]nights?|midnight|weekends?|saturdays?|sundays?|overtime|overwork\w*|burn\w* ?out|"
                         r"holidays?|vacations?|lazy|productiv\w*|private)\b|\[person\]", re.I)
_COMMIT_TYPE = re.compile(  # the start of "fix(api): ..."
    r"^(feat|fix|chore|docs|refactor|test|ci|build|perf|style)(\([^)]*\))?!?:\s*")
_NUMBER = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")
_NUMBER_WORDS = {w: str(n) for n, w in enumerate(
    "two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen "
    "nineteen twenty".split(), 2)} | {"twice": "2", "dozen": "12", "thirty": "30", "forty": "40", "fifty": "50",
                                      "hundred": "100", "thousand": "1000"}


@dataclass
class Year:
    """What the cards are built from, gathered in one walk over the days."""
    period: dict                       # period.build's result
    zero: date                         # first tracked day of the year
    today: date
    projects: dict[str, Counter] = field(default_factory=lambda: defaultdict(Counter))  # minutes by day
    events: dict[str, list] = field(default_factory=lambda: defaultdict(list))  # event ids by project
    work: dict[str, dict] = field(default_factory=lambda: defaultdict(lambda: defaultdict(list)))  # texts by day
    did: dict[str, dict] = field(default_factory=lambda: defaultdict(lambda: defaultdict(Counter)))  # DID by day
    branches: dict[str, dict] = field(default_factory=lambda: defaultdict(lambda: defaultdict(set)))  # days on each
    shipped: list[tuple] = field(default_factory=list)      # (day, project, title), PRs merged and releases
    enders: Counter = field(default_factory=Counter)        # what ended focus stretches
    ender_days: dict[str, set] = field(default_factory=lambda: defaultdict(set))
    meetings: dict[str, dict] = field(default_factory=dict)  # by title: the days it was on, the days it ended focus
    commits: list[tuple] = field(default_factory=list)      # (day, subject, event id)
    traces: list[tuple] = field(default_factory=list)       # (when, key words), what could answer an action item
    counts: dict[str, list] = field(default_factory=lambda: defaultdict(list))  # talent -> (day, title, event id)
    items: list[dict] = field(default_factory=list)         # my action items
    notes: int = 0


def _day(d: date) -> str:
    return f"{d:%b} {d.day}"


def _hours(minutes: float) -> str:
    return f"{round(minutes / 60)}h" if minutes >= 60 else f"{round(minutes)}m"


def _times(n: int, one: str, many: str | None = None) -> str:
    return f"{n:,} {one if n == 1 else many or one + 's'}"


def _iso(days) -> list[str]:
    return [d.isoformat() for d in sorted(set(days))]


def _gather(p: dict, walk: list, day_zero: datetime, now: datetime, people: People) -> Year:
    y = Year(p, max(day_zero.astimezone().date(), date.fromisoformat(p["start"])), now.astimezone().date())
    for day, rows, d in walk:
        start, end = day_bounds(day)
        for row in d["summary"]["projects"]:
            if row["project"] and row["minutes"]:
                y.projects[row["project"]][day] += row["minutes"]
        for r in rows:
            if r["sensitivity"] == "private" or parse_iso(r["start_at"]) < start or parse_iso(r["start_at"]) >= now:
                continue
            attrs = json.loads(r["attrs"] or "{}")
            if r["project"]:
                y.events[r["project"]].append(r["id"])
                if attrs.get("branch") and attrs["branch"] not in dayjson.TRUNKS:
                    if day not in y.branches[r["project"]][attrs["branch"]]:
                        y.work[r["project"]][day].append(attrs["branch"].rsplit("/", 1)[-1].replace("_", " "))
                    y.branches[r["project"]][attrs["branch"]].add(day)
            if not r["title"] or r["category"] not in COUNTED:
                continue
            title = egress.clean(r["title"])
            if r["category"] in TRACE | {"issue"}:
                y.traces.append((parse_iso(r["start_at"]), _key_words(title)))
            if r["end_at"]:
                continue
            if r["project"]:
                y.work[r["project"]][day].append(title)
                kind = r["category"] if r["category"] in DID else f"{r['category']} {title.split()[0].lower()}"
                y.did[r["project"]][day].update([kind] if kind in DID else [])
            if r["category"] == "commit":
                y.commits.append((day, title, r["id"]))
            elif r["category"] in ("wiki", "review", "issue"):
                y.counts[r["category"]].append((day, title, r["id"]))
            if r["project"] and (r["category"] == "release" or r["category"] == "pr" and title.startswith("Merged")):
                y.shipped.append((day, r["project"], title))
        _focus(y, day, rows, start, end, now, people)
        hidden = [(parse_iso(r["start_at"]), parse_iso(r["end_at"])) for r in rows
                  if r["sensitivity"] == "private" and r["end_at"]]
        for m in _meeting_notes(rows, start, end, now, people):
            at = parse_iso(m["at"])
            if any(s <= at < e for s, e in hidden):
                continue  # taken in private time
            y.notes += 1
            y.items += [{"day": day, "at": at, "text": egress.clean(t), "event": m.get("event")} for t in m["mine"]]
    return y


def _key_words(text: str) -> set[str]:
    return distinctive(text) - _COMMON


def _focus(y: Year, day: date, rows, start: datetime, end: datetime, now: datetime, people: People) -> None:
    """Count what ended the day's focus stretches, and which meeting when it was one."""
    spans, idle = patterns.activity(rows, start, end, now)
    plans = []
    for r, s, _ in spans:
        if r["kind"] != "plan" or r["sensitivity"] == "private" or not r["title"]:
            continue
        shared = episodes.shared_title(r, json.loads(r["attrs"] or "{}"))
        if shared:
            title = egress.clean(without_names(shared, sorted(people.names)))
            m = y.meetings.setdefault(title, {"on": {}, "ended": set(), "events": []})
            m["on"].setdefault(day, s.astimezone())
            m["events"].append(r["id"])
            plans.append((s, title))
    for f in dayjson.focus_stretches(spans, idle):
        if f["minutes"] < patterns.MIN_FOCUS:
            continue
        y.enders[f["ended_by"]] += 1
        y.ender_days[f["ended_by"]].add(day)
        if f["ended_by"] == "meeting":
            ended = parse_iso(f["end"])
            near = [(abs(s - ended), t) for s, t in plans if timedelta(minutes=-1) <= s - ended <= MEETING_START]
            if near:
                y.meetings[min(near)[1]]["ended"].add(day)


def _card(name: str, headline: str, line: str, clues: list[tuple], note: str, data: dict, caption: str,
          anonymous: tuple[str, str], dates=None, events=()) -> dict:
    """clues: (text, days) or (text, days, group); a group ties a catchphrase's clues to its word."""
    made = [{"id": f"{name[0:2]}{i}", "text": egress.clean(c[0]), "dates": _iso(c[1]),
             **({"group": c[2]} if len(c) > 2 else {})} for i, c in enumerate(clues, 1)]
    return {"card": name, "headline": headline, "line": line, "clues": made, "note": note,
            "dates": _iso(dates) if dates is not None else sorted({d for q in made for d in q["dates"]}),
            "data": data, "caption": caption, "anonymous": {"headline": anonymous[0], "caption": anonymous[1]},
            "by": None, "events": list(events)}


def _opening(y: Year) -> dict:
    t, f = y.period["totals"], y.period["focus"]
    commits = (y.period["commits"] or {}).get("count", 0)
    days = [date.fromisoformat(d["date"]) for d in y.period["days"] if d["has_data"]]
    gap = y.zero - timedelta(days=1)
    if y.zero.month == 1 and y.zero.day == 1:
        line = "Here is what they add up to."
    else:
        line = (f"Tracking started on {y.zero:%B} {y.zero.day}, so January 1 to {gap:%B} {gap.day} "
                "stays between you and your memory. Here is what the rest looked like.")
    clues = [(f"{_hours(t['active_min'])} active across {_times(len(days), 'day')}", days),
             (f"{_times(commits, 'commit')}, {_times(t['meetings'], 'meeting')}", days)]
    if f:
        d = date.fromisoformat(f["date"])
        clues.append((f"Longest focus: {dayjson.fmt_minutes(f['minutes'])} on {f['label']}, {_day(d)}", [d]))
    head = f"{_times(len(days), 'day')} of traces"
    return _card("opening", f"You left traces on {_times(len(days), 'day')}.", line, clues, "Every day with traces",
                 {"active_min": t["active_min"], "commits": commits, "meetings": t["meetings"],
                  "focus_min": f["minutes"] if f else 0}, "", (head, ""), dates=days)


def _buckets(y: Year) -> list[tuple[str, date, date]]:
    """(label, first, last) for each week of the tracked span, or each month when there are too many weeks."""
    last = min(date.fromisoformat(y.period["end"]), y.today)
    kind = "week" if (last - y.zero).days < MAX_WEEKS * 7 else "month"
    out, day = [], y.zero
    while day <= last:
        _, stop = period.BOUNDS[kind](day)
        out.append((_day(day) if kind == "week" else f"{day:%b}", day, min(stop, last)))
        day = stop + timedelta(days=1)
    return out


def _stem(word: str) -> str:
    w = word.lower()
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w


def _topic_words(text: str) -> list[str]:
    """The words of a branch or title, in order, as written; "" where one says nothing about the topic."""
    text = re.sub(r"^\w+(?: \w+)? (?:PR|issue|page)(?: #\d+)?: ", "", _COMMIT_TYPE.sub("", text))
    return [w if len(w) > 2 and w[0].isalpha() and not {w.lower(), _stem(w)} & (_COMMON | _VERBS) else ""
            for w in re.findall(r"[A-Za-z][A-Za-z0-9]*|\d+|[:;,.()]", text)]


def _acts(y: Year, hero: str, buckets: list) -> list[tuple[list, dict[str, set], list[date]]]:
    """The buckets in three acts, cut where the words of the work change the most: (buckets, {word: days}, days with
    named work). None when there is too little to tell."""
    names = {_stem(w) for w in re.findall(r"[a-z]+", hero.lower())}
    said = {d: {_stem(w) for t in texts for w in _topic_words(t) if w} - names for d, texts in y.work[hero].items()}
    said = {d: ws for d, ws in said.items() if ws}
    everywhere = Counter(w for ws in said.values() for w in ws)
    vocabulary = [w for w, n in everywhere.items() if n >= 3]

    def act(part):
        on = sorted(d for d in said if part[0][1] <= d <= part[-1][2])
        return on, Counter(w for d in on for w in said[d])

    def fit(count: Counter, of: int) -> float:
        """How well the act's own rates explain its days, over the whole year's (a G-test's sum)."""
        total = 0.0
        for w in vocabulary:
            k, q = count[w], everywhere[w] / len(said)
            total += k * math.log(k / of / q) if k else 0
            total += (of - k) * math.log((of - k) / of / (1 - q)) if k < of and q < 1 else 0
        return total

    best = None
    for a in range(1, len(buckets) - 1):
        for b in range(a + 1, len(buckets)):
            parts = [buckets[:a], buckets[a:b], buckets[b:]]
            counts = [act(part) for part in parts]
            if min(len(on) for on, _ in counts) < MIN_ACT_DAYS:
                continue
            score = sum(fit(c, len(on)) for on, c in counts)
            if best is None or score > best[0]:
                best = (score, [(part, {w: {d for d in on if w in said[d]} for w in c}, on)
                                for part, (on, c) in zip(parts, counts)])
    return best[1] if best else []


def _themes(words: dict[str, set], on: list[date], work: dict[date, list]) -> list[tuple[str, set, float]]:
    """An act's themes as (title, days, how much more common than in the other days), the widest first: single words,
    and pairs of neighbouring ones that hold on as many days as a title needs."""
    pairs, forms = defaultdict(set), defaultdict(Counter)
    for d in on:
        for text in work[d]:
            found = _topic_words(text)
            for a, b in zip(found, [*found[1:], ""]):
                if a:
                    forms[_stem(a)][a] += 1
                if a and b and _stem(a) in words and _stem(b) in words:
                    pairs[(_stem(a), _stem(b))].add(d)
                    forms[(_stem(a), _stem(b))][f"{a} {b}"] += 1
    rest = [{_stem(w) for t in texts for w in _topic_words(t)} for d, texts in work.items() if d not in set(on)]
    out = []
    for key, days in {**{w: ds for w, ds in words.items() if len(ds) > 1},
                      **{k: ds for k, ds in pairs.items() if len(ds) * 2 >= len(on)}}.items():
        need = {key} if isinstance(key, str) else set(key)
        elsewhere = sum(need <= ws for ws in rest) / len(rest) if rest else 0
        out.append((forms[key].most_common(1)[0][0], days, len(days) / len(on) - elsewhere))
    return sorted(out, key=lambda t: (-len(t[1]), -t[2], -len(t[0]), t[0]))


def _act_title(themes: list, days: int, did: Counter, every: dict[date, Counter], spent: str) -> dict:
    """An act's title and what it rests on: a theme of at least half its days that is more its own than the other
    acts', else what was done more than usual, else only its hours."""
    own = [t for t in themes if len(t[1]) * 2 >= days and t[2] > 0]
    if own:
        title, on, _ = max(own, key=lambda t: (t[2], " " in t[0], len(t[1])))
        return {"title": title[0].upper() + title[1:], "detail": f"{len(on)} of {days} days"}
    usual = sum(every.values(), Counter())
    much = [(n / usual[k], n, k) for k, n in did.items() if n >= MIN_DID]
    if much:
        _, n, k = max(much)
        return {"title": _times(n, *DID[k]), "detail": spent}
    return {"title": spent, "detail": ""}


def _main_character(y: Year) -> dict | None:
    if not y.projects:
        return None
    hero, days = max(y.projects.items(), key=lambda kv: (sum(kv[1].values()), kv[0]))
    minutes = sum(days.values())
    if minutes < MIN_HERO:
        return None
    buckets = _buckets(y)
    bars = [{"label": label, "minutes": sum(m for d, m in days.items() if a <= d <= b)} for label, a, b in buckets]
    clues = [(f"{hero}: {_hours(minutes)} of {_hours(y.period['totals']['active_min'])} active, more than any other "
              f"project, on {_times(len(days), 'day')}", days)]
    acts, themes = [], []
    for name, (part, words, on) in zip(ACTS, _acts(y, hero, buckets)):
        first, last = part[0][1], part[-1][2]
        within = {d: m for d, m in days.items() if first <= d <= last}
        spent = _hours(sum(within.values()))
        found = _themes(words, on, y.work[hero])
        did = sum((y.did[hero][d] for d in on), Counter())
        acts.append({"span": len(part), **_act_title(found, len(on), did, y.did[hero], spent)})
        themes.append({"days": len(on), "words": {w: len(ds) for w, ds in words.items()}})
        named = _times(len(on), "day")
        clues.append((f"Act {name}, {_day(first)} to {_day(last)}: {spent}, with named work on {named}", within))
        clues += [(f"Act {name}: “{t}” is in the work of {len(ds)} of those {len(on)} days", ds)
                  for t, ds, _ in found[:4]]
        if did:
            clues.append((f"Act {name}: " + ", ".join(_times(n, *DID[k]) for k, n in did.most_common(4)), on))
        clues += [(f"Act {name}: {t}", [d]) for d, p, t in y.shipped if p == hero and first <= d <= last][-2:]
    card = _card("main_character", hero,
                 f"{_hours(minutes)} of your {_hours(y.period['totals']['active_min'])} went here, across "
                 f"{_times(len(days), 'day')}.", clues, "The days you worked on it", {"bars": bars, "acts": acts},
                 _hours(minutes), (f"One project, {_hours(minutes)}", _hours(minutes)), dates=days,
                 events=y.events[hero])
    return {**card, "themes": themes}


def _slot(on: dict[date, datetime]) -> tuple[str, str] | None:
    """A recurring meeting's usual ("Tuesday", "14:00"), when most of its days agree on one within office hours."""
    (weekday, time), n = Counter((d.weekday(), f"{s:%H:%M}") for d, s in on.items()).most_common(1)[0]
    if n * 2 <= len(on) or weekday >= 5 or not "08" <= time[:2] <= "17":
        return None
    return WEEKDAYS[weekday], time


def _nemesis(y: Year) -> dict | None:
    total = sum(y.enders.values())
    if total < MIN_STRETCHES:
        return None
    # "Breaks" are never a nemesis: some of them are private time, and all of them are nobody's business.
    counted = f"{_times(total, 'focus stretch', 'focus stretches')} of {patterns.MIN_FOCUS} minutes or more"
    parts = ", ".join(f"{y.enders[k]} by {name.lower()}" for k, name in ENDERS[:3] if y.enders[k])
    every = set().union(*y.ender_days.values())
    clues = [(f"{counted}, ended {parts}", every)] if parts else []
    data = {"total": total, "enders": [{"name": n, "count": y.enders[k]} for k, n in ENDERS if y.enders[k]]}
    title, m = max(y.meetings.items(), key=lambda kv: (len(kv[1]["ended"]), kv[0]), default=(None, None))
    if m and len(m["ended"]) >= MIN_MEETING_DAYS:
        n, of, slot = len(m["ended"]), len(m["on"]), _slot(m["on"])
        clues.append((f"“{title}” ended a focus stretch on {n} of the {of} days it was on your calendar",
                      m["ended"]))
        if slot:
            clues.append((f"“{title}” is usually {slot[0]} at {slot[1]}", m["on"]))
        fact = f"ended a focus stretch on {n} of the {of} days it was on your calendar."
        head = f"{slot[0]}, {slot[1]}" if slot else title
        data["antagonist"] = title
        return _card("nemesis", head, f"{title} {fact}", clues, f"The {_times(n, 'day')} it did", data,
                     f"{title} {fact}", (head if slot else "One meeting", f"One meeting {fact}"),
                     dates=m["ended"], events=m["events"])
    key, name = max(ENDERS[:3], key=lambda e: y.enders[e[0]])
    if y.enders[key] < MIN_ENDED:
        return None
    fact = f"{y.enders[key]} of your {total} focus stretches ended there."
    data["antagonist"] = name
    return _card("nemesis", name, fact, clues, "The days it did", data, fact, (name, fact), dates=y.ender_days[key])


def _words(subject: str) -> set[str]:
    text = _COMMIT_TYPE.sub("", subject)
    text = re.sub(r"https?://\S+|\[\w+\]|\S*[/_.]\S+", " ", text)  # links, "[email]", paths and file names
    return {w for w in re.findall(r"(?<![\w-])[a-z]{4,}(?![\w-])", text.lower()) if w not in _COMMON}


def _catchphrase(y: Year) -> dict | None:
    names = {w for p in y.projects for w in re.findall(r"[a-z]+", p.lower())}
    seen = defaultdict(list)
    for day, subject, event in y.commits:
        if subject.lower().startswith("merge "):
            continue
        for w in _words(subject) - names:
            seen[w].append((day, subject, event))
    ranked = sorted(((w, rows) for w, rows in seen.items()
                     if len(rows) >= MIN_WORD_COMMITS and len({d for d, _, _ in rows}) >= MIN_WORD_DAYS),
                    key=lambda kv: (-len({d for d, _, _ in kv[1]}), -len(kv[1]), kv[0]))[:WORDS]
    if not ranked:
        return None
    clues, options, events = [], {}, []
    for w, rows in ranked:
        days = {d for d, _, _ in rows}
        clues.append((f"“{w}” is in {_times(len(rows), 'commit subject')}, on {_times(len(days), 'day')}", days, w))
        final = [r for r in rows if _FINAL.search(r[1])]
        if len(final) >= 2:
            clues.append((f"{len(final)} of the “{w}” ones also say last, final, actually, really or again",
                          [r[0] for r in final], w))
        unique = {re.sub(r"\s*\(#\d+\)$", "", s): d for d, s, _ in rows}  # a subject used twice is listed once
        picked = sorted(unique.items(), key=lambda sd: (not _FINAL.search(sd[0]), len(sd[0])))[:EXAMPLES]
        picked.sort(key=lambda sd: sd[1])
        clues += [(s, [d], w) for s, d in picked]
        events += [e for _, _, e in rows]
        fact = f"{_times(len(rows), 'commit')} on {_times(len(days), 'day')}"
        options[w] = {"dates": _iso(days), "caption": f"In {fact}",
                      "commits": [{"date": d.isoformat(), "title": s} for s, d in picked],
                      "note": f"The {_times(len(days), 'day')} with a “{w}” commit", "count": len(rows)}
    w = ranked[0][0]
    o = options[w]
    card = _card("catchphrase", f"“{w[0].upper()}{w[1:]}”", f"{_times(o['count'], 'commit subject')} "
                 f"{'says' if o['count'] == 1 else 'say'} it, on {_times(len(o['dates']), 'day')}.", clues, o["note"],
                 {"commits": o["commits"]}, o["caption"], (f"One word, {_times(o['count'], 'commit')}", o["caption"]),
                 events=events)
    return {**card, "dates": o["dates"], "options": options}


def _hidden_talent(y: Year) -> dict | None:
    if not y.notes:
        return None  # nothing says what was asked for
    best = None
    for key, asks, noun, about in TALENTS:
        asked = {i["text"]: i for i in y.items if asks.search(i["text"])}
        did = y.counts[key]
        if len(did) >= MIN_TALENT and len(did) >= TALENT_RATIO * len(asked) and (not best or len(did) > len(best[1])):
            best = (asked, did, noun, about)
    if not best:
        return None
    asked, did, noun, about = best
    days = {d for d, _, _ in did}
    ask = f"{_times(len(asked), 'action item')} of yours about {about}"
    clues = [(f"Your meeting notes hold {ask}", [i["day"] for i in asked.values()]),
             (f"{_times(len(did), noun)} by you, on {_times(len(days), 'day')}", days)]
    weekday, n = Counter(d.weekday() for d, _, _ in did).most_common(1)[0]
    if weekday < 5 and n * 5 >= len(did) * 2:
        clues.append((f"{n} of them on a {WEEKDAYS[weekday]}", [d for d in days if d.weekday() == weekday]))
    title, n = Counter(re.sub(r"^.*?: ", "", t) for _, t, _ in did).most_common(1)[0]
    if n >= 2 and n * 10 >= len(did):
        clues.append((f"Most of them on one: “{title}”, {n} times" if n * 2 > len(did) else
                      f"The most on one: “{title}”, {n} times", [d for d, t, _ in did if t.endswith(title)]))
    plural = f"{noun}s"
    return _card("hidden_talent", plural[0].upper() + plural[1:],
                 f"Your meeting notes gave you {_times(len(asked), 'action item')} about {about}. "
                 f"You made {_times(len(did), noun)}.", clues, f"The {_times(len(days), 'day')} you did it",
                 {"bars": [{"count": len(asked), "label": "asked for"}, {"count": len(did), "label": plural}]},
                 "", (plural[0].upper() + plural[1:], ""), dates=days, events=[e for _, _, e in did])


def _same(a: set[str], b: set[str]) -> bool:
    return len(a & b) >= 2 and len(a & b) * 2 >= min(len(a), len(b))


def _cliffhanger(y: Year) -> dict | None:
    """The action item of mine that came back the most, else the oldest, among those no later trace in any project
    shares a key word with. That drops some still open, but never calls one open that something may have answered."""
    best = None
    for i, item in enumerate(y.items):
        words = _key_words(item["text"])
        if (y.today - item["day"]).days < MIN_OPEN_DAYS or len(words) < 2 or "[person]" in item["text"]:
            continue
        if any(words & found for when, found in y.traces if when >= item["at"]):
            continue
        again = [o for o in y.items[i + 1:] if o["day"] > item["day"] and _same(words, _key_words(o["text"]))]
        rank = (len({o["day"] for o in again}), -item["at"].timestamp())
        if best is None or rank > best[0]:
            best = (rank, item, again)
    if not best:
        return None
    _, item, again = best
    back = sorted({o["day"] for o in again})
    open_days = (y.today - item["day"]).days
    text = item["text"].rstrip(". ")
    clues = [(f"Action item, yours: “{text}”, {_day(item['day'])}", [item["day"]]),
             (f"Given to you {open_days} days ago", [])]
    if back:
        clues.append((f"Listed again on {', '.join(_day(d) for d in back)}", back))
    clues.append(("No later commit, pull request, issue, document or page shares a key word with it", []))
    line = f"It has been yours since {item['day']:%B} {item['day'].day}."
    if back:
        line += f" It came up again on {_times(len(back), 'day')}."
    return _card("cliffhanger", text, line, clues,
                 f"The {_times(len(back) + 1, 'meeting')} it came up in" if back else "The day it was given to you",
                 {"days": open_days, "sightings": [{"date": item["day"].isoformat(), "text": "Assigned to you"}] + [
                     {"date": d.isoformat(), "text": "Listed again"} for d in back]},
                 "days open, and counting", ("One action item, still open", "days open, and counting"),
                 events=[o["event"] for o in (item, *again) if o["event"]])


def _promotion(y: Year, cards: list[dict]) -> dict | None:
    hero = next((c for c in cards if c["card"] == "main_character"), None)
    if not hero:
        return None
    return _card("promotion", f"Head of {hero['headline']}", f"{hero['caption']} in the role so far", [],
                 "The days that earned it", {}, "",
                 ("Head of One Project", f"{hero['caption']} in the role so far"),
                 dates=[date.fromisoformat(d) for d in hero["dates"]])


def _credits(y: Year, cards: list[dict]) -> dict:
    order = sorted(y.projects, key=lambda p: (-sum(y.projects[p].values()), p))
    roles = [("Starring", order[:1]), ("With", order[1:3])]
    late = y.zero + timedelta(days=MIN_OPEN_DAYS)
    new = [p for p in order[3:] if min(y.projects[p]) >= late and sum(y.projects[p].values()) >= MIN_NEW]
    roles.append(("And introducing", new[:1]))
    nemesis = next((c for c in cards if c["card"] == "nemesis"), None)
    roles.append(("Antagonist", [nemesis["data"]["antagonist"]] if nemesis else []))
    sites = [s["site"] for s in y.period["sites"] if s["site"] and not s.get("page")][:3]
    roles.append(("Filmed on location in", sites))
    days = [date.fromisoformat(d["date"]) for d in y.period["days"] if d["has_data"]]
    clues = [("Projects are in order of time", days), ("Sites are your top ones by time", [])]
    return _card("credits", "Roll the credits.", "Keep it to yourself, or save a picture.", clues,
                 "Every day with traces", {"roles": [{"role": r, "names": n} for r, n in roles if n]}, "", ("", ""),
                 dates=days)


def counted(p: dict, walk: list, day_zero: datetime, now: datetime) -> list[dict]:
    """The year's cards from counts alone, each with the ids of its "events"; none under MIN_DAYS days of data. A card
    with too little evidence is left out."""
    if len(walk) < MIN_DAYS:
        return []
    y = _gather(p, walk, day_zero, now, People.load())
    cards = [c for make in (_opening, _main_character, _nemesis, _catchphrase, _hidden_talent, _cliffhanger)
             if (c := make(y))]
    cards += [c for c in (_promotion(y, cards), _credits(y, cards)) if c]
    # What the picture to share leaves out: a headline that has one of these gets its anonymous version.
    names = sorted({*y.projects, *y.meetings, *(b for on in y.branches.values() for b in on),
                    *(s["site"] for s in p["sites"] if s["site"])})
    for c in cards:
        c["names"] = names
    return cards


def _shown(card: dict) -> dict:
    """A card as the app gets it."""
    return {k: v for k, v in card.items() if k not in ("events", "options", "names", "themes")}


def _names_one(text: str, names: list[str]) -> bool:
    flat = lambda s: " " + " ".join(re.findall(r"[^\W_]+", s.lower())) + " "
    return any(flat(n).strip() and flat(n) in flat(text) for n in names)


def _numbers(text: str) -> set[str]:
    found = {n.replace(",", "") for n in _NUMBER.findall(text)}
    found |= {_NUMBER_WORDS[w] for w in re.findall(r"[a-z]+", text.lower()) if w in _NUMBER_WORDS}
    return {n.rstrip("0").rstrip(".") if "." in n else n.lstrip("0") or "0" for n in found}


def checked(card: dict, said: dict | None, sent: dict[str, dict[str, str]], year: int) -> str | None:
    """Why the model's words for a card can't be used, or None when they hold up. sent: {card: {clue id: text}}."""
    name = card["card"]
    if not said:
        return "the model left it out"
    own = {i: t for c in sent.values() for i, t in c.items()} if name == "promotion" else sent.get(name, {})
    if not said["uses"] or not set(said["uses"]) <= set(own):
        return "it cited evidence it wasn't given"
    text = [said["line"], *said["acts"]] if name == "main_character" else [said["headline"], said["line"]]
    if not all(text) or name == "main_character" and card["data"]["acts"] and len(said["acts"]) != len(ACTS):
        return "part of it was missing"
    if len(said["headline"]) > MAX_HEADLINE or len(said["line"]) > MAX_LINE or any(
            len(a) > MAX_ACT for a in said["acts"]):
        return "it was too long"
    cited = " ".join(own[i] for i in said["uses"])
    if not set().union(*map(_numbers, text)) <= _numbers(cited) | {str(year), str(year + 1)}:
        return "it had a number that isn't in its evidence"
    if any(_OFF_LIMITS.search(t) for t in text):
        return "it raised something Rewind doesn't joke about"
    if name == "catchphrase":
        flat = lambda s: " ".join(re.findall(r"\w+", s.lower()))
        if not flat(said["headline"]) or flat(said["headline"]) not in flat(cited):
            return "it wasn't something you wrote"
    return None


def _reworded(card: dict, said: dict, model: str, clues: dict[str, dict]) -> dict:
    """A counted card in the model's words. Figures and dates stay the counted ones. clues: every card's, by id."""
    out = {**card, "line": said["line"], "by": model, "data": dict(card["data"]), "anonymous": dict(card["anonymous"])}
    if card["card"] == "main_character":
        # A title in the model's words needs what a counted one does: a word on at least half of the act's days.
        out["data"]["acts"] = acts = []
        for a, title, theme in zip(card["data"]["acts"], said["acts"], card["themes"]):
            on = max((theme["words"].get(_stem(w), 0) for w in _topic_words(title) if w), default=0)
            holds = on * 2 >= theme["days"]
            acts.append({**a, "title": title, "detail": f"{on} of {theme['days']} days"} if holds else a)
        return out
    out["headline"] = said["headline"]
    if card["card"] == "catchphrase":
        out["headline"] = f"“{said['headline'].strip(chr(34) + '“”‘’.')}”"
        groups = Counter(q["group"] for q in card["clues"] if q["id"] in said["uses"])
        picked = card["options"][groups.most_common(1)[0][0]]
        out["data"] = {"commits": picked["commits"]}
        out |= {k: picked[k] for k in ("dates", "note", "caption")}
        out["anonymous"]["headline"] = f"One word, {_times(picked['count'], 'commit')}"
        out["anonymous"]["caption"] = picked["caption"]
    if not _names_one(out["headline"], card["names"]):
        out["anonymous"]["headline"] = out["headline"]
    if card["card"] == "promotion":
        out["clues"] = [clues[i] for i in dict.fromkeys(said["uses"])]
        out["dates"] = sorted({d for q in out["clues"] for d in q["dates"]})
        if not _names_one(out["line"], card["names"]):
            out["anonymous"]["caption"] = out["line"]
    return out


def view(store: Store, p: dict, walk: list, day_zero: datetime, now: datetime) -> dict:
    """The year's Rewind for the app: the counted cards, the written ones, and a request waiting for review. Both of
    those are withheld once any event they used has turned private."""
    hidden = {r["id"] for _, rows, _ in walk for r in rows if r["sensitivity"] == "private"}
    row = store.summary(period_key("year", date.fromisoformat(p["start"])))
    stats = row["stats"] if row else {}
    story = stats.get("story")
    if story and set(story["event_ids"]) & hidden:
        story = None
    pending = stats if stats.get("request") and not set(stats["event_ids"]) & hidden else None
    return {
        "days": len(walk), "min_days": MIN_DAYS,
        "since": max(day_zero.astimezone().date().isoformat(), p["start"]),
        "cards": [_shown(c) for c in counted(p, walk, day_zero, now)],
        "story": {**{k: story[k] for k in ("model", "generated_at", "replaced")},
                  "cards": [_shown(c) for c in story["cards"]]} if story else None,
        "request": pending["request"] if pending else None,
        "audit": pending["audit"] if pending else None,
    }


def prepare(store: Store, first: date, last: date, day_zero: datetime, now: datetime) -> SummaryResult:
    """Build the year's request and keep it for review with the cards it was built from; nothing is sent. A Rewind
    already written stays until the new one is."""
    walk = []
    p = period.build(store, first, last, day_zero, now, "year", walk)
    cards = counted(p, walk, day_zero, now)
    if not cards:
        raise ValueError(f"Rewind needs {MIN_DAYS} days with data; {first.year} has {len(walk)} so far")
    written = [c for c in cards if c["card"] in WRITTEN]
    if not any(c["clues"] for c in written):
        raise ValueError("no card has enough evidence to write about yet")
    label = str(first.year)
    payload = egress.build_rewind_payload(label, written)
    key = period_key("year", first)
    audit = egress.write_audit(key.replace(":", "-"), "dry-run", _body(payload), now)
    old = store.summary(key)
    store.save_summary(key, {"dry_run": True, "audit": str(audit), "request": payload, "cards": cards,
                             "event_ids": sorted({e for c in written for e in c["events"]}),
                             "story": old["stats"].get("story") if old else None}, None, "dry-run", now)
    return SummaryResult("dry-run", audit, len(payload["cards"]))


def send(store: Store, first: date, now: datetime, exclude: list[dict] | None = None) -> SummaryResult:
    """Send the request prepare kept, minus what the review took out (see egress.without_cards), and store the cards
    with the words that pass `checked`. The rest keep their counted version."""
    key = period_key("year", first)
    row = store.summary(key)
    stats = row["stats"] if row else {}
    if not stats.get("request"):
        raise ValueError("no request to send: build this year's request and review it first")
    payload = egress.without_cards(stats["request"], exclude or [])
    if not payload["cards"]:
        raise ValueError("the review took every card out; nothing to send")
    egress.check(payload)
    body = _body(payload)
    folder = key.replace(":", "-")
    audit = egress.write_audit(folder, "request", body, now)
    reply = llm.complete(body)
    egress.write_audit(folder, "response", {"reply": reply}, now)
    said = llm.parse_cards(reply)
    sent = {c["card"]: {q["id"]: q["text"] for q in c["clues"]} for c in payload["cards"]}
    clues = {q["id"]: q for c in stats["cards"] for q in c["clues"]}
    cards, replaced = [], []
    for card in stats["cards"]:
        if card["card"] in sent:
            why = checked(card, said.get(card["card"]), sent, first.year)
            if why:
                replaced.append({"card": card["card"], "why": why})
            else:
                card = _reworded(card, said[card["card"]], body["model"], clues)
        cards.append(card)
    # Under no narrative: the search index reads those, and a joke shouldn't come back as a fact.
    store.save_summary(key, {"story": {"cards": cards, "model": body["model"], "replaced": replaced,
                                       "generated_at": now.astimezone().isoformat(timespec="seconds"),
                                       "event_ids": sorted({e for c in cards for e in c["events"]})}},
                       None, body["model"], now)
    text = "\n\n".join(f"{c['headline']}\n{c['line']}" for c in cards if c["by"])
    return SummaryResult("sent", audit, len(payload["cards"]), text or "No card held up; all show counts only.")


def _body(payload: dict) -> dict:
    return llm.request_body(payload, llm.model_name(), llm.REWIND_PROMPT, temperature=0.8, max_tokens=4000)
