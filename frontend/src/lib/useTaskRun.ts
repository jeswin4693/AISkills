"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import { pollAfterRun } from "./taskRun";
import { pollAfterMiss } from "./testing";
import type { TaskRun } from "./types";

/**
 * A run of an approved plan (slice AS), fetched now and again every 1.5 seconds while the model is being asked. A run that waits for a person, or has ended, is a place where the person acts,
 * so the polling stops; `adopt` shows the answer to an action (starting, answering, continuing, stopping, retrying) at once and starts polling again if the run is working. After five missed
 * answers in a row it stops and says `stalled`, so the page can tell the person it lost touch with the server (the run may well still be going) and `check` asks again.
 * The same shape as `useScanRun`.
 */
export function useTaskRun(id: string | null) {
  const [run, setRun] = useState<TaskRun | undefined>();
  const [error, setError] = useState<Error | undefined>();
  const [stalled, setStalled] = useState(false);
  const [tick, setTick] = useState(0);
  const opened = useRef<string | null>(null);

  useEffect(() => {
    if (opened.current !== id) {
      opened.current = id;
      setRun(undefined); // another run is being opened: never keep showing (or acting on) the previous one
      setError(undefined);
    }
    setStalled(false);
    if (!id) return;
    let alive = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let misses = 0;
    const load = async () => {
      try {
        const r = await api.taskRun(id);
        if (!alive) return;
        misses = 0;
        setRun(r);
        setError(undefined);
        const delay = pollAfterRun(r.status);
        if (delay !== null) timer = setTimeout(load, delay);
      } catch (e) {
        if (!alive) return;
        setError(e instanceof Error ? e : new Error(String(e)));
        const next = pollAfterMiss(++misses);
        setStalled(next.stalled);
        if (next.delay !== null) timer = setTimeout(load, next.delay); // a hiccup while the model is being asked must not freeze the page
      }
    };
    void load();
    return () => {
      alive = false;
      if (timer) clearTimeout(timer);
    };
  }, [id, tick]);

  const adopt = useCallback((r: TaskRun) => {
    setRun(r);
    setTick((t) => t + 1);
  }, []);
  const check = useCallback(() => setTick((t) => t + 1), []);
  return { run, error, adopt, stalled, check };
}
