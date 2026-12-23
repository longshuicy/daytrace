"""daytrace command line."""

import argparse
import json
import sys
from datetime import date, datetime, time

from . import config, dayjson, granola, kb, launchd, mcp, msgraph, period, rewind, slack, summarize
from .adapters import NotConfigured, all_adapters
from .adapters import granola as granola_notes
from .models import UTC, iso, parse_iso
from .report import day_bounds, render
from .rules import DEFAULT_RULES, Rules
from .store import Store
from .sync import NotInitialized, day_zero, sync


def _open() -> tuple[Store, Rules]:
    config.load_env()
    return Store(config.db_path()), Rules.load(config.rules_path())


def _statuses(store: Store, rules: Rules) -> dict[str, str]:
    """Last sync status per current source; sources that were removed from daytrace are left out."""
    names = {a.name for a in all_adapters(rules)}
    rows = store.conn.execute("SELECT key, value FROM meta WHERE key LIKE 'status:%'")
    return {k.removeprefix("status:"): v for k, v in rows if k.removeprefix("status:") in names}


def cmd_init(args) -> None:
    home = config.home()
    home.mkdir(parents=True, exist_ok=True)
    home.chmod(0o700)
    if not config.rules_path().exists():
        config.rules_path().write_text(DEFAULT_RULES)
        print(f"wrote {config.rules_path()}")
    if not config.env_path().exists():
        config.env_path().write_text(config.ENV_TEMPLATE)
        print(f"wrote {config.env_path()}")
    config.env_path().chmod(0o600)
    store = Store(config.db_path())
    if store.get_meta("day_zero"):
        print(f"already tracking since {store.get_meta('day_zero')}")
    else:
        # Start of today, local time: today's traces count, nothing earlier does.
        zero = datetime.combine(date.today(), time.min).astimezone()
        store.set_meta("day_zero", iso(zero))
        store.set_meta("schema_version", "1")
        print(f"tracking starts {zero:%Y-%m-%d %H:%M %Z}")


def cmd_sync(args) -> None:
    store, rules = _open()
    adapters = [a for a in all_adapters(rules) if not args.source or a.name in args.source]
    results = sync(store, rules, adapters, datetime.now(UTC))
    for r in results:
        if not r.configured:
            if not args.quiet:
                print(f"{r.source:<17} not configured ({r.error})")
        elif r.ok and not args.quiet:
            extra = f", {r.dropped} dropped" if r.dropped else ""
            extra += f", {r.purged} raw purged" if r.purged else ""
            extra += f", {r.removed} removed" if r.removed else ""
            print(f"{r.source:<17} {r.stored} events{extra}")
        elif not r.ok:
            print(f"{r.source:<17} FAILED {r.error}", file=sys.stderr)
        if r.warning:
            print(f"{r.source:<17} WARNING {r.warning}", file=sys.stderr)


def cmd_retag(args) -> None:
    store, rules = _open()
    tagged, hidden = store.retag(rules.project_for_title, lambda t: rules.matches(rules.private_titles, t))
    print(f"tagged {tagged} events from [project_titles], made {hidden} private from [private] titles")


def cmd_today(args) -> None:
    store, rules = _open()
    day = date.fromisoformat(args.date) if args.date else date.today()
    start, end = day_bounds(day)
    rows = store.events_between(iso(start), iso(end))
    print(render(day, rows, _statuses(store, rules), day_zero(store)))


def cmd_day(args) -> None:
    store, rules = _open()
    day = date.fromisoformat(args.date) if args.date else date.today()
    start, end = day_bounds(day)
    statuses = {name: json.loads(value) for name, value in _statuses(store, rules).items()}
    rows, now = store.events_between(iso(start), iso(end)), datetime.now(UTC)
    notes = granola_notes.notes_between(granola_notes.notes_dir(), start, end)
    data = dayjson.build(day, rows, statuses, store.counts_by_source(), day_zero(store), now, notes)
    data["storage"] = {"bytes": config.db_path().stat().st_size, "limit": config.STORAGE_LIMIT}
    print(dayjson.dumps(data))


