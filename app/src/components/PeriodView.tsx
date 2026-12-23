import { useMemo, useState, type ReactNode } from "react";
import { summarizePeriod, usePeriod } from "../api";
import { GROUP_LABEL, ago, minutes, shiftDate, today } from "../format";
import { foldShipped } from "../shipped";
import type { Exclusion, Period, PeriodKind, ReviewEntry, ReviewRequest, TodoGroup } from "../types";
import { ShippedCard, SitesCard, WorkingOnCard, type ProjectFilter } from "./parts";
import { PeriodStats } from "./Stats";

const parse = (iso: string) => new Date(`${iso}T12:00:00`);
const iso = (d: Date) => d.toLocaleDateString("en-CA");
const fmt = (s: string, o: Intl.DateTimeFormatOptions) => parse(s).toLocaleDateString([], o);

type Kind = Exclude<PeriodKind, "year">;  // a year has its own view

/** First and last day of the week (Sunday to Saturday), month or year around a date, as the CLI computes them. */
export function bounds(kind: PeriodKind, date: string): [string, string] {
  const d = parse(date);
  if (kind === "week") {
    const start = new Date(d.getFullYear(), d.getMonth(), d.getDate() - d.getDay());
    return [iso(start), iso(new Date(start.getFullYear(), start.getMonth(), start.getDate() + 6))];
  }
  if (kind === "year") return [`${date.slice(0, 4)}-01-01`, `${date.slice(0, 4)}-12-31`];
  return [iso(new Date(d.getFullYear(), d.getMonth(), 1)), iso(new Date(d.getFullYear(), d.getMonth() + 1, 0))];
}

/** The first day of the week, month or year n periods away. */
export function shiftPeriod(kind: PeriodKind, date: string, n: number): string {
  const [start] = bounds(kind, date);
  if (kind === "week") return shiftDate(start, 7 * n);
  const d = parse(start);
  if (kind === "year") return iso(new Date(d.getFullYear() + n, 0, 1));
  return iso(new Date(d.getFullYear(), d.getMonth() + n, 1));
}

/** "This week", "Oct 11–17", "Sep 27 – Oct 3"; "October 2026"; "2026". */
export function periodLabel(kind: PeriodKind, date: string): string {
  const [start, end] = bounds(kind, date);
  if (kind === "year") return start.slice(0, 4);
  if (kind === "month") return fmt(start, { month: "long", year: "numeric" });
  const now = today();
  if (start <= now && now <= end) return "This week";
  return range(start, end, "short");
}

function range(start: string, end: string, month: "short" | "long"): string {
  const sameMonth = start.slice(0, 7) === end.slice(0, 7);
  return sameMonth
    ? `${fmt(start, { month, day: "numeric" })}–${parse(end).getDate()}`
    : `${fmt(start, { month, day: "numeric" })} – ${fmt(end, { month, day: "numeric" })}`;
}

/** A week or month: one card of totals beside their charts, then the written summary and the lists of sites,
 * shipped work and branches. */
