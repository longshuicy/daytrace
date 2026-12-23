import { useMemo, useState, type ReactNode } from "react";
import { clock, colorVar, minutes } from "../format";
import { countBy, type ShippedItem } from "../shipped";
import type { Commits, Day, Note, Period, PeriodDay, PeriodKind, ProjectRow } from "../types";
import { plural, projectName, type ProjectFilter, type SetFilter } from "./parts";

/** The card at the top of a day, week or month: figures on the left, each beside its own chart on one shared
 * time axis, and where the time went by project on the right. */

const at = (date: string) => new Date(`${date}T12:00:00`);
const longDay = (date: string) => at(date).toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" });
const EMAIL = "var(--bar)";

interface ShippedProps { items: ShippedItem[]; filter: ProjectFilter | null; onFilter: SetFilter }

/** `items` is everything that shipped; the figures follow the project filter, the projects list does not. */
export function DayStats({ day, notes, openNote, items, filter, onFilter }: ShippedProps & {
  day: Day; notes: Note[]; openNote: (id: string) => void;
}) {
  const s = day.summary, c = s.counts, h = day.highlights;
  const focus = h.focus && h.focus.minutes >= 10 ? h.focus : null;
  const shipped = shippedCounts(items, filter);
  const hours = Array.from({ length: 24 }, () => 0);
  day.points.filter((p) => p.category === "commit").forEach((p) => { hours[new Date(p.at).getHours()] += 1; });
  const hh = (n: number) => `${String(n).padStart(2, "0")}:00`;
  return (
    <section className="card stats" aria-label="Day in figures">
      <div className="stats-main">
        <Row chart={<DayBar day={day} focus={focus} />}>
          <ActiveFigures active={s.active_min} meetingMin={c.meeting_min} meetings={c.meetings}
            focus={focus} when={focus ? `${clock(focus.start)}–${clock(focus.end)}` : ""}
            extra={notes.length > 0 && (
              <> · <button className="link" title={notes.map((n) => n.title || "Untitled note").join("\n")}
                onClick={() => openNote(notes[0].id)}>{plural(notes.length, "note")}</button></>
            )} />
        </Row>
        <Row chart={(
          <>
            <Squares label="Commits by hour" cells={hours.map((n, i) => ({
              key: `${i}`, n, tip: `${hh(i)}–${hh(i + 1)}: ${n ? plural(n, "commit") : "no commits"}`,
            }))} />
            <div className="stats-hours" aria-hidden="true"><span>00</span><span>06</span><span>12</span><span>18</span></div>
          </>
        )}>
          <CommitFigures commits={h.commits} />
        </Row>
        <div className="stats-tiles">
          <Tile color={colorVar("code")} label="PRs merged" value={shipped.merged} note={shipped.prs ? `of ${shipped.prs}` : ""} />
          <Tile color={colorVar("review")} label="Issues closed" value={shipped.closed} note={shipped.issues ? `of ${shipped.issues}` : ""} />
          {shipped.wiki > 0 && <Tile color={colorVar("writing")} label="Wiki edits" value={shipped.wiki} />}
          <Tile color={colorVar("comms")} label="Slack" value={c.chats_sent} />
          <Tile color={EMAIL} label="Email sent" value={c.emails_sent} note={`· ${c.emails_received} received`} />
        </div>
      </div>
      <Projects projects={s.projects} items={items} filter={filter} onFilter={onFilter} />
    </section>
  );
}

