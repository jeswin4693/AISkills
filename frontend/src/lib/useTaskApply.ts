"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import { applyBody } from "./applyChange";
import type { TaskApplyPreview } from "./types";

export type ApplyAction = "" | "apply" | "undo" | "keep";

const wordsOf = (e: unknown): string => (e instanceof Error ? e.message : String(e));

/**
 * What applying a run's change would do, and what became of it (slice AX, docs/apply-change.md). It is read once when the section opens and again after EVERY action, whether the action worked or
 * was refused: a refusal is often about what the page believed (a change that moved, a check that has since been made), so the page then shows what is true now. Nothing is polled: an apply, an
 * undo and a keep are each one request that ends before it answers.
 *
 * `runId` is null until the run has ended with edits, so a run that is still going is not asked about. `refresh` is a counter the page raises when the run's checks change (section 9 owns them). An action returns true when it was carried out, and false when it was refused or failed
 * (the server's own words are then in `actionError`, and the page keeps what the person ticked unless the read-again shows the change itself moved). While one action is in flight no second one starts: a
 * double click makes one request, not two.
 */
export function useTaskApply(runId: string | null, refresh = 0) {
  const [preview, setPreview] = useState<TaskApplyPreview | undefined>();
  const [error, setError] = useState<string | null>(null); // the preview could not be read
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState<ApplyAction>("");
  const inFlight = useRef(false);
  const current = useRef<string | null>(null);

  const load = useCallback(async (): Promise<void> => {
    if (!runId) return;
    try {
      const p = await api.taskApplyPreview(runId);
      if (current.current !== runId) return; // another run was opened while this was being read
      setPreview(p);
      setError(null);
    } catch (e) {
      if (current.current !== runId) return;
      setError(wordsOf(e)); // what was shown before stays: the server judges every action again
    }
  }, [runId]);

  useEffect(() => {
    current.current = runId;
    setPreview(undefined); // never keep showing another run's change
    setError(null);
    setActionError(null);
    void load();
    return () => {
      current.current = null;
    };
  }, [runId, load]);

  // What the last check found, and whether one is going, are part of what this section shows and what the server judges. When section 9 says its checks changed, `refresh` changes and the change is read
  // again, so the section never keeps saying "not checked" beside a check that exists. (The first value is not a change: opening the section already reads it.)
  const lastRefresh = useRef(refresh);
  useEffect(() => {
    if (lastRefresh.current === refresh) return;
    lastRefresh.current = refresh;
    void load();
  }, [refresh, load]);

  const act = useCallback(
    async (kind: Exclude<ApplyAction, "">, send: () => Promise<unknown>): Promise<boolean> => {
      if (inFlight.current) return false;
      inFlight.current = true;
      setBusy(kind);
      setActionError(null);
      let done = false;
      try {
        await send();
        done = true;
      } catch (e) {
        setActionError(wordsOf(e));
      }
      await load(); // worked or refused, show what is true now
      inFlight.current = false;
      setBusy("");
      return done;
    },
    [load],
  );

  const apply = useCallback(
    (confirm: boolean, ack: boolean) => (runId && preview ? act("apply", () => api.applyTaskRun(runId, applyBody(preview, confirm, ack))) : Promise.resolve(false)),
    [act, runId, preview],
  );
  const undo = useCallback((confirm: boolean) => (runId ? act("undo", () => api.undoTaskApply(runId, confirm)) : Promise.resolve(false)), [act, runId]);
  const keep = useCallback((confirm: boolean) => (runId ? act("keep", () => api.keepTaskApply(runId, confirm)) : Promise.resolve(false)), [act, runId]);
  const reload = useCallback(() => {
    setActionError(null);
    return load();
  }, [load]);

  return { preview, error, actionError, busy, apply, undo, keep, reload };
}