def cmd_note(args) -> None:
    print(json.dumps(granola_notes.read_note(granola_notes.notes_dir(), args.id)))


def cmd_period(args) -> None:
    store, _ = _open()
    anchor = date.fromisoformat(args.date) if args.date else date.today()
    first, last = period.BOUNDS[args.kind](anchor)
    now, walk = datetime.now(UTC), []
    data = period.build(store, first, last, day_zero(store), now, args.kind, walk)
    if args.kind == "year":
        data["rewind"] = rewind.view(store, data, walk, day_zero(store), now)
    print(dayjson.dumps(data))


def cmd_summarize(args) -> None:
    store, _ = _open()
    day_zero(store)
    anchor = date.fromisoformat(args.date) if args.date else date.today()
    first, last = period.BOUNDS[args.kind](anchor)
    exclude = json.loads(args.exclude) if args.exclude else []
    if args.kind == "year":
        r = (rewind.send(store, first, datetime.now(UTC), exclude) if args.send
             else rewind.prepare(store, first, last, day_zero(store), datetime.now(UTC)))
    elif args.send:
        r = summarize.send_period(store, args.kind, first, datetime.now(UTC), exclude)
    else:
        r = summarize.prepare_period(store, args.kind, first, last, datetime.now(UTC))
    if r.mode == "dry-run":
        print(f"Request built: {r.entries} {'cards' if args.kind == 'year' else 'entries'}. Nothing was sent.")
        print(f"Review the exact request in {r.audit} (or in the app),")
        date_arg = f" --date {args.date}" if args.date else ""
        print(f"then send it with `daytrace summarize {args.kind}{date_arg} --send`.")
    else:
        print(r.narrative)
        for o in r.observations:
            print(f"\n- {o['text']}\n  ({o['evidence']})")
        for group in r.next_week:
            print(f"\n{group['project']}")
            for t in group["todos"]:
                print(f"  - {t['text']}")
        if r.themes:
            print("\nThemes: " + " · ".join(r.themes))
        print(f"\n(request and reply saved in {r.audit.parent})")


def cmd_status(args) -> None:
    store, rules = _open()
    print(f"home              {config.home()}")
    print(f"tracking          since {day_zero(store).astimezone():%Y-%m-%d %H:%M}")
    counts = store.counts_by_source()
    for adapter in all_adapters(rules):
        raw = store.get_meta(f"status:{adapter.name}")
        st = json.loads(raw) if raw else None
        last = f"last sync {parse_iso(st['at']).astimezone():%m-%d %H:%M}" if st else "never synced"
        if st and not st.get("configured", True):
            last, state = "not configured", ""
        else:
            state = "" if not st or st["ok"] else f"  FAILED {st['error']}"
            state += f"  WARNING {st['warning']}" if st and st.get("warning") else ""
        print(f"{adapter.name:<17} {counts.get(adapter.name, 0):>6} events  {last}{state}")
    print(f"agent             {'installed' if launchd.plist_path().exists() else 'not installed'}")


def cmd_forget(args) -> None:
    store, _ = _open()
    start = day_bounds(date.fromisoformat(args.start))[0]
    end = day_bounds(date.fromisoformat(args.end))[1]
    print(f"deleted {store.delete_between(iso(start), iso(end))} events")


def cmd_backup(args) -> None:
    store, _ = _open()
    folder = config.backup_dir()
    folder.mkdir(mode=0o700, exist_ok=True)
    dest = folder / f"daytrace-{datetime.now():%Y-%m-%d-%H%M%S}.db"
    store.backup(dest)
    dest.chmod(0o600)
    print(f"backed up to {dest} ({dest.stat().st_size / 1024 / 1024:.1f} MB)")
    if args.start_over:
        zero = datetime.combine(date.today(), time.min).astimezone()
        deleted = store.start_over(iso(zero))
        print(f"started over: deleted {deleted} events before today; now "
              f"{config.db_path().stat().st_size / 1024 / 1024:.1f} MB")


