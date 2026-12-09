import { useEffect, useState } from "react";

/* eslint-disable @typescript-eslint/no-explicit-any */
export type Json = any;

/** Static snapshot mode: the site reads exported JSON files instead of the live API. */
export const STATIC = import.meta.env.VITE_STATIC === "1";

const cache = new Map<string, Promise<Json>>();

function getJson(url: string): Promise<Json> {
  return fetch(url).then(async (r) => {
    if (!r.ok) {
      let msg = `${r.status} ${r.statusText}`;
      try { msg = (await r.json()).detail ?? msg; } catch { /* not json */ }
      throw new Error(msg);
    }
    return r.json();
  });
}

/** Map an API route to its file in the static snapshot. */
async function staticFetch(url: string): Promise<Json> {
  const u = new URL(url, "http://x");
  const p = u.pathname.replace(/^\/api\//, "");
  if (p === "search") {
    const q = (u.searchParams.get("q") || "").toUpperCase();
    const idx: Json[] = await getJson("./data/company/index.json");
    return idx.filter((r) => r.ticker.startsWith(q) || r.name.toUpperCase().includes(q)).slice(0, 10);
  }
  if (p.startsWith("company/")) {
    const t = p.split("/")[1].toUpperCase();
    try { return await getJson(`./data/company/${t}.json`); }
    catch {
      const idx: Json[] = await getJson("./data/company/index.json");
      throw new Error(`${t} is not in this shared snapshot. Snapshot tickers: ${idx.map((r) => r.ticker).join(", ")}. `
        + "Searching any US-listed company needs the live server (see the project README).");
    }
  }
  if (p === "insiders/recent") {
    const rows: Json[] = await getJson("./data/insiders/recent_signals.json");
    const sig = u.searchParams.get("signal");
    return (sig ? rows.filter((r) => r.signal === sig) : rows).slice(0, Number(u.searchParams.get("limit") || 60));
  }
  if (p === "validation") return getJson("./data/validation.json");
  const name = p.endsWith("/recent") ? p.replace(/recent$/, "recent_signals") : p;
  return getJson(`./data/${name}.json`);
}

export function fetchJson(url: string, useCache = true): Promise<Json> {
  if (useCache && cache.has(url)) return cache.get(url)!;
  const p = STATIC ? staticFetch(url) : getJson(url);
  if (useCache) p.catch(() => cache.delete(url));
  cache.set(url, p);
  return p;
}

export function useApi<T = Json>(url: string | null) {
  const [state, setState] = useState<{ data: T | null; error: string | null; loading: boolean }>({
    data: null, error: null, loading: !!url,
  });
  useEffect(() => {
    if (!url) return;
    let live = true;
    setState({ data: null, error: null, loading: true });
    fetchJson(url)
      .then((d) => live && setState({ data: d, error: null, loading: false }))
      .catch((e) => live && setState({ data: null, error: String(e.message ?? e), loading: false }));
    return () => { live = false; };
  }, [url]);
  return state;
}
