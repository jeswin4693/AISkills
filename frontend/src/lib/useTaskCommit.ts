"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import { commitBody } from "./commitBranch";
import type { TaskCommitPreview } from "./types";

export type CommitAction = "" | "commit";

const wordsOf = (e: unknown): string => (e instanceof Error ? e.message : String(e));

/**
 * What putting a run's applied change on a new branch would do, and how it ended (slice AZ, docs/branch-commit.md). It is read once when the section opens and again after EVERY action, whether
 * the action worked or was refused: a refusal is often about what the page believed (a change that moved, a file edited since), so the page then shows what is true now. Nothing is polled: a
 * commit is one request that ends before it answers. Reading starts git, read only: nothing is written to the repository until `commit` is called.
 *
 * `runId` is null until the run has ended with edits, so a run that is still going is not asked about. `refresh` is a counter the page raises when section 9 or 10 changed something (a check, an
 * apply, an undo, a keep). `commit` returns true when it was carried out and false when it was refused or failed (the server's own words are then in `actionError`). While one action is in flight no
 * second one starts: a double click makes one request, not two.
 */
export function useTaskCommit(runId: string | null, refresh = 0) {
  const [preview, setPreview] = useState<TaskCommitPreview | undefined>();
  const [error, setError] = useState<string | null>(null); // the preview could not be read
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState<CommitAction>("");
  const inFlight = useRef(false);
  const current = useRef<string | null>(null);

  const load = useCallback(async (): Promise<void> => {
    if (!runId) return;
    try {
      const p = await api.taskCommitPreview(runId);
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

  // An apply, an undo, a keep or a check changes what this section shows and what the server judges. When the page says so, `refresh` changes and the change is read again. (The first value is not a
  // change: opening the section already reads it.)
  const lastRefresh = useRef(refresh);
  useEffect(() => {
    if (lastRefresh.current === refresh) return;
    lastRefresh.current = refresh;
    void load();
  }, [refresh, load]);

  const commit = useCallback(
    async (subject: string, confirm: boolean, ack: boolean): Promise<boolean> => {
      if (!runId || !preview || inFlight.current) return false;
      inFlight.current = true;
      setBusy("commit");
      setActionError(null);
      let done = false;
      try {
        await api.commitTaskApply(runId, commitBody(preview, subject, confirm, ack));
        done = true;
      } catch (e) {
        setActionError(wordsOf(e));
      }
      await load(); // worked or refused, show what is true now
      inFlight.current = false;
      setBusy("");
      return done;
    },
    [runId, preview, load],
  );

  const reload = useCallback(() => {
    setActionError(null);
    return load();
  }, [load]);

  return { preview, error, actionError, busy, commit, reload };
}
