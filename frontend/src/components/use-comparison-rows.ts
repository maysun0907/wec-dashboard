"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { mapWithConcurrency } from "@/lib/concurrency";

type Row<T> = { data: T; failed: false } | { failed: true };

/** Reuse loaded selections for this visit; abort work for abandoned picks. */
export function useComparisonRows<T>(
  keys: readonly string[],
  load: (key: string, signal: AbortSignal) => Promise<T>,
) {
  const [entries, setEntries] = useState(() => new Map<string, Row<T>>());
  const loaded = useRef(entries);
  const [retryToken, setRetryToken] = useState(0);
  // Callers memoize keys; set state only for completed requests.
  useEffect(() => {
    const controller = new AbortController();
    const missing = keys.filter((key) => !loaded.current.has(key));
    void mapWithConcurrency(missing, 2, async (key) => {
      if (controller.signal.aborted) return;
      let row: Row<T>;
      try {
        const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(12_000)]);
        row = { data: await load(key, signal), failed: false };
      } catch {
        row = { failed: true };
      }
      if (!controller.signal.aborted) {
        loaded.current = new Map(loaded.current).set(key, row);
        setEntries(loaded.current);
      }
    });
    return () => controller.abort();
  }, [keys, load, retryToken]);

  return useMemo(() => ({
    rows: keys.flatMap((key) => {
      const row = entries.get(key);
      return row && !row.failed ? [row.data] : [];
    }),
    loading: keys.some((key) => !entries.has(key)),
    failed: keys.some((key) => entries.get(key)?.failed),
    retry: () => {
      loaded.current = new Map(loaded.current);
      for (const key of keys) if (loaded.current.get(key)?.failed) loaded.current.delete(key);
      setEntries(loaded.current);
      setRetryToken((token) => token + 1);
    },
  }), [entries, keys]);
}