export function PeriodStats({ kind, p, items, filter, onFilter, openDay }: ShippedProps & {
  kind: PeriodKind; p: Period; openDay: (date: string) => void;
}) {
  const t = p.totals, f = p.focus, days = p.days;
  const week = kind === "week";
  const shipped = shippedCounts(items, filter);
  const events = shipped.items.flatMap((it) => it.events.map((e) => ({ date: e.date, category: it.category })));
  const when = f ? `${at(f.date).toLocaleDateString([], week ? { weekday: "short" } : { month: "short", day: "numeric" })}${week ? " " : ", "}${clock(f.start)}–${clock(f.end)}` : "";
  const average = [
    t.workdays ? `Average ${minutes(t.avg_active_min)} per workday` : "",
    t.data_days ? `Average ${minutes(t.avg_active_min_all)} per day with data` : "",
  ].filter(Boolean).join("\n");
  return (
    <section className={`card stats ${kind}`} aria-label={`${week ? "Week" : "Month"} in figures`}>
      <div className="stats-main">
        <Row chart={(
          <Columns label="Active time per day, split into meetings, longest focus and other" days={days} onOpen={openDay}
            colors={[colorVar("meeting"), colorVar("code"), "var(--bar)"]}
            values={days.map((d) => {
              const meeting = Math.min(d.meeting_min, d.active_min);
              const focus = Math.min(d.focus_min, d.active_min - meeting);
              return [meeting, focus, d.active_min - meeting - focus];
            })}
            tip={(d) => [`${minutes(d.active_min)} active`, d.meeting_min ? `${minutes(d.meeting_min)} in meetings` : "",
              d.focus_min ? `${minutes(d.focus_min)} longest focus` : ""]} />
        )}>
          <ActiveFigures active={t.active_min} meetingMin={t.meeting_min} meetings={t.meetings} focus={f} when={when} title={average} />
        </Row>
        <Row chart={(
          <Squares label="Commits per day" onOpen={openDay} cells={days.map((d) => ({
            key: d.date, n: d.commits, future: d.future, date: d.has_data ? d.date : undefined,
            tip: `${longDay(d.date)}: ${d.commits ? plural(d.commits, "commit") : "no commits"}`,
          }))} />
        )}>
          <CommitFigures commits={p.commits} />
        </Row>
        <Row className="tight" chart={(
          <Columns label="PRs, issues and wiki edits per day" days={days} colors={KINDS.map((k) => k.color)}
            values={days.map((d) => KINDS.map((k) => events.filter((e) => e.date === d.date && k.is(e.category)).length))}
            tip={(_, v) => KINDS.map((k, i) => (v[i] ? `${v[i]} ${k.name}` : ""))} />
        )}>
          <Figure color={colorVar("code")} value={shipped.merged}>of {shipped.prs} PRs merged</Figure>
          <Figure color={colorVar("review")} value={shipped.closed}>of {shipped.issues} issues closed</Figure>
          {shipped.wiki > 0 && <Figure color={colorVar("writing")} value={shipped.wiki}>wiki edit{shipped.wiki === 1 ? "" : "s"}</Figure>}
        </Row>
        <Row chart={(
          <Columns label="Slack and email per day" days={days} colors={[colorVar("comms"), EMAIL]}
            values={days.map((d) => [d.chats_sent, d.emails_sent])}
            tip={(d) => [d.chats_sent ? `${d.chats_sent} on Slack` : "", d.emails_sent ? `${plural(d.emails_sent, "email")} sent` : ""]} />
        )}>
          <Figure color={colorVar("comms")} value={t.chats_sent}>Slack</Figure>
          <Figure color={EMAIL} value={t.emails_sent}>email sent · {t.emails_received} received</Figure>
        </Row>
        <Row className="axis" chart={(
          <div className="stats-columns" style={gridOf(days)} aria-hidden="true">
            {days.map((d) => {
              const n = at(d.date).getDate();
              return <span key={d.date}>{week ? at(d.date).toLocaleDateString([], { weekday: "short" }) : n === 1 || n % 5 === 0 ? n : ""}</span>;
            })}
          </div>
        )} />
      </div>
      <Projects projects={p.projects} items={items} filter={filter} onFilter={onFilter} />
    </section>
  );
}

/** Figures on the left, their chart on the right. */
function Row({ chart, className, children }: { chart: ReactNode; className?: string; children?: ReactNode }) {
  return (
    <div className={`stats-row${className ? ` ${className}` : ""}`}>
      <div className="stats-figures">{children}</div>
      <div className="stats-chart">{chart}</div>
    </div>
  );
}

function Figure({ color, value, children }: { color: string; value: ReactNode; children: ReactNode }) {
  return (
    <span className="stats-figure">
      <span className="swatch" style={{ background: color }} />
      <span className="text"><b>{value}</b> {children}</span>
    </span>
  );
}

function Tile({ color, label, value, note }: { color: string; label: string; value: number; note?: string }) {
  return (
    <div>
      <div className="stats-tile-label"><span className="swatch" style={{ background: color }} />{label}</div>
      <div className="stats-tile-value"><b>{value}</b> {note}</div>
    </div>
  );
}

