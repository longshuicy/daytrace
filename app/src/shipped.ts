import type { Highlights } from "./types";

/** One row of `shipped` as the CLI returns it: a single event, dated in a week or month. */
export type ShippedEvent = Highlights["shipped"][number] & { date?: string };

export type ShippedStatus = "Merged" | "Open" | "Closed" | "Commented" | "Released" | "Created" | "Edited";

/** A PR, issue, release or page, with every event it had in the day or period folded into it. */
export interface ShippedItem {
  key: string;
  url: string | null;
  category: string;
  /** "PR #58", "Issue #87", "Release", "Page"; empty when the title has no such shape. */
  prefix: string;
  name: string;
  project: string | null;
  /** The GitHub repository, when the link names one. */
  repo: string | null;
  status: ShippedStatus | null;
  /** First and last day it was touched; null in a day view, where rows carry no date. */
  first: string | null;
  last: string | null;
  events: { verb: string; date: string | null }[];
  /** Lower-cased text a search looks through. */
  search: string;
}

// "Merged PR #58: Title", "Commented on issue #3: Title", "Created page: Title", as the adapters write them.
// The feed sometimes has no title for an event: "Merged PR #222".
const TITLE = /^(.+?) (PR|issue|page|blog post)(?: #(\d+))?(?:: (.*))?$/;
const KIND: Record<string, string> = { PR: "PR", issue: "Issue", page: "Page", "blog post": "Blog post" };

function repoOf(url: string | null): string | null {
  return url ? /github\.com\/[^/]+\/([^/]+)/.exec(url)?.[1] ?? null : null;
}

function statusOf(category: string, verbs: string[]): ShippedStatus | null {
  if (category === "release") return "Released";
  if (category === "wiki") return verbs.includes("Created") ? "Created" : "Edited";
  // The last change of state wins: reopened after closed is open again.
  const state = [...verbs].reverse().find((v) => ["Merged", "Closed", "Opened", "Reopened", "Ready_for_review"].includes(v));
  if (state === "Merged") return "Merged";
  if (state === "Closed") return "Closed";
  if (state) return "Open";
  return verbs.some((v) => v.startsWith("Commented")) ? "Commented" : null;
}

/** Fold events into one item per link. The CLI lists events oldest first; a week or month comes back newest first. */
export function foldShipped(rows: ShippedEvent[]): ShippedItem[] {
  const items = new Map<string, ShippedItem>();
  for (const row of rows) {
    const m = TITLE.exec(row.title);
    const released = row.category === "release" && row.title.startsWith("Released ");
    const repo = repoOf(row.url);
    const date = row.date ?? null;
    const key = row.url ?? row.title;
    let item = items.get(key);
    if (!item) {
      item = {
        key, url: row.url, category: row.category, project: row.project, repo, status: null, first: date, last: date,
        events: [], search: "",
        prefix: m ? `${KIND[m[2]]}${m[3] ? ` #${m[3]}` : ""}` : released ? "Release" : "",
        name: m ? m[4] ?? "" : released ? [repo, row.title.slice("Released ".length)].filter(Boolean).join(" ") : row.title,
      };
      items.set(key, item);
    }
    if (!item.name && m?.[4]) item.name = m[4];
    item.events.push({ verb: m ? m[1] : released ? "Released" : "", date });
    if (date && (!item.last || date > item.last)) item.last = date;
  }
  const list = [...items.values()];
  for (const it of list) {
    if (!it.name) it.name = it.repo ?? "Untitled";
    it.status = statusOf(it.category, it.events.map((e) => e.verb));
    it.search = [it.prefix, it.name, it.repo, it.project].filter(Boolean).join(" ").toLowerCase();
  }
  // A day's rows carry no date and stay in the order they happened.
  if (!list.some((it) => it.last)) return list;
  return list.reverse().sort((a, b) => (a.last === b.last ? 0 : (a.last ?? "") < (b.last ?? "") ? 1 : -1));
}

/** How many of each, largest first. */
export function countBy<T, K>(rows: T[], key: (row: T) => K): [K, number][] {
  const counts = new Map<K, number>();
  for (const r of rows) counts.set(key(r), (counts.get(key(r)) ?? 0) + 1);
  return [...counts.entries()].sort((a, b) => b[1] - a[1]);
}
