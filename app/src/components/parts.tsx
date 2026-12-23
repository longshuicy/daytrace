import { openUrl } from "@tauri-apps/plugin-opener";
import { useMemo, useState, type ReactNode } from "react";
import { minutes } from "../format";
import { countBy, foldShipped, type ShippedEvent, type ShippedItem } from "../shipped";
import type { Highlights, Site } from "../types";

/** Pieces the day, week and month views share. */

type Dir = 1 | -1;

/** Click a header to sort by it; click again to reverse. */
export function useSort<K extends string>(initial: K, initialDir: Dir = 1) {
  const [sort, setSort] = useState<{ key: K; dir: Dir }>({ key: initial, dir: initialDir });
  const header = (key: K, label: string, className?: string, firstDir: Dir = 1) => (
    <th className={className} aria-sort={sort.key === key ? (sort.dir === 1 ? "ascending" : "descending") : "none"}>
      <button className="sort" onClick={() => setSort(sort.key === key ? { key, dir: -sort.dir as Dir } : { key, dir: firstDir })}>
        {label}<span className="sort-mark">{sort.key === key ? (sort.dir === 1 ? "▲" : "▼") : ""}</span>
      </button>
    </th>
  );
  const sorted = <T,>(rows: T[], value: (row: T, key: K) => string | number) =>
    [...rows].sort((a, b) => {
      const x = value(a, sort.key), y = value(b, sort.key);
      return (x < y ? -1 : x > y ? 1 : 0) * sort.dir;
    });
  return { header, sorted };
}

const ROWS = 6;     // rows a card shows before "Show more", so cards side by side stay the same height
const BROWSE = 12;  // past this many items Shipped shows a group per project

/** Narrows a week's or month's lists to one project. `project: null` is work no project claims. */
export type ProjectFilter = { project: string | null };
export type SetFilter = (filter: ProjectFilter | null) => void;
export const projectName = (p: string | null) => p ?? "No project";
export const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** The first `limit` rows until opened, and the button that opens and closes the rest. */
function useMore<T>(rows: T[], limit = ROWS) {
  const [open, setOpen] = useState(false);
  const extra = rows.length - limit;
  return {
    shown: open || extra <= 0 ? rows : rows.slice(0, limit),
    toggle: extra > 0 ? (
      <button className="link show-more" onClick={() => setOpen(!open)}>
        {open ? "Show less" : `Show ${extra} more`}
      </button>
    ) : null,
  };
}

function Search({ value, onChange, label }: { value: string; onChange: (v: string) => void; label: string }) {
  return (
    <input className="search" type="search" value={value} placeholder="Search" aria-label={label}
      onChange={(e) => onChange(e.target.value)} />
  );
}

/** A list card's label and count, the project it is narrowed to, and its search box. */
function ListHead({ label, note, filter, onFilter, children }: {
  label: string; note?: string | null; filter?: ProjectFilter | null; onFilter?: SetFilter; children?: ReactNode;
}) {
  return (
    <div className="hl-head">
      <h2 className="hl-label">{label}</h2>
      {note && <span className="hl-note">{note}</span>}
      {filter && onFilter && (
        <button className="chip filter-chip" title="Show every project" onClick={() => onFilter(null)}>
          {projectName(filter.project)}<span aria-hidden="true">✕</span>
        </button>
      )}
      {children && <div className="hl-tools">{children}</div>}
    </div>
  );
}

function ItemList({ items, limit, where, when }: {
  items: ShippedItem[]; limit: number; where: (it: ShippedItem) => string | null; when?: (date: string) => string;
}) {
  const { shown, toggle } = useMore(items, limit);
  return (
    <>
      <ul className="hl-list">
        {shown.map((it) => {
          const dates = when && it.first && it.last
            ? (it.first === it.last ? when(it.last) : `${when(it.first)} – ${when(it.last)}`) : null;
          return (
            <li key={it.key}>
              <span className="hl-left">
                {it.prefix && <span className="hl-prefix">{it.prefix}</span>}
                {it.url ? <button className="link hl-main" title={it.name} onClick={() => openUrl(it.url!)}>{it.name}</button>
                  : <span className="hl-main" title={it.name}>{it.name}</span>}
              </span>
              <span className="hl-sub">
                {it.status && <span className="tag">{it.status}</span>}
                {[where(it), dates].filter(Boolean).join(" · ")}
              </span>
            </li>
          );
        })}
      </ul>
      {toggle}
    </>
  );
}