function ActiveFigures({ active, meetingMin, meetings, focus, when, title, extra }: {
  active: number; meetingMin: number; meetings: number; focus: { minutes: number; label: string } | null; when: string;
  title?: string; extra?: ReactNode;
}) {
  return (
    <div className="stats-active">
      <div className="stats-total" title={title || undefined}><b>{minutes(active)}</b> active</div>
      <Figure color={colorVar("meeting")} value={minutes(meetingMin)}>in {plural(meetings, "meeting")}{extra}</Figure>
      <Figure color={colorVar("code")} value={focus ? minutes(focus.minutes) : "—"}>longest focus</Figure>
      {focus && <div className="stats-when" title={`${focus.label} · ${when}`}>{focus.label} · {when}</div>}
    </div>
  );
}

function CommitFigures({ commits: c }: { commits: Commits | null }) {
  if (!c) return <span>No commits yet</span>;
  return (
    <>
      <span className="stats-lines"><b className="added">+{c.insertions}</b> <b className="removed">−{c.deletions}</b></span>
      <span title={c.private ? `Including ${plural(c.private, "private commit")}` : undefined}>
        {plural(c.count, "commit")} · {plural(c.files, "file")}
      </span>
    </>
  );
}

/** What a day's column of shipped work is made of, bottom to top, in the activity colors. */
const KINDS: { name: string; color: string; is: (category: string) => boolean }[] = [
  { name: "on PRs and releases", color: colorVar("code"), is: (c) => c === "pr" || c === "release" },
  { name: "on issues", color: colorVar("review"), is: (c) => c === "issue" },
  { name: "wiki edits", color: colorVar("writing"), is: (c) => c === "wiki" },
  { name: "other", color: colorVar("other"), is: (c) => !["pr", "release", "issue", "wiki"].includes(c) },
];

function shippedCounts(all: ShippedItem[], filter: ProjectFilter | null) {
  const items = all.filter((it) => !filter || it.project === filter.project);
  const count = (category: string, status?: string) =>
    items.filter((it) => it.category === category && (!status || it.status === status)).length;
  return {
    items, prs: count("pr"), merged: count("pr", "Merged"), issues: count("issue"), closed: count("issue", "Closed"),
    wiki: items.filter((it) => it.category === "wiki").reduce((n, it) => n + it.events.length, 0),  // edits, not pages
  };
}

const gridOf = (cells: unknown[]) => ({
  gridTemplateColumns: `repeat(${cells.length}, minmax(0, 1fr))`, gap: cells.length <= 7 ? 14 : 3,
});

const CHART_HEIGHT = 56;  // the same for every row, so no chart outweighs the others

/** One stacked column per day, first value at the bottom. With `onOpen` a day with data opens on a click. */
function Columns({ label, days, colors, values, tip, onOpen }: {
  label: string; days: PeriodDay[]; colors: string[]; values: number[][];
  tip: (day: PeriodDay, values: number[]) => string[]; onOpen?: (date: string) => void;
}) {
  const sum = (v: number[]) => v.reduce((a, b) => a + b, 0);
  const max = Math.max(...values.map(sum), 1);
  return (
    <div className="stats-columns" role={onOpen ? "group" : "img"} aria-label={label} style={{ ...gridOf(days), height: CHART_HEIGHT }}>
      {days.map((d, i) => {
        const v = values[i];
        const lines = sum(v) ? tip(d, v).filter(Boolean) : ["nothing"];
        const title = `${longDay(d.date)}: ${lines.join("\n")}`;
        const body = sum(v) === 0 ? <span className={d.future ? "stub future" : "stub"} />
          : v.map((n, j) => n > 0 && <span key={j} style={{ height: `${(n / max) * 100}%`, background: colors[j] }} />);
        // The button lies over the bars: WebKit, which the desktop app runs in, misplaces bars laid out inside one.
        return (
          <div key={d.date} className="stats-column" title={title}>
            {body}
            {onOpen && d.has_data && <button title={title} aria-label={title} onClick={() => onOpen(d.date)} />}
          </div>
        );
      })}
    </div>
  );
}

interface Square { key: string; n: number; tip: string; date?: string; future?: boolean }

/** Commits as squares that darken with the count, on the same grid as the columns above and below. */
function Squares({ label, cells, onOpen }: { label: string; cells: Square[]; onOpen?: (date: string) => void }) {
  const most = Math.max(...cells.map((c) => c.n), 1);
  return (
    <div className="stats-squares" role={onOpen ? "group" : "img"} aria-label={label} style={gridOf(cells)}>
      {cells.map((c) => {
        const fill = c.n > 0 && <i style={{ opacity: [0.35, 0.55, 0.78, 1][Math.ceil((c.n / most) * 4) - 1] }} />;
        return onOpen && c.date
          ? <button key={c.key} title={c.tip} aria-label={c.tip} onClick={() => onOpen(c.date!)}>{fill}</button>
          : <span key={c.key} className={c.future ? "future" : undefined} title={c.tip}>{fill}</span>;
      })}
    </div>
  );
}

