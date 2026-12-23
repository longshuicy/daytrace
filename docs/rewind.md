# Rewind: a year in review

Eight full-window cards that tell your year as a story, in the spirit of Granola's Crunched, but from
what you did (commits, focus, meetings, wiki edits), not from transcripts.

Mockup, with made-up data: the Rewind section of https://claude.ai/artifact/RKwq34qCfZUU1rcBswSpf4 (private to its
owner until shared)

## The idea

**Every joke has receipts.** A strip along the bottom has one bar per day. Each card lights the days its evidence
comes from, and "Show the receipts" lists that evidence. If a card can't point at its days, it isn't shown.

| Card | Evidence, counted locally | What the LLM writes |
|---|---|---|
| Opening | days with data, active time, commits, meetings | nothing |
| Main character | the project with the most time, its weeks, branches, releases | its story in three acts |
| Nemesis | what ended focus stretches; the recurring meeting that ended the most, else mail and chat or another task | a name for it, one line |
| Catchphrase | words repeated across commit subjects on many days | picks one, one line |
| Hidden talent | what your action items asked for against what you did: wiki edits, reviews or issues | the contrast, one line |
| Cliffhanger | the action item that came back the most, else the oldest, with no later trace in any project that shares a key word | one line |
| Promotion | the evidence of the cards above | a job title and a quip |
| Credits | projects by time, top sites | nothing |

A card with too little evidence is left out. Under 20 days of data there is no Rewind.

**Acts.** The main character's weeks are cut in three where the words of its branches, commits, PRs, issues and reviews
change the most. An act is named after a theme only when that is in the work of at least half its days, and says so
("6 of 12 days"); otherwise it says what was done ("11 issues closed"). A model's title for an act is held to the same
rule. A project with too little to tell gets no acts.

## Where it lives

A **Year** tab next to Day, Week and Month: the year's totals on top, then a banner that plays Rewind, then the review
of the request. The tab is there all year; the banner appears once there is enough data.

Each card uses the redesign's color for its kind of work: orange `#D2764B`, blue `#5077CE`, purple `#6332A2`, amber
`#D6A348`, pink `#CE7FA4`, green `#3B7844`.

## Tone

This is the one place daytrace jokes, so "observe, don't judge" needs a rule for it:

- Tease the work, never the person. No scores, ranks or comparisons, and nothing about hours being too long or short.
- Say what happened, never why you did it or how you felt.
- Never joke about late nights, weekends, gaps between days, or private time.
- One job per card. Granola found that asking for an insight, a joke and a title at once made all three worse.
- No sample jokes in the prompt. Granola's example title, "Grand Vizier", turned up in thousands of results.

## Pipeline

One request, reviewed first, sent once: the same promise as the week and month summary.

1. **Gather, locally.** `rewind.py` walks the year's days and builds a few candidates per card, each with an id, its
   dates and its numbers. Granola uses a cheap model for this step. Here plain Python does it, because the data is
   already structured, and a second model call would mean a second review.
2. **Gate.** Candidates pass through `egress.py`: names out, secrets scrubbed. Private time isn't sent, not even as a total.
3. **Review.** The app lists the evidence by card. Untick a card or click out a single clue.
4. **Write.** One call returns `{"cards": [{"card", "uses": [ids], "headline", "line"}]}`.
5. **Check, locally.** A card is replaced by its counted version when it cites an id that wasn't sent, or has a
   number that isn't in the evidence it cites. The same goes for a catchphrase you never wrote, and for late nights,
   weekends and the other things the tone rules out. The app draws all figures from local data, never from the reply.

**Play with numbers only** skips steps 2 to 4, so Rewind also works with no LLM set up.

Only candidates are sent, not every day, so the request stays small however long the year is.

## Where things are

| Where | What |
|---|---|
| `rewind.py` | gathering, the counted cards, prepare and send, the check in step 5, what the app gets |
| `period.py`, `cli.py` | `daytrace period year`, `daytrace summarize year [--send]` |
| `egress.py`, `llm.py` | the gate and the review for clues; the prompt and its parser |
| App | `YearView.tsx` (totals, banner, review), `Rewind.tsx` (the story), `RewindPicture.tsx` (the picture, drawn on a canvas and saved to Downloads) |

A written Rewind is stored with its figures as they were, so its words and numbers keep matching. It is hidden once an
event it used becomes private, and it is stored without a narrative, so the search index never reads a joke as a fact.
A new request leaves it in place until the new one is sent.

The picture to share is one page with all the cards. It leaves out project, meeting and site names unless you turn them
on: a headline that contains one falls back to an anonymous version. A headline can still give something away, so the
picture is shown in full before saving.

## The first year

daytrace is forward only, so a first Rewind covers the days since tracking began, and its opening card says so. A
prologue read from local git, storing nothing, could cover the rest. Backfilling the database is not an option: it
breaks "forward only", and GitHub's feed only holds the last 300 events.
