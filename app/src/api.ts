import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { useCallback, useEffect, useState } from "react";
import type { Day, Exclusion, Period, PeriodKind, RewindExclusion, SavedNote } from "./types";

export const loadDay = (date?: string) => invoke<Day>("day", { date: date ?? null });
export const loadNote = (id: string) => invoke<SavedNote>("note", { id });
export const loadPeriod = (kind: PeriodKind, date: string) => invoke<Period>("period", { kind, date });
export const syncNow = () => invoke<string>("sync_now");
/** Build the week's, month's or year's request for review (send false), or send the reviewed request minus exclusions. */
export const summarizePeriod = (kind: PeriodKind, date: string, send: boolean, exclude: (Exclusion | RewindExclusion)[] = []) =>
  invoke<string>("summarize", { date, send, period: kind, exclude: send ? JSON.stringify(exclude) : null });
/** Copy the database to ~/.daytrace/backups; with startOver, then keep only today. */
export const backup = (startOver: boolean) => invoke<string>("backup", { startOver });
/** Save the picture to share in Downloads; returns where. */
export const savePicture = (year: number, png: Uint8Array) =>
  invoke<string>("save_picture", { year, png: Array.from(png) });
export const showDay = (date?: string) => invoke("show_day", { date: date ?? null });

const REFRESH_MS = 60_000;

/** A day's data, reloaded every minute, after any sync, and when the window regains focus. */
export function useDay(date?: string) {
  const { data: day, error, syncing, reload } = useLive(useCallback(() => loadDay(date), [date]));
  return { day, error, syncing, reload };
}

/** A week's, month's or year's data, refreshed like useDay; a year, slower to add up, only after a sync or on focus. */
export function usePeriod(kind: PeriodKind, date: string) {
  return useLive(useCallback(() => loadPeriod(kind, date), [kind, date]), kind !== "year");
}

function useLive<T>(load: () => Promise<T>, everyMinute = true) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [syncing, setSyncing] = useState(false);

  const reload = useCallback(() => {
    load().then(
      (d) => { setData(d); setError(null); },
      (e) => setError(String(e)),
    );
  }, [load]);

  useEffect(() => {
    reload();
    const timer = everyMinute ? window.setInterval(reload, REFRESH_MS) : undefined;
    window.addEventListener("focus", reload);
    const offs = [
      listen("syncing", () => setSyncing(true)),
      listen("synced", () => { setSyncing(false); reload(); }),
    ];
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("focus", reload);
      offs.forEach((p) => p.then((off) => off()));
    };
  }, [reload, everyMinute]);

  return { data, error, syncing, reload };
}