export default function PeriodView({ kind, date, openDay }: { kind: Kind; date: string; openDay: (d: string) => void }) {
  const { data: p, error } = usePeriod(kind, date);
  const [start, end] = bounds(kind, date);
  return (
    <>
      <header className="day-head">
        <h1>{kind === "week" ? `Week of ${range(start, end, "long")}` : fmt(start, { month: "long", year: "numeric" })}</h1>
        {p && kind === "month" && <p className="subline">{coverage(p)}</p>}
      </header>
      {error && <div className="notice error">Couldn't load this {kind}: {error}</div>}
      {p && p.start === start && <Body key={`${kind}/${p.start}`} kind={kind} p={p} openDay={openDay} />}
    </>
  );
}

/** How much of the month has data; a week's chart shows that by itself. */
export function coverage(p: Period): string {
  const days = p.days.filter((d) => d.has_data);
  const soFar = p.elapsed < p.days.length ? " so far" : "";
  const names = days.length && days.length <= 3
    ? ` · ${days.map((d) => fmt(d.date, { month: "long", day: "numeric" })).join(", ")}`
    : "";
  return `Data for ${days.length} of ${p.elapsed} day${p.elapsed === 1 ? "" : "s"}${soFar}${names}`;
}

function Body({ kind, p, openDay }: { kind: Kind; p: Period; openDay: (d: string) => void }) {
  const when = (d: string) => fmt(d, kind === "week" ? { weekday: "short", month: "short", day: "numeric" } : { month: "short", day: "numeric" });
  // One project at a time: set from the projects list, it narrows the shipped figures and the lists.
  const [filter, setFilter] = useState<ProjectFilter | null>(null);
  const all = useMemo(() => foldShipped(p.shipped), [p.shipped]);
  return (
    <>
      <PeriodStats kind={kind} p={p} items={all} filter={filter} onFilter={setFilter} openDay={openDay} />

      <PeriodStory kind={kind} p={p} />

      <SitesCard rows={p.sites} period />
      {p.shipped.length > 0 && <ShippedCard items={p.shipped} when={when} filter={filter} onFilter={setFilter} />}
      {p.working_on.length > 0 && <WorkingOnCard label="Worked on" items={p.working_on} wide filter={filter} onFilter={setFilter} />}
    </>
  );
}

/** The LLM's look back at the week or month. Nothing is sent until the exact request has been reviewed here. */
function PeriodStory({ kind, p }: { kind: PeriodKind; p: Period }) {
  const [busy, setBusy] = useState<"build" | "send" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const story = p.story;
  const hasData = p.days.some((d) => d.has_data);

  const run = (send: boolean, exclude: Exclusion[] = []) => {
    setBusy(send ? "send" : "build");
    setError(null);
    summarizePeriod(kind, p.start, send, exclude).catch((e) => setError(String(e))).finally(() => setBusy(null));
  };

  if (story?.request) {
    return (
      <section className="card period-story" aria-label={`Review your ${kind}'s request`}>
        <Review kind={kind} request={story.request} audit={story.audit} busy={busy}
          onSend={(exclude) => run(true, exclude)} onRebuild={() => run(false)} />
        {error && <div className="notice error">{error}</div>}
      </section>
    );
  }

  return (
    <section className="card period-story" aria-label={`Your ${kind}`}>
      <div className="card-head">
        <h2>Your {kind}</h2>
        {story?.themes.length ? <div className="themes">{story.themes.map((t) => <span key={t} className="chip">{t}</span>)}</div> : null}
        <div className="actions">
          <button className={story?.narrative ? "quiet" : "primary"} disabled={!!busy || !hasData} onClick={() => run(false)}>
            {busy ? "Building…" : story?.narrative ? "Write again" : "Write summary"}
          </button>
        </div>
      </div>
      {story?.narrative ? (
        <>
          <p className="narrative">{story.narrative}</p>
          <p className="caption">
            Written by {story.model} {ago(story.generated_at)} from the request you reviewed. Inferred: check it against the days.
          </p>
        </>
      ) : (
        <p className="muted">
          {hasData
            ? `No summary yet. You'll see exactly what would be sent to the model and can take anything out before it leaves.`
            : `Nothing recorded this ${kind} yet.`}
        </p>
      )}
      {story?.narrative && (story.observations?.length > 0 || story.next_week?.length > 0) && (
        <div className="story-cols">
          {story.observations?.length > 0 && (
            <Paged label="Worth a look" count={story.observations.length}>
              {(i) => {
                const o = story.observations[i];
                return (
                  <>
                    <p><span className="obs-kind">{OBSERVATION_LABEL[o.kind] ?? o.kind}</span></p>
                    <p>{o.text}</p>
                    {o.evidence && <p className="obs-evidence">{o.evidence}</p>}
                  </>
                );
              }}
            </Paged>
          )}
          {kind === "week" && story.next_week?.length > 0 && <NextWeek groups={story.next_week} />}
        </div>
      )}
      {error && <div className="notice error">{error}</div>}
    </section>
  );
}

/** A box that shows one of its pages at a time, with back and forward under it. */
function Paged({ label, count, tools, children }: { label: string; count: number; tools?: ReactNode; children: (page: number) => ReactNode }) {
  const [page, setPage] = useState(0);
  const i = Math.min(page, count - 1);
  return (
    <div className="story-box">
      <div className="box-head"><div className="box-label">{label}</div>{tools}</div>
      <div className="page">{children(i)}</div>
      {count > 1 && (
        <div className="pager">
          <button className="quiet small" aria-label="Previous" disabled={i === 0} onClick={() => setPage(i - 1)}>‹</button>
          <span>{i + 1} of {count}</span>
          <button className="quiet small" aria-label="Next" disabled={i === count - 1} onClick={() => setPage(i + 1)}>›</button>
        </div>
      )}
    </div>
  );
}

const OBSERVATION_LABEL: Record<string, string> = {
  thread: "Thread",
  open_loop: "Open loop", recurring: "Recurring", time_vs_weight: "Time vs. weight", pattern: "Pattern",
};

/** The week's draft todo list for the next one, a project at a time, to copy into your own list. */
function NextWeek({ groups }: { groups: TodoGroup[] }) {
  const [copied, setCopied] = useState(false);
  const copy = () => {
    const text = groups.map((g) => [g.project, ...g.todos.map((t) => `- ${t.text}`)].join("\n")).join("\n\n");
    navigator.clipboard.writeText(text).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    });
  };
  return (
    <Paged label="Draft for next week" count={groups.length}
      tools={<button className="quiet small" title="Copy every project's todos" onClick={copy}>{copied ? "Copied" : "Copy todos"}</button>}>
      {(i) => (
        <div className="todo-group">
          <div className="todo-project">{groups[i].project}</div>
          <ul>
            {groups[i].todos.map((t, j) => (
              <li key={j}>
                {t.text}
                {t.why && <span className="todo-why">{t.why}</span>}
              </li>
            ))}
          </ul>
        </div>
      )}
    </Paged>
  );
}