def cmd_connect(args) -> None:
    config.load_env()
    if args.service == "granola":
        print("Sign in with your Granola account. daytrace copies your meeting notes into ~/.daytrace/notes/;")
        print("a week or month summary request gets only their topics and action items, names taken out.\n")
        granola.connect()
        print("\nConnected. Run `daytrace sync --source granola` to copy your notes.")
        return
    if args.service == "slack":
        print("Sign in with Slack (the same hosted MCP server Cursor uses). daytrace stores when you posted")
        print("and in which channel, and huddle times, never message text. No Slack app to register.")
        print("Granola notes taken in a huddle attach the same way as calendar meetings.\n")
        slack.connect()
        print("\nConnected. Run `daytrace sync --source slack` to collect your messages.")
        return
    print("Sign in with your Microsoft work or school account. daytrace asks only for read-only access to your")
    print("calendar and email metadata (subjects, times, sender domains), never message bodies.\n")
    msgraph.connect()
    print("\nConnected. Run `daytrace sync` to collect your calendar and email.")


def cmd_disconnect(args) -> None:
    done = {"granola": granola.disconnect, "outlook": msgraph.disconnect,
            "slack": slack.disconnect}[args.service]()
    print("signed out" if done else "wasn't signed in")


def cmd_at(args) -> None:
    store, _ = _open()
    print(dayjson.dumps(kb.at(store, _when(args.time), args.window, datetime.now(UTC))))


def cmd_summary(args) -> None:
    store, _ = _open()
    now = datetime.now(UTC)
    if args.start or args.end:
        if not (args.start and args.end):
            raise ValueError("a range needs both --start and --end")
        first, last, kind = date.fromisoformat(args.start), date.fromisoformat(args.end), None
    else:
        anchor = date.fromisoformat(args.date) if args.date else date.today()
        kind = args.kind
        if kind == "week":
            first, last = period.week_of(anchor)
        elif kind == "month":
            first, last = period.month_of(anchor)
        else:
            first = last = anchor
    print(dayjson.dumps(kb.summary(store, first, last, now, kind)))


def cmd_search(args) -> None:
    store, _ = _open()
    start = day_bounds(date.fromisoformat(args.start))[0] if args.start else None
    end = day_bounds(date.fromisoformat(args.end))[1] if args.end else None
    print(dayjson.dumps(kb.search(store, args.query, datetime.now(UTC), args.project, start, end)))


def cmd_kb(args) -> None:
    store, _ = _open()
    day_zero(store)
    kb.enable(store)
    print("Knowledge base is on. Cursor, Claude Code, and Claude Desktop send tool results to their model provider.")
    print("Private time stays a bare span. Slack permalinks stay out. Search covers notes and subjects.")
    print(dayjson.dumps(kb.at(store, datetime.now(UTC), 15, datetime.now(UTC))))


def cmd_mcp(args) -> None:
    mcp.serve()


def _when(value: str) -> datetime:
    if value == "now":
        return datetime.now(UTC)
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return dt.astimezone() if dt.tzinfo is None else dt


