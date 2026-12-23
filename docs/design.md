# daytrace — design

> "Where did my Friday go?"

daytrace collects the traces a workday leaves behind (meetings, meeting notes, mail, commits, PRs, wiki edits,
focused apps) and reconstructs what each day looked like. Setup: [setup.md](setup.md).

## Principles

1. **Local-first.** Data lives in `~/.daytrace/`. A week, month or year summary leaves only after you review the
   request. The optional MCP server, once you turn it on with `daytrace kb enable`, answers Cursor, Claude Code,
   and Claude Desktop from the same files; those apps send the answer on to their model.
2. **Known vs. inferred.** Every event carries an evidence level. Meetings are taken as attended; an email
   timestamp means *sent at*. LLM output is always inferred.
3. **Observe, don't judge.** No scores, streaks or goals. Summaries point out tensions with the evidence behind
   them and leave the conclusions to you; the one suggestion is a week's draft todo list for the next one.
4. **Overlap is normal.** Totals are unions of spans, not sums.
5. **Private by list.** No work/personal guessing: `[private]` rules mark what is private; it is kept as bare
   time only.
6. **Forward only.** Tracking starts at `daytrace init` (`day_zero`); adapters catch up on gaps after that.

## Pipeline

Each adapter (`src/daytrace/adapters/`) implements `fetch(since, until) -> RawEvent*` with a cursor and an
`overlap` for late-arriving data. `sync` runs them all; one failing source doesn't stop the others.

**Intake** (`intake.py`), before anything is stored:

1. Drop incognito/private-browsing windows entirely.
2. Private check (`[private]` apps, titles, paths, browser profiles, and Outlook meetings marked private): a match
   keeps only start/end.
3. Categorize (app → category, browser title → web app) and map path → project (top folder under the most
   specific `[paths] projects` root; GitHub repos via their local clone). With no path or repo to go by, a
   `[project_titles]` pattern in the title names the project (meetings, Slack channels, tabs, documents);
   `daytrace retag` applies new patterns to events already stored.
4. Scrub secrets from titles (`scrub.py`), strip URL query strings.

Raw ActivityWatch events are purged from ActivityWatch after `[retention] activitywatch_raw_days`: stored ones
once they are in the database, ones daytrace never keeps (sub-second, not-afk) regardless.

The Granola adapter is the exception to this path: it yields no events. It copies new or changed notes to
Markdown files (below), so note text never enters the database. The day view matches each note to the calendar
meeting running when it was started, or starting within 15 minutes (`adapters/granola.py: match`); leftover notes
match Slack huddles the same way.

Slack MCP search returns your messages; they are grouped per channel on the same 10-minute gap as Claude Code and
Cursor sessions, stored as one point per burst (channel, count, permalink, never text). Huddles are `plan`
meetings so Granola notes can attach.

## Storage

SQLite at `~/.daytrace/daytrace.db` (`store.py`):

| Table | Holds |
|---|---|
| `events` | one row per trace: source, kind (`point`/`span`/`plan`), evidence, times (UTC), category, project, scrubbed title, URL, sensitivity (`normal`/`private`), attrs |
| `day_summaries` | week/month requests awaiting review and their LLM replies, keyed `week:<sunday>` / `month:<YYYY-MM>`; the year's Rewind, `year:<YYYY>` |
| `cursors`, `meta` | per-source sync cursors and status; `day_zero`; whether the knowledge base is on |
| `kb_docs`, `kb_fts` | the keyword index behind the MCP `search` tool (FTS5): non-private subjects, Granola note Markdown, stored write-ups; rebuilt after each sync and before a search |

