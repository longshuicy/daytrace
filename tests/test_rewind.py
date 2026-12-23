"""Rewind on a made-up year: 9 weeks from Thursday 2026-10-22, on solar-dashboard, trail-maps, tide-api, recipe-box."""

import json
from datetime import date, datetime, timedelta

import pytest

from daytrace import egress, kb, llm, period, rewind
from daytrace.adapters import granola
from daytrace.models import UTC, Event, iso
from daytrace.scrub import scrub
from daytrace.store import Store

ZERO = date(2026, 10, 22)
TODAY = date(2026, 12, 23)
YEAR = (date(2026, 1, 1), date(2026, 12, 31))
CACHE = {18: "Fix tile cache key", 22: "Fix the cache fix", 27: "Last cache fix", 34: "Clear cache before caching",
         41: "Cache: final fix", 48: "Actual last cache fix"}
BRANCHES = ("slow-chart", "tile-cache", "dark-mode")


def at(day: date, h: float) -> datetime:
    return datetime.combine(day, datetime.min.time()).astimezone() + timedelta(hours=h)


NOW = at(TODAY, 18)


def event(store, day, h, minutes=0, *, category, project=None, title=None, kind=None, source="fake", private=False, **attrs):
    start = at(day, h)
    n = store.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    store.upsert([Event(
        source=source, source_id=str(n), kind=kind or ("span" if minutes else "point"), evidence="recorded",
        start_at=iso(start), end_at=iso(start + timedelta(minutes=minutes)) if minutes else None, category=category,
        project=project, title=title, url=None, sensitivity="private" if private else "normal", attrs=attrs)], NOW)


def note(folder, note_id, day, h, items):
    granola.save_index(folder, {**granola.load_index(folder), note_id: granola.write_note(folder, {
        "id": note_id, "title": "Planning", "meeting_at": iso(at(day, h)),
        "sections": {"summary": "# Next steps\n\n" + "\n".join(f"- {i} (Robin Sample)" for i in items)}}, None)})