def cmd_agent(args) -> None:
    if args.action == "install":
        print(f"installed {launchd.install(args.interval * 60)}")
    else:
        launchd.uninstall()
        print("uninstalled")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="daytrace", description="Where did today go?")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="create ~/.daytrace and start tracking today").set_defaults(func=cmd_init)

    p = sub.add_parser("sync", help="collect new traces from every source")
    p.add_argument("--source", action="append", help="only this source (repeatable)")
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(func=cmd_sync)

    sub.add_parser("retag", help="apply [private] and [project_titles] title rules to stored events").set_defaults(
        func=cmd_retag)

    p = sub.add_parser("today", help="show a day")
    p.add_argument("--date", help="YYYY-MM-DD, default today")
    p.set_defaults(func=cmd_today)

    p = sub.add_parser("day", help="a day as JSON, for the desktop app")
    p.add_argument("--date", help="YYYY-MM-DD, default today")
    p.add_argument("--json", action="store_true", help="accepted for clarity; output is always JSON")
    p.set_defaults(func=cmd_day)

    p = sub.add_parser("note", help="a saved Granola note as JSON, for the desktop app")
    p.add_argument("id", help="the note's Granola id")
    p.set_defaults(func=cmd_note)

    p = sub.add_parser("period", help="a week (Sunday to Saturday), month or year as JSON, for the desktop app")
    p.add_argument("kind", choices=["week", "month", "year"])
    p.add_argument("--date", help="any day in it, YYYY-MM-DD, default today")
    p.set_defaults(func=cmd_period)

    p = sub.add_parser("summarize", help="describe a week, month or year with an LLM: build, review, then --send")
    p.add_argument("kind", choices=["week", "month", "year"])
    p.add_argument("--date", help="any day in it, YYYY-MM-DD, default today")
    p.add_argument("--send", action="store_true", help="send the request built earlier, after you reviewed it")
    p.add_argument("--exclude", help="with --send: JSON list of what the review took out")
    p.set_defaults(func=cmd_summarize)

    sub.add_parser("status", help="sources, counts, last sync").set_defaults(func=cmd_status)

    p = sub.add_parser("forget", help="delete the events stored for a date range")
    p.add_argument("start", help="YYYY-MM-DD")
    p.add_argument("end", help="YYYY-MM-DD, inclusive")
    p.set_defaults(func=cmd_forget)

    p = sub.add_parser("backup", help=f"copy the database to {config.backup_dir()}")
    p.add_argument("--start-over", action="store_true", help="then keep only today and track from today")
    p.set_defaults(func=cmd_backup)

    p = sub.add_parser("connect", help="sign in to a service that needs it")
    p.add_argument("service", choices=["outlook", "granola", "slack"])
    p.set_defaults(func=cmd_connect)

    p = sub.add_parser("disconnect", help="forget a service's sign-in")
    p.add_argument("service", choices=["outlook", "granola", "slack"])
    p.set_defaults(func=cmd_disconnect)

    p = sub.add_parser("at", help="what was happening around a time, as JSON")
    p.add_argument("time", help="ISO-8601 time, or now")
    p.add_argument("--window", type=int, default=15, help="minutes either side")
    p.set_defaults(func=cmd_at)

    p = sub.add_parser("summary", help="totals for a day, week, month, or range, as JSON")
    p.add_argument("kind", nargs="?", choices=["day", "week", "month"], default="day")
    p.add_argument("--date", help="YYYY-MM-DD inside the day, week, or month")
    p.add_argument("--start", help="YYYY-MM-DD, with --end")
    p.add_argument("--end", help="YYYY-MM-DD, inclusive")
    p.set_defaults(func=cmd_summary)

    p = sub.add_parser("search", help="search notes, subjects, and stored write-ups")
    p.add_argument("query")
    p.add_argument("--project")
    p.add_argument("--start", help="YYYY-MM-DD, inclusive")
    p.add_argument("--end", help="YYYY-MM-DD, inclusive")
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("kb", help="turn the knowledge base on for MCP clients")
    p.add_argument("action", choices=["enable"])
    p.set_defaults(func=cmd_kb)

    sub.add_parser("mcp", help="stdio MCP server for Cursor, Claude Code, and Claude Desktop").set_defaults(
        func=cmd_mcp)

    p = sub.add_parser("agent", help="install or remove the background sync agent")
    p.add_argument("action", choices=["install", "uninstall"])
    p.add_argument("--interval", type=int, default=10, help="minutes between syncs")
    p.set_defaults(func=cmd_agent)

    args = parser.parse_args(argv)
    try:
        args.func(args)
    except (NotInitialized, NotConfigured, RuntimeError, ValueError) as exc:
        sys.exit(f"daytrace: {exc}")


if __name__ == "__main__":
    main()