/** The 24 hours as one bar: first to last activity, with the meetings and the longest focus on it. */
function DayBar({ day, focus }: { day: Day; focus: Day["highlights"]["focus"] }) {
  const { first, last } = day.summary;
  const from = +new Date(day.start), span = +new Date(day.end) - from;
  const pos = (iso: string) => Math.min(Math.max(((+new Date(iso) - from) / span) * 100, 0), 100);
  const box = (start: string, end: string) => ({ left: `${pos(start)}%`, width: `${pos(end) - pos(start)}%` });
  const range = (b: { start: string; end: string }) => `${clock(b.start)}–${clock(b.end)}`;
  const meetings = day.blocks.filter((b) => b.group === "meeting");
  // Share of the bar a time and a time range take up as text, so labels that would touch are left out.
  const TIME = 12, RANGE = 22;
  const a = first ? pos(first) : 0, z = last ? pos(last) : 0;
  const apart = z - a >= 2 * TIME;
  const focusAt = focus ? pos(focus.start) : 0;
  const focusFits = apart && focusAt >= a + TIME && focusAt + RANGE <= z - TIME;
  return (
    <div className="day-bar" role="img" aria-label={first && last
      ? [`Active from ${clock(first)} to ${clock(last)}`, ...meetings.map((b) => `meeting ${range(b)}`),
        focus ? `longest focus ${range(focus)}` : ""].filter(Boolean).join(", ")
      : "No activity yet"}>
      {first && last && (apart
        ? <>
          <span className="time" style={{ left: `${a}%` }}>{clock(first)}</span>
          <span className="time" style={{ right: `${100 - z}%` }}>{clock(last)}</span>
        </>
        : <span className="time" style={a > 100 - RANGE ? { right: `${100 - z}%` } : { left: `${a}%` }}>{clock(first)}–{clock(last)}</span>)}
      {focus && focusFits && <span className="time" style={{ left: `${focusAt}%` }}>{range(focus)}</span>}
      <div className="track">
        {first && last && <div className="window" style={box(first, last)} />}
        {meetings.map((b, i) => (
          <div key={i} style={{ ...box(b.start, b.end), background: colorVar("meeting") }} title={`${b.titles[0] ?? "Meeting"}, ${range(b)}`} />
        ))}
        {focus && <div style={{ ...box(focus.start, focus.end), background: colorVar("code") }} title={`Longest focus: ${focus.label}, ${range(focus)}`} />}
      </div>
    </div>
  );
}

/** "solar-dashboard" is SD, "abc" ABC, "widgets" WI. */
function initials(name: string): string {
  const words = name.split(/[^\p{L}\p{N}]+/u).filter(Boolean);
  if (words.length > 1) return words.slice(0, 3).map((w) => w[0]).join("").toUpperCase();
  const word = words[0] ?? name;
  return (word.length <= 3 ? word : word.slice(0, 2)).toUpperCase();
}

/** A short code per project, in the order given. A code already taken gets another letter: SD, then SDI. */
function codesOf(names: string[]): Map<string, string> {
  const codes = new Map<string, string>(), taken = new Set<string>();
  for (const name of names) {
    const base = initials(name);
    const last = name.split(/[^\p{L}\p{N}]+/u).filter(Boolean).pop() ?? "";
    const letters = [...last.toUpperCase().slice(1)];
    const code = [base, ...letters.map((c) => base.slice(0, 2) + c)].find((c) => !taken.has(c)) ?? base;
    taken.add(code);
    codes.set(name, code);
  }
  return codes;
}

const IN_BAR = 4, IN_LIST = 7;
type Slice = { project: string | null; minutes: number; shipped: number; commits: number };

/** Where the period went by project, by time or by shipped items: one bar, then a row each. A row or a part of
 * the bar narrows the shipped figures and the lists below to its project. */