const TYPES: Record<string, string> = { pr: "PRs", issue: "Issues", release: "Releases", wiki: "Wiki" };

/** What went out, the same card for a day, week or month. Events on the same PR, issue or page fold into one row
 * with where it stands now, under a search box and a tab per kind. A long list across projects gets a group for
 * each. `when` dates the rows of a week or month. */
export function ShippedCard({ items, when, filter, onFilter }: {
  items: ShippedEvent[]; when?: (date: string) => string; filter?: ProjectFilter | null; onFilter?: SetFilter;
}) {
  const [query, setQuery] = useState("");
  const [type, setType] = useState("");
  const [opened, setOpened] = useState<Record<string, boolean>>({});
  const all = useMemo(() => foldShipped(items), [items]);
  const browse = all.length > BROWSE;
  const q = query.trim().toLowerCase();

  const pool = all.filter((it) => (!filter || it.project === filter.project) && (!q || it.search.includes(q)));
  const types = Object.keys(TYPES).filter((t) => pool.some((it) => it.category === t));
  const picked = types.includes(type) ? type : "";
  const shown = pool.filter((it) => !picked || it.category === picked);
  const groups = countBy(shown, (it) => it.project).map(([p]) => [p, shown.filter((it) => it.project === p)] as const);
  const grouped = browse && !filter && !q && groups.length > 1;

  return (
    <section className="card hl-card" aria-label="Shipped">
      <ListHead label="Shipped" filter={filter} onFilter={onFilter}
        note={shown.length === all.length ? plural(all.length, "item") : `${shown.length} of ${all.length}`}>
        <Search value={query} onChange={setQuery} label="Search shipped" />
      </ListHead>

      {types.length > 1 && (
        <div className="segmented small" role="tablist" aria-label="Kind">
          {["", ...types].map((t) => (
            <button key={t} role="tab" aria-selected={picked === t} className={picked === t ? "on" : undefined}
              onClick={() => setType(t)}>
              {t ? `${TYPES[t]} ${pool.filter((it) => it.category === t).length}` : "All"}
            </button>
          ))}
        </div>
      )}

      {shown.length === 0 && <div className="empty">Nothing matches.</div>}
      {shown.length > 0 && !grouped && (
        <ItemList items={shown} limit={when ? 10 : ROWS} when={when} where={(it) => (filter ? it.repo : it.project ?? it.repo)} />
      )}
      {grouped && (
        <div className="hl-groups">
          {groups.map(([p, list], i) => {
            const key = p ?? "_none";
            const open = opened[key] ?? i === 0;
            return (
              <div key={key} className="hl-group">
                <button className="hl-group-head" aria-expanded={open} onClick={() => setOpened({ ...opened, [key]: !open })}>
                  <span className="mark">{open ? "▼" : "▶"}</span>
                  <span className={p ? "name" : "name muted"}>{projectName(p)}</span>
                  <span className="muted">{list.length}</span>
                  <span className="summary">
                    {countBy(list, (it) => it.status).slice(0, 3).filter(([s]) => s)
                      .map(([s, n]) => `${n} ${s!.toLowerCase()}`).join(" · ")}
                  </span>
                </button>
                {open && <div className="hl-group-body"><ItemList items={list} limit={8} when={when} where={(it) => it.repo} /></div>}
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}

/** Branches worked on, the same card for a day, week or month: the label carries the totals, which follow the
 * project filter and the search box. `wide` is the full-width card of a week or month, which shows more rows before "Show more". */
export function WorkingOnCard({ label, items, wide, filter, onFilter }: {
  label: string; items: Highlights["working_on"]; wide?: boolean; filter?: ProjectFilter | null; onFilter?: SetFilter;
}) {
  const [query, setQuery] = useState("");
  const q = query.trim().toLowerCase();
  const rows = items.filter((w) => (!filter || w.project === filter.project)
    && (!q || `${w.branch} ${w.project ?? ""}`.toLowerCase().includes(q)));
  const { shown, toggle } = useMore(rows, wide ? 8 : ROWS);
  const feature = rows.filter((w) => !w.trunk);
  const idle = feature.filter((w) => !w.commits).length;
  const note = [
    plural(feature.length, "branch", "branches"),
    plural(rows.reduce((n, w) => n + w.commits, 0), "commit"),
    idle ? `${idle} with no commits` : null,
  ].filter(Boolean).join(" · ");
  return (
    <section className="card hl-card" aria-label={label}>
      <ListHead label={label} note={note} filter={filter} onFilter={onFilter}>
        <Search value={query} onChange={setQuery} label={`Search ${label.toLowerCase()}`} />
      </ListHead>
      {rows.length === 0 && <div className="empty">Nothing matches.</div>}
      <ul className="hl-list">
        {shown.map((w) => (
          <li key={`${w.project}/${w.branch}`} className={w.trunk ? "trunk" : undefined}>
            <code className="branch" title={w.branch}>{w.branch}</code>
            <span className="hl-sub">
              {[w.project, w.minutes ? minutes(w.minutes) : null,
                w.commits ? `${w.commits} commit${w.commits === 1 ? "" : "s"}` : null].filter(Boolean).join(" · ")}
            </span>
          </li>
        ))}
      </ul>
      {toggle}
    </section>
  );
}

/** A page title without the site's name on the end of it: "Pull requests · acme/widgets · GitHub" under GitHub. */
function pageTitle(title: string, site: string) {
  const cut = title.replace(new RegExp(`\\s*[·|—–-]\\s*${site.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\s*$`, "i"), "");
  return cut || title;
}

/** Every site of the day, week or month, longest first, with the pages that took the most of its time, the
 * project it went with and how often it was opened. A search box over the first rows, the rest behind "Show
 * more". `period` adds the days a site was open on. */
export function SitesCard({ rows, period }: { rows: Site[]; period?: boolean }) {
  const [query, setQuery] = useState("");
  const q = query.trim().toLowerCase();
  const named = rows.filter((s) => s.site);
  const text = (s: Site) => [s.site, ...(s.pages ?? []).map((p) => p.title), ...(s.projects ?? [])].join(" ").toLowerCase();
  const found = q ? named.filter((s) => text(s).includes(q)) : rows;
  const { shown, toggle } = useMore(found, 8);
  const note = q ? `${found.length} of ${named.length}`
    : named.length ? `${plural(named.length, "site")} · ${minutes(rows.reduce((a, s) => a + s.minutes, 0))}` : null;
  return (
    <section className="card sites-card" aria-label="Top sites">
      <div className="hl-head">
        <h2 className="hl-label">Top sites</h2>
        {note && <span className="hl-note">{note}</span>}
        {named.length > 0 && <div className="hl-tools"><Search value={query} onChange={setQuery} label="Search sites" /></div>}
      </div>
      {!rows.length ? <div className="empty">No browsing recorded yet.</div>
        : !found.length ? <div className="empty">No site matches “{query.trim()}”.</div> : (
        <div className="table-scroll">
          <table className="bars sites">
            <colgroup>
              <col style={{ width: 220 }} /><col /><col style={{ width: 150 }} /><col style={{ width: 60 }} />
              {period && <col style={{ width: 52 }} />}<col style={{ width: 68 }} />
            </colgroup>
            <thead>
              <tr>
                <th>Site or page</th><th>Most time on</th><th>Project</th><th className="num">Visits</th>
                {period && <th className="num">Days</th>}<th className="num">Time</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((s) => (
                <tr key={s.site ?? "_other"}>
                  <td className={`name${s.site && !s.page ? "" : " muted"}`} title={s.site ?? undefined}>{s.site ?? "Other pages"}</td>
                  <td className="pages" title={s.pages?.map((p) => `${minutes(p.minutes)}  ${p.title}`).join("\n") || undefined}>
                    {s.pages?.map((p) => pageTitle(p.title, s.site!)).join("  ·  ")}
                  </td>
                  <td className="pages">{s.projects?.join(", ")}</td>
                  <td className="num">{s.visits ?? ""}</td>
                  {period && <td className="num">{s.days ?? ""}</td>}
                  <td className="num">{minutes(s.minutes)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {toggle}
    </section>
  );
}