const FIELDS = [["titles", "Titles"], ["channels", "Channels"], ["sites", "Sites and pages"], ["branches", "Branches"]] as const;
const MEETING_FIELDS = [["topics", "Topics"], ["mine", "Mine"], ["waiting", "Waiting on"], ["unassigned", "Unassigned"]] as const;

function entryName(e: ReviewEntry): string {
  if (e.kind === "meeting") return "Meetings";
  return e.project ?? (e.group ? GROUP_LABEL[e.group] : e.key);
}

/** The request as it would leave, entry by entry. Untick an entry or click a title, site or branch to keep it out. */
function Review({ kind, request, audit, busy, onSend, onRebuild }: {
  kind: PeriodKind; request: ReviewRequest; audit: string | null; busy: "build" | "send" | null;
  onSend: (exclude: Exclusion[]) => void; onRebuild: () => void;
}) {
  const [out, setOut] = useState<Set<string>>(new Set());
  const id = (entry: string, field?: string, value?: string) => JSON.stringify([entry, field ?? null, value ?? null]);
  const toggle = (k: string) => setOut((s) => {
    const next = new Set(s);
    if (!next.delete(k)) next.add(k);
    return next;
  });
  const mid = (meeting: string, field?: string, value?: string) => JSON.stringify(["meeting", meeting, field ?? null, value ?? null]);
  const exclusions: Exclusion[] = [...out].map((k) => {
    const parts = JSON.parse(k);
    if (parts[0] === "meeting" && parts.length === 4) {
      const [, meeting, field, value] = parts;
      return field ? { meeting, field, value } : { meeting };
    }
    const [entry, field, value] = parts;
    return field ? { entry, field, value } : { entry };
  });
  const meetings = request.meetings ?? [];
  const kept = request.entries.filter((e) => !out.has(id(e.key))).length;
  const privateMin = request.private.minutes;

  return (
    <>
      <div className="card-head">
        <h2>Review before sending</h2>
        <div className="actions">
          <button className="quiet" disabled={!!busy} onClick={onRebuild}>{busy === "build" ? "Building…" : "Rebuild"}</button>
          <button className="primary" disabled={!!busy || kept === 0} onClick={() => onSend(exclusions)}>
            {busy === "send" ? "Sending…" : `Send ${kept} of ${request.entries.length}`}
          </button>
        </div>
      </div>
      <p className="review-note">
        This is everything the request for {request.period} holds. Nothing has left your Mac. Untick an entry to leave it
        out, or click a title, channel, site or branch to remove just that.
      </p>
      <ul className="review-list">
        {request.entries.map((e) => {
          const off = out.has(id(e.key));
          const counts = Object.entries(e.counts).map(([c, n]) => `${n} ${c}${n === 1 ? "" : "s"}`).join(" · ");
          return (
            <li key={e.key} className={off ? "off" : undefined}>
              <label className="review-entry">
                <input type="checkbox" checked={!off} onChange={() => toggle(id(e.key))} />
                <span className="review-name">{entryName(e)}</span>
                <span className="muted tabular">{minutes(e.minutes)} · {e.days.join(", ")}{counts && ` · ${counts}`}</span>
              </label>
              {!off && FIELDS.map(([field, label]) => {
                const values = field === "sites" ? Object.keys(e.sites) : (e[field] ?? []);
                if (!values.length) return null;
                return (
                  <div key={field} className="review-field">
                    <span className="review-label">{label}</span>
                    <div className="review-values">
                      {values.map((v) => {
                        const k = id(e.key, field, v);
                        return (
                          <button key={v} className={`review-chip${out.has(k) ? " off" : ""}`} onClick={() => toggle(k)}
                            aria-pressed={!out.has(k)} title={out.has(k) ? "Left out. Click to include" : "Click to leave out"}>
                            {v}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                );
              })}
            </li>
          );
        })}
      </ul>
      {meetings.length > 0 && (
        <>
          <h3 className="review-heading">Meeting notes</h3>
          <p className="review-note">
            Topics and action items from your Granola notes, with people's names replaced by [person]. A name that was
            missed can be clicked out.
          </p>
          <ul className="review-list">
            {meetings.map((m) => {
              const off = out.has(mid(m.key));
              return (
                <li key={m.key} className={off ? "off" : undefined}>
                  <label className="review-entry">
                    <input type="checkbox" checked={!off} onChange={() => toggle(mid(m.key))} />
                    <span className="review-name">{m.title ?? "Not on the calendar"}</span>
                    <span className="muted tabular">{[m.project, m.day, m.time].filter(Boolean).join(" · ")}</span>
                  </label>
                  {!off && MEETING_FIELDS.map(([field, label]) => m[field].length > 0 && (
                    <div key={field} className="review-field">
                      <span className="review-label">{label}</span>
                      <div className="review-values">
                        {m[field].map((v) => {
                          const k = mid(m.key, field, v);
                          return (
                            <button key={v} className={`review-chip${out.has(k) ? " off" : ""}`} onClick={() => toggle(k)}
                              aria-pressed={!out.has(k)} title={out.has(k) ? "Left out. Click to include" : "Click to leave out"}>
                              {v}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  ))}
                </li>
              );
            })}
          </ul>
        </>
      )}
      <p className="review-note muted">
        Also sent: totals for the {kind} and for each of {request.days.length} day{request.days.length === 1 ? "" : "s"} with
        data (active and meeting minutes, first and last activity, project switches, back-to-back meetings, focus
        stretches and what ended them, time outside 9–5)
        {privateMin ? `, private time as one total (${minutes(privateMin)})` : ""}
        {request.also.episodes ? `, and a count of ${request.also.episodes} short bits too small to list` : ""}.
        {audit && <> The full request is saved at <code className="path inline">{audit}</code>.</>}
      </p>
    </>
  );
}