function Projects({ projects, items, filter, onFilter }: ShippedProps & { projects: ProjectRow[] }) {
  const [by, setBy] = useState<"minutes" | "shipped">("minutes");
  const [open, setOpen] = useState(false);
  const rows = useMemo(() => {
    const count = new Map(countBy(items, (it) => it.project));
    const names = [...new Set([...projects.map((r) => r.project), ...count.keys()])];
    return names.map((project): Slice => {
      const row = projects.find((r) => r.project === project);
      return { project, minutes: row?.minutes ?? 0, shipped: count.get(project) ?? 0, commits: row?.commits ?? 0 };
    }).sort((a, b) => b[by] - a[by] || b.minutes - a.minutes || b.shipped - a.shipped);
  }, [projects, items, by]);

  // Coded by time whichever measure is on, so a project keeps its code.
  const codes = useMemo(() => codesOf([...rows].sort((a, b) => b.minutes - a.minutes || b.shipped - a.shipped)
    .flatMap((r) => r.project ?? [])), [rows]);
  const code = (r: Slice) => (r.project ? codes.get(r.project)! : "");

  const total = rows.reduce((a, r) => a + r[by], 0);
  const counted = rows.filter((r) => r[by] > 0);
  // A single project left over takes its own place in the bar rather than a "+1".
  const head = counted.length > IN_BAR + 1 ? counted.slice(0, IN_BAR) : counted;
  const rest = rows.slice(head.length);
  const restSum = rest.reduce((a, r) => a + r[by], 0);
  const shown = open ? rows : rows.slice(0, IN_LIST);
  const extra = rows.length - IN_LIST;

  const say = (r: Slice) => [minutes(r.minutes), plural(r.shipped, "shipped item"), r.commits ? plural(r.commits, "commit") : ""].filter(Boolean).join(" · ");
  const isOn = (r: Slice) => !!filter && filter.project === r.project;
  const pick = (r: Slice) => onFilter(isOn(r) ? null : { project: r.project });
  const fits = (r: Slice) => r[by] / total >= (r.project ? 0.027 * code(r).length : 0.22);

  return (
    <section className="stats-projects" aria-label="Projects">
      <div className="stats-projects-head">
        <span><b>{by === "minutes" ? minutes(total) : total}</b> {by === "minutes" ? "tracked" : "shipped"}</span>
        <div className="segmented" role="group" aria-label="Measure projects by">
          {([["minutes", "Time"], ["shipped", "Shipped"]] as const).map(([key, name]) => (
            <button key={key} aria-pressed={by === key} className={by === key ? "on" : undefined} onClick={() => setBy(key)}>{name}</button>
          ))}
        </div>
      </div>
      {total > 0 && (
        <div className="project-bar" role="img" aria-label={`${by === "minutes" ? "Tracked time" : "Shipped items"} by project`}>
          {head.map((r) => (
            <div key={r.project ?? "_none"} className={`${r.project ? "part" : "part none"}${filter && !isOn(r) ? " dim" : ""}`}
              style={{ flexGrow: r[by] }} title={`${projectName(r.project)}: ${say(r)}`} onClick={() => pick(r)}>
              {fits(r) && (code(r) || "No project")}
            </div>
          ))}
          {restSum > 0 && (
            <div className={`part rest${filter && !rest.some(isOn) ? " dim" : ""}`} style={{ flexGrow: restSum }}
              title={rest.map((r) => `${projectName(r.project)}: ${say(r)}`).join("\n")}>+{rest.length}</div>
          )}
        </div>
      )}
      {rows.length === 0 && <div className="muted">No projects yet</div>}
      {shown.map((r) => (
        <button key={r.project ?? "_none"} className={isOn(r) ? "project-row on" : "project-row"} aria-pressed={isOn(r)}
          title={isOn(r) ? "Show every project" : `Show only ${projectName(r.project)}\n${say(r)}`} onClick={() => pick(r)}>
          <span className={r.project ? "code" : "code none"} aria-hidden="true">{code(r)}</span>
          <span className="name">{projectName(r.project)}</span>
          <span className="commits">{r.commits > 0 && plural(r.commits, "commit")}</span>
          <span className="value">{by === "minutes" ? (r.minutes ? minutes(r.minutes) : "") : r.shipped || ""}</span>
        </button>
      ))}
      {extra > 0 && (
        <div className="project-more">
          <span aria-hidden="true">{open ? "−" : "+"}</span>
          <button className="link" onClick={() => setOpen(!open)}>{open ? "Show less" : `Show ${extra} more`}</button>
        </div>
      )}
    </section>
  );
}
