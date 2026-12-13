"use client";

import { useCallback, useEffect, useState } from "react";

export type Loadable<T> =
  { status: "loading" } | { status: "ready"; data: T } | { status: "failed"; retry: () => void };

/** Runs `load` in the browser, again whenever `load` itself changes or is retried. */
export function useLoad<T>(load: () => Promise<T>): Loadable<T> {
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<{ load: unknown; attempt: number; data?: T }>();

  useEffect(() => {
    let current = true;
    const finish = (outcome: { data?: T }) => {
      if (current) setResult({ load, attempt, ...outcome });
    };
    load().then(
      (data) => finish({ data }),
      () => finish({}),
    );
    return () => {
      current = false;
    };
  }, [load, attempt]);

  const retry = useCallback(() => setAttempt((count) => count + 1), []);
  // A result for an earlier search must never be shown for the new one.
  if (!result || result.load !== load || result.attempt !== attempt) return { status: "loading" };
  return result.data === undefined
    ? { status: "failed", retry }
    : { status: "ready", data: result.data };
}