def fill(store, folder):
    """Workdays from ZERO to TODAY; every number the tests check follows from this."""
    store.set_meta("day_zero", iso(at(ZERO, 0)))
    folder.mkdir(parents=True)
    (folder / "account.json").write_text(json.dumps({"name": "Robin Sample"}))
    for n in range((TODAY - ZERO).days + 1):
        day = ZERO + timedelta(days=n)
        if day.weekday() >= 5 or n in (35, 36):
            continue
        branch = BRANCHES[min(n // 21, 2)]
        tuesday = day.weekday() == 1
        # Focus runs into Grid sync on Tuesdays, except the week it was cancelled.
        event(store, day, 12.5, 90 if tuesday else 60 + n % 40, category="code", project="solar-dashboard", branch=branch)
        if tuesday and n != 33:
            event(store, day, 14, 60, category="meeting", project="solar-dashboard", title="Grid sync", kind="plan",
                  source="outlook_calendar")
        event(store, day, 9, 40, category="code", project="trail-maps")
        event(store, day, 10, 25, category="code", project="recipe-box" if n > 30 else "tide-api")
        event(store, day, 11, 10, category="browse", title="Issues", site="GitHub", app="Browser")
        event(store, day, 16.5, category="commit", project="trail-maps", title="WIP")
        if n in CACHE:
            event(store, day, 13, category="commit", project="solar-dashboard", title=CACHE[n], branch=branch)
        if day.weekday() == 4:
            for i in range(2):
                event(store, day, 15 + i / 10, category="wiki", title="Edited page: How tiles get to the map")
    event(store, date(2026, 12, 11), 15, category="release", project="solar-dashboard", title="Released v2.0")
    event(store, date(2026, 11, 5), 20, 95, category="private", private=True)
    for note_id, day in (("n1", date(2026, 11, 4)), ("n2", date(2026, 11, 18)), ("n3", date(2026, 12, 2))):
        note(folder, note_id, day, 10, ["Write the harbour runbook", *(["Update the docs page"] if note_id == "n1" else [])])


@pytest.fixture
def year(tmp_path, monkeypatch):
    monkeypatch.setenv("DAYTRACE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setattr(llm, "complete", lambda body: pytest.fail("must not call the LLM"))
    store = Store(tmp_path / "t.db")
    fill(store, granola.notes_dir())
    return store


def view(store, now=NOW):
    walk = []
    p = period.build(store, *YEAR, at(ZERO, 0), now, "year", walk)
    return rewind.view(store, p, walk, at(ZERO, 0), now)


def cards(result):
    return {c["card"]: c for c in result["cards"]}


def texts(card):
    return [q["text"] for q in card["clues"]]


def test_counted_cards_point_at_their_evidence(year):
    v = view(year)
    got = cards(v)
    assert list(got) == ["opening", "main_character", "nemesis", "catchphrase", "hidden_talent", "cliffhanger",
                         "promotion", "credits"]
    assert v["story"] is None and v["request"] is None and all(c["by"] is None for c in v["cards"])
    assert "Tracking started on October 22" in got["opening"]["line"]
    assert len(got["opening"]["dates"]) == v["days"] and got["opening"]["dates"][0] == "2026-10-22"

    hero = got["main_character"]
    # Cut where the branches change (weeks of Nov 8 and Dec 6), not in equal thirds.
    assert hero["headline"] == "solar-dashboard" and [a["title"] for a in hero["data"]["acts"]] == [
        "Slow chart", "Tile cache", "Dark mode"]
    assert [a["span"] for a in hero["data"]["acts"]] == [3, 4, 3]
    assert hero["data"]["acts"][0]["detail"] == "12 of 12 days"
    assert sum(a["span"] for a in hero["data"]["acts"]) == len(hero["data"]["bars"]) == 10
    assert any("Released v2.0" in t for t in texts(hero))

    nemesis = got["nemesis"]
    assert nemesis["headline"] == "Tuesday, 14:00" and "8 of the 8 days" in nemesis["line"]
    assert all(date.fromisoformat(d).weekday() == 1 for d in nemesis["dates"]) and len(nemesis["dates"]) == 8

    phrase = got["catchphrase"]
    assert phrase["headline"] == "“Cache”" and len(phrase["dates"]) == 6
    assert phrase["data"]["commits"][1] == {"date": "2026-11-13", "title": "Fix the cache fix"}
    assert "3 of the “cache” ones also say last, final, actually, really or again" in texts(phrase)

    talent = got["hidden_talent"]
    assert [b["count"] for b in talent["data"]["bars"]] == [2, 16]  # the runbook counts once, however often it is listed

    cliff = got["cliffhanger"]
    assert cliff["headline"] == "Write the harbour runbook"
    assert cliff["data"]["days"] == 49 and [s["date"] for s in cliff["data"]["sightings"]] == [
        "2026-11-04", "2026-11-18", "2026-12-02"]
    roles = {r["role"]: r["names"] for r in got["credits"]["data"]["roles"]}
    assert roles["Starring"] == ["solar-dashboard"] and roles["Antagonist"] == ["Grid sync"]


def test_a_later_trace_in_any_project_answers_an_action_item(year):
    event(year, date(2026, 12, 20), 10, category="issue", project="tide-api", title="Closed issue #4: harbour lights")
    assert "cliffhanger" not in cards(view(year))


def test_no_rewind_before_there_is_enough_of_a_year(year):
    v = view(year, at(date(2026, 11, 10), 18))
    assert v["cards"] == [] and v["days"] < v["min_days"]
    with pytest.raises(ValueError, match="20 days"):
        rewind.prepare(year, *YEAR, at(ZERO, 0), at(date(2026, 11, 10), 18))


def test_private_time_and_peoples_names_are_in_no_card(year):
    event(year, date(2026, 12, 1), 9.8, 30, category="meeting", title="Secret", private=True)
    note(granola.notes_dir(), "n9", date(2026, 12, 1), 10, ["Buy the surprise telescope"])
    event(year, date(2026, 12, 3), 15, category="commit", project="solar-dashboard", title="Cache mail for pat@example.org")
    text = json.dumps(view(year))
    assert "telescope" not in text and "Secret" not in text and "95" not in texts(cards(view(year))["opening"])[0]
    assert "pat@example.org" not in text and "Robin" not in text


def reply(**changes):
    said = {
        "main_character": {"uses": ["ma1", "ma2"], "headline": "x", "line": "It opened as a slow chart.",
                           "acts": ["A slow chart", "The tile cache", "It ships"]},
        "nemesis": {"uses": ["ne2"], "headline": "The Tuesday Visitor", "line": "It walked in on 8 of 8 days."},
        "catchphrase": {"uses": ["ca1", "ca4"], "headline": "Fix the cache fix", "line": "6 commits mention the cache."},
        "hidden_talent": {"uses": ["hi1", "hi2"], "headline": "Docs nobody assigned", "line": "You made 16 edits."},
        "cliffhanger": {"uses": ["cl1"], "headline": "Will the runbook be written?", "line": "Yours since November 4."},
        "promotion": {"uses": ["ca1"], "headline": "Harbourmaster of Stale Tiles", "line": "Knock before clearing the cache"},
        **changes}
    return json.dumps({"cards": [{"card": k, **v} for k, v in said.items() if v]})


def send(store, monkeypatch, text, exclude=None):
    sent = []
    monkeypatch.setattr(llm, "complete", lambda body: sent.append(body) or text)
    rewind.prepare(store, *YEAR, at(ZERO, 0), NOW)
    result = rewind.send(store, YEAR[0], NOW, exclude)
    return json.loads(sent[0]["messages"][1]["content"]), result


def test_the_request_holds_only_clues_and_waits_for_a_review(year):
    r = rewind.prepare(year, *YEAR, at(ZERO, 0), NOW)
    assert r.mode == "dry-run" and r.audit.parent.name == "year-2026" and r.entries == 6
    v = view(year)
    body = json.loads(r.audit.read_text())
    assert body["messages"][0]["content"] == llm.REWIND_PROMPT
    assert json.loads(body["messages"][1]["content"]) == v["request"]
    assert set(v["request"]) == {"period", "cards"}
    assert all(set(q) == {"id", "text"} for c in v["request"]["cards"] for q in c["clues"])
    with pytest.raises(ValueError, match="review it first"):
        rewind.send(year, date(2025, 1, 1), NOW)


def test_words_that_hold_up_replace_the_counted_ones_but_no_figures(year, monkeypatch):
    before = cards(view(year))
    payload, _ = send(year, monkeypatch, reply())
    v = view(year)
    assert v["request"] is None and v["story"]["replaced"] == [] and v["story"]["model"] == "test-model"
    got = {c["card"]: c for c in v["story"]["cards"]}
    assert got["main_character"]["headline"] == "solar-dashboard"  # always the counted name
    # "It ships" is on too few of its days, so that act keeps its counted title.
    assert [a["title"] for a in got["main_character"]["data"]["acts"]] == ["A slow chart", "The tile cache", "Dark mode"]
    assert got["main_character"]["data"]["bars"] == before["main_character"]["data"]["bars"]
    assert got["catchphrase"]["headline"] == "“Fix the cache fix”"
    assert got["promotion"]["anonymous"] == {"headline": "Harbourmaster of Stale Tiles",
                                             "caption": "Knock before clearing the cache"}
    assert [q["id"] for q in got["promotion"]["clues"]] == ["ca1"]
    assert got["promotion"]["dates"] == got["catchphrase"]["dates"]
    assert got["opening"]["by"] is None and got["credits"]["by"] is None
    # A new request keeps the written cards until it is sent.
    rewind.prepare(year, *YEAR, at(ZERO, 0), NOW)
    assert view(year)["story"]["cards"] == v["story"]["cards"]


@pytest.mark.parametrize("card, said, why", [
    ("nemesis", {"uses": ["ne2"], "headline": "Tuesday", "line": "It ended 31 stretches."}, "number"),
    ("nemesis", {"uses": ["ne2"], "headline": "Tuesday", "line": "It ended thirteen stretches."}, "number"),
    ("nemesis", {"uses": ["ca1"], "headline": "Tuesday", "line": "It walked in."}, "evidence"),
    ("nemesis", {"uses": [], "headline": "Tuesday", "line": "It walked in."}, "evidence"),
    ("hidden_talent", {"uses": ["hi1"], "headline": "Late nights", "line": "You wrote docs."}, "joke"),
    ("catchphrase", {"uses": ["ca1"], "headline": "Ship it", "line": "You said it."}, "wrote"),
    ("cliffhanger", {"uses": ["cl1"], "headline": "", "line": "To be continued."}, "missing"),
    ("promotion", {"uses": ["ca1"], "headline": "Keeper " * 20, "line": "Knock"}, "long"),
    ("promotion", None, "left it out"),
])
def test_words_that_do_not_hold_up_keep_the_counted_card(year, monkeypatch, card, said, why):
    counted = cards(view(year))[card]
    send(year, monkeypatch, reply(**{card: said}))
    story = view(year)["story"]
    assert [r["card"] for r in story["replaced"]] == [card] and why in story["replaced"][0]["why"]
    assert {c["card"]: c for c in story["cards"]}[card] == counted


def test_a_review_can_take_out_cards_and_clues(year, monkeypatch):
    payload, _ = send(year, monkeypatch, reply(nemesis={"uses": ["ne1"], "headline": "A meeting", "line": "Again."}),
                      [{"card": "nemesis"}, {"clue": "ca1"}, {"clue": "nothing"}])
    assert "nemesis" not in [c["card"] for c in payload["cards"]] and '"ca1"' not in json.dumps(payload)
    story = view(year)["story"]
    # Neither may be cited: the nemesis wasn't sent, and the promotion's and catchphrase's clue is gone.
    assert {r["card"] for r in story["replaced"]} == {"catchphrase", "promotion"}
    assert {c["card"]: c["by"] for c in story["cards"]}["nemesis"] is None


def test_a_review_that_takes_out_everything_sends_nothing(year):
    rewind.prepare(year, *YEAR, at(ZERO, 0), NOW)
    everything = [{"card": c} for c in rewind.WRITTEN if c != "promotion"]
    assert egress.without_cards(view(year)["request"], everything)["cards"] == []
    with pytest.raises(ValueError, match="nothing to send"):
        rewind.send(year, YEAR[0], NOW, everything)


def test_a_headline_that_names_a_project_is_left_out_of_the_anonymous_picture(year, monkeypatch):
    send(year, monkeypatch, reply(promotion={"uses": ["ma1"], "headline": "Captain of the Solar Dashboard", "line": "Knock"}))
    card = {c["card"]: c for c in view(year)["story"]["cards"]}["promotion"]
    assert card["headline"] == "Captain of the Solar Dashboard"
    assert card["anonymous"] == {"headline": "Head of One Project", "caption": "Knock"}


def test_a_rewind_is_withheld_once_an_event_it_used_turns_private(year, monkeypatch):
    send(year, monkeypatch, reply())
    rewind.prepare(year, *YEAR, at(ZERO, 0), NOW)
    with year.conn:
        year.conn.execute("UPDATE events SET sensitivity = 'private', title = NULL WHERE title = 'Last cache fix'")
    v = view(year)
    assert v["story"] is None and v["request"] is None and v["cards"]


def test_rewind_text_stays_out_of_the_search_index(year, monkeypatch):
    send(year, monkeypatch, reply())
    kb.reindex(year)
    assert not year.conn.execute("SELECT 1 FROM kb_docs WHERE body LIKE '%Harbourmaster%'").fetchone()


def test_scrubbing_survives_an_address_that_is_not_one():
    assert scrub("See https://[redacted]/page?x=1 now") == "See https://[redacted]/page now"


def scattered(store, days, titles):
    """A project worked on for `days` weekdays, a new title each day from `titles`."""
    store.set_meta("day_zero", iso(at(ZERO, 0)))
    day, n = ZERO, 0
    while n < days:
        if day.weekday() < 5:
            event(store, day, 10, 60, category="code", project="tide-api")
            event(store, day, 12, category="commit", project="tide-api", title=titles[n])
            if n < 8:
                for i in range(2):
                    event(store, day, 13 + i / 10, category="issue", project="tide-api", title=f"Opened issue #{n}: x")
            n += 1
        day += timedelta(days=1)


def test_an_act_with_no_theme_says_what_was_done_instead(tmp_path, monkeypatch):
    monkeypatch.setenv("DAYTRACE_HOME", str(tmp_path / "home"))
    store = Store(tmp_path / "t.db")
    nouns = ("anchor beacon cable dredge estuary ferry gauge hatch inlet jetty keel lagoon mooring nautical oyster pier quay "
             "reef sluice tidal undertow vessel wharf yawl").split()
    scattered(store, 24, nouns)
    acts = cards(view(store))["main_character"]["data"]["acts"]
    assert not acts or acts[0]["title"].endswith(("issues opened", "commits")) and acts[0]["detail"].endswith("h")
    assert not any(a["title"].lower() in nouns for a in acts)
