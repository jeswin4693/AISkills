"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import { pollAfterCheck } from "./taskCheck";
import { pollAfterMiss } from "./testing";
import type { TaskCheck } from "./types";

/**
 * One check of a run's change (slice AU), fetched now and again every 1.5 seconds while it works (a copy is being made and the checks are running in the sandbox). A finished or failed check
 * is final, so polling stops; `adopt` shows the answer to starting a check at once and starts polling if it works. After five missed answers in a row it stops and says `stalled`, so the page
 * can say it lost touch with the server (the check may well still be going), and `recheck` asks again. The same shape as `useTaskRun`.
 */
export function useTaskCheck(runId: string | null, id: string | null) {
  const [check, setCheck] = useState<TaskCheck | undefined>();
  const [error, setError] = useState<Error | undefined>();
  const [stalled, setStalled] = useState(false);
  const [tick, setTick] = useState(0);
  const opened = useRef<string | null>(null);

  useEffect(() => {
    if (opened.current !== id) {
      opened.current = id;
      setCheck(undefined); // another check is being opened: never keep showing the previous one
      setError(undefined);
    }
    setStalled(false);
    if (!runId || !id) return;
    let alive = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let misses = 0;
    const load = async () => {
      try {
        const c = await api.taskCheck(runId, id);
        if (!alive) return;
        misses = 0;
        setCheck(c);
        setError(undefined);
        const delay = pollAfterCheck(c.status);
        if (delay !== null) timer = setTimeout(load, delay);
      } catch (e) {
        if (!alive) return;
        setError(e instanceof Error ? e : new Error(String(e)));
        const next = pollAfterMiss(++misses);
        setStalled(next.stalled);
        if (next.delay !== null) timer = setTimeout(load, next.delay);
      }
    };
    void load();
    return () => {
      alive = false;
      if (timer) clearTimeout(timer);
    };
  }, [runId, id, tick]);

  const adopt = useCallback((c: TaskCheck) => {
    setCheck(c);
    setTick((t) => t + 1);
  }, []);
  const recheck = useCallback(() => setTick((t) => t + 1), []);
  return { check, error, adopt, stalled, recheck };
}