Meeting notes live in `~/.daytrace/notes/granola/`: one Markdown file per note, plus `index.json` (title, time,
Granola URL, file name) and `account.json` (your name as Granola has it, to tell your action items from others').

Stats, episodes and patterns are computed on read (`dayjson.py`, `period.py`, `episodes.py`, `patterns.py`), never
stored.

Time per project (`dayjson.py: project_time`) gives each active moment to one project or to "Other" (split into
meetings with no project, mail and chat, and untagged activity), so the rows plus private time add up to active
time; private time is left out of the card. A calendar meeting owns its time; otherwise a tagged window on screen decides. Two rules
infer the rest, and inferred time is shown apart: an untagged editor, terminal or Claude window during a Claude
Code or Cursor session counts for the session's project, and other untagged activity up to 10 minutes long
between two stretches of the same project counts for it (never meetings, mail, chat or private time).

## LLM egress

`egress.py` is the only path by which daytrace itself calls an LLM (`llm.py`, any OpenAI-compatible endpoint):

1. Episodes are built from non-private events and merged into one entry per project (or meetings, or activity
   kind): days, minutes per activity, counts, ≤3 titles (≤8 for meetings), Slack channel names, site names,
   branch names.
2. Per-day patterns, counted locally so the LLM only interprets them (`patterns.py`): project switches,
   back-to-back meetings, the longest meeting-free stretch of the morning, focus stretches of 25+ minutes and what
   ended them, and active time outside 9–5.
3. Each meeting's notes as a digest: its project (when the meeting mapped to one), its topics and its action
   items, split into mine, waiting on someone else, and unassigned (`adapters/granola.py: digest`). A "mine" item
   is left out when a later commit, pull request, wiki edit or document on that project shares a distinctive word
   with it. Never the note text itself.
4. Titles lose people's names (Slack DMs, Teams/Outlook windows, meeting attendees); sent-mail subjects are
   dropped. In note digests, names that appear as action-item owners or in note titles become `[person]` and
   yours becomes "me"; a name that appears only in running text can slip through, which the review is for.
   Private time is a single total, and only a "break" when it ends a focus stretch.
5. The payload is scrubbed again and refused if anything still looks like a secret or address.
6. The exact request is written to `~/.daytrace/audit/` and shown in the app. Review can only remove (entries,
   titles, channels, sites, branches; meetings, topics, action items). **Send** sends it once; the reply is saved alongside.
7. A stored summary is hidden once any event it used becomes private.

The prompt (`llm.py`) asks for a short narrative and one observation per project that took time or had notes:
what that thread was across titles, branches, channels and meetings, and whether the period moved it. A pattern
is mentioned only when it changes the thread. A week also asks for next week's todos, taken only from the "mine"
items still in the request. Week and month share the prompt otherwise. Reply time is dominated by the reply's
length, not the request's: a month-sized request (~13k tokens) took as long as a week's (~2.5k).

### Rewind

A year is played as eight cards instead (`rewind.py`, [rewind.md](rewind.md)). Every card is counted locally from
evidence it can point at; the request holds only those clues, and private time is in none of them. The reply is
checked before it is shown: a card keeps its counted version when the model cites a clue that wasn't sent, uses a
number that isn't in the clues it cites, or raises something Rewind doesn't joke about. This is the one place
daytrace jokes, about the work and never the person.

## Knowledge base

`kb.py` is the read side for an agent. `daytrace mcp` speaks newline-delimited JSON-RPC and registers four
tools: `at` (blocks and points around a time, private spans bare, a meeting's Granola digest and note id),
`summary` (the day, week, month, or range from `period.build`, plus digests and the "mine" items a later trace
has not closed; one day also includes its blocks), `search` (SQLite FTS5 over note Markdown, non-window
subjects, and stored write-ups), and `note` (one note's Markdown). Slack permalinks are omitted. Every result
passes `egress.check` and is written under `~/.daytrace/audit/mcp/`. The index is rebuilt at the end of `sync`
and again when a search runs. The week and month summary keeps its own reviewed path.

## Desktop app

Tauri shell (`app/src-tauri`) + React/D3 UI (`app/src`). It shells out to the CLI (`daytrace day|period|
note|summarize|sync|backup`), so all logic stays in Python. Windows: menu-bar icon, floating day clock, Day/Week/Month/Year view.

## Not yet

- Google Drive activity, Jira, Teams chat, Slack message summaries for the week/month LLM request.
- Settings UI (rules editor, sources on/off); rules are edited in `~/.daytrace/rules.toml`.
- `forget` deletes events only, not stored summaries or audit files.
- Website export of aggregate-only stats.
