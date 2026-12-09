"use client";

import { useState } from "react";
import { Field } from "@/components/SkillVersionPicker";
import { api } from "@/lib/api";
import {
  MAX_ATTENTION_SHOWN,
  NO_CHAIN,
  READS_ONLY,
  SCOPE,
  attentionLine,
  countsLine,
  folderIssue,
  headline,
  moreAttentionNote,
  moreRowsNote,
  moreTestsNote,
  notRunLines,
  outcomeLabel,
  outcomeTone,
  rowLine,
  shown,
  staleNote,
  testLine,
  whereItReads,
} from "@/lib/taskTrace";
import type { TaskTraceView } from "@/lib/types";
import { Alert, Badge, Button } from "../ui";

const INPUT = "block w-full rounded-md border border-border bg-bg px-3 py-2 text-sm";

/**
 * Do the task files an agent wrote line up (slice BF, Task Conductor step C4 on a page)? The suite of an approved plan tells an agent to write four files in `.skillforge/tasks/<task>/` of the
 * project: requirements, design, tasks and test results. This asks the SAME checker the command `skillforge trace` runs, for the folder the person gives, and shows what it says.
 * It reads files on this computer and nothing else: no model is asked, nothing is sent anywhere, nothing is written or run. What it says is that the references line up, never that the work is
 * right; every sentence above the details is chosen by code from the checker's outcome code, and what an agent wrote is drawn as plain text.
 */
export function PlanTrace({ planId, repoHint, chain = true }: { planId: string; repoHint: string; chain?: boolean }) {
  const [folder, setFolder] = useState(repoHint);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // The result is kept with the folder it was made for, so a box that holds another folder now is said to differ.
  const [result, setResult] = useState<{ for: string; view: TaskTraceView } | null>(null);

  // (No "already busy" check here: the button is disabled while a check is out, so a second click never gets as far as this function.)
  async function check() {
    const asked = folder.trim();
    setBusy(true);
    setError(null);
    try {
      setResult({ for: asked, view: await api.traceTask(planId, asked) });
    } catch (err) {
      setResult(null);
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  const issue = folderIssue(folder);
  const stale = staleNote(result?.for ?? null, folder);
  const view = result?.view ?? null;
  const rows = view ? shown(view.rows) : { rows: [], hidden: 0 };
  const attention = view ? view.attention.slice(0, MAX_ATTENTION_SHOWN) : [];
  const notRun = view ? notRunLines(view) : [];

  // A tier without a requirements phase makes a suite with no task files: say so, and offer nothing that could only be refused.
  if (!chain) {
    return (
      <section id="trace" aria-label="The task files" className="space-y-2 border-t border-border pt-5">
        <h3 className="text-base font-semibold">12. Do the task files line up?</h3>
        <p className="text-sm text-muted">{NO_CHAIN}</p>
      </section>
    );
  }

  return (
    <section id="trace" aria-label="The task files" className="space-y-4 border-t border-border pt-5">
      <h3 className="text-base font-semibold">12. Do the task files line up?</h3>
      <p className="text-sm text-muted">
        An agent that follows the suite writes four files in your project, in a folder named after this approved plan: the requirements, the design, the tasks and the test results. This looks at them and
        says whether each requirement points at a design, a task, a test and a result. It is the same check as the command <span className="font-mono">skillforge trace</span>.
      </p>
      <p className="text-sm text-muted">{READS_ONLY}</p>
      <p className="text-sm text-muted">{SCOPE}</p>

      <Field label="Project folder that holds the task files">
        {(id) => (
          <input
            id={id}
            value={folder}
            onChange={(e) => setFolder(e.target.value)}
            placeholder="C:\code\shop-api"
            autoComplete="off"
            spellCheck={false}
            aria-describedby="trace-why"
            className={INPUT}
          />
        )}
      </Field>
      <p className="-mt-1 text-xs text-muted">The folder is used for this check only: it is not kept, and only its name is shown back.</p>
      <p id="trace-why" role="status" aria-live="polite" className="text-sm text-warn">
        {issue ?? ""}
      </p>
      <Button variant="primary" onClick={() => void check()} busy={busy} disabled={issue !== null}>
        Check the task files
      </Button>
      <p role="status" aria-live="polite" className="text-sm text-warn">
        {stale ?? ""}
      </p>

      {error && (
        <Alert tone="bad" title="The task files could not be checked" onDismiss={() => setError(null)}>
          {error}
        </Alert>
      )}

      {/* The region stays on the page so a screen reader announces the headline when it appears. */}
      <div role="status" aria-live="polite">
        {view && (
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <Badge tone={outcomeTone(view.outcome, view.attention.length)}>{outcomeLabel(view.outcome)}</Badge>
            <span data-testid="trace-headline" className="font-medium break-words">
              {headline(view)}
            </span>
          </div>
        )}
      </div>

      {view && (
        <div className="space-y-4 text-sm">
          <p className="text-xs text-muted">
            Folder checked: <span className="font-medium">{view.project}</span>
          </p>
          <p className="text-xs text-muted">{whereItReads(view.suite)}</p>

          {rows.rows.length > 0 && (
            <div className="space-y-1.5">
              <h4 className="font-medium">The requirements, gaps first</h4>
              <ul aria-label="Requirements" className="divide-y divide-border rounded-md border border-border">
                {rows.rows.map((r) => (
                  <li key={r.id} className="space-y-1 px-3 py-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone={r.traced ? "ok" : "bad"}>{r.traced ? "Traced" : "Gap"}</Badge>
                      <span className="font-mono font-medium">{r.id}</span>
                      <span className="text-muted break-words">{rowLine(r)}</span>
                    </div>
                    {r.problems.length > 0 && (
                      <ul aria-label={`Gaps of ${r.id}`} className="list-disc space-y-0.5 pl-6">
                        {r.problems.map((p, i) => (
                          <li key={i} className="break-words">
                            {p}
                          </li>
                        ))}
                      </ul>
                    )}
                    {r.tests.length > 0 && (
                      <ul aria-label={`Tests of ${r.id}`} className="space-y-0.5 pl-6 font-mono text-xs text-muted">
                        {r.tests.map((t, i) => (
                          <li key={i} className="break-all">
                            {testLine(t)}
                          </li>
                        ))}
                      </ul>
                    )}
                    {moreTestsNote(r.tests_left_out) && <p className="pl-6 text-xs text-muted">{moreTestsNote(r.tests_left_out)}</p>}
                  </li>
                ))}
              </ul>
              {moreRowsNote(rows.hidden) && <p className="text-muted">{moreRowsNote(rows.hidden)}</p>}
            </div>
          )}

          {view.problems.length > 0 && (
            <div className="space-y-1.5">
              <h4 className="font-medium">Problems of the chain</h4>
              <ul aria-label="Problems of the chain" className="list-disc space-y-0.5 pl-6">
                {view.problems.map((p, i) => (
                  <li key={i} className="break-words">
                    {p}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {attention.length > 0 && (
            <div className="space-y-1.5">
              <h4 className="font-medium">Tests a result line reported failed or not run</h4>
              <ul aria-label="Reported failed or not run" className="list-disc space-y-0.5 pl-6 font-mono text-xs">
                {attention.map((a, i) => (
                  <li key={i} className="break-all">
                    {attentionLine(a)}
                  </li>
                ))}
              </ul>
              {moreAttentionNote(view.attention.length - attention.length) && <p className="text-muted">{moreAttentionNote(view.attention.length - attention.length)}</p>}
            </div>
          )}

          {notRun.length > 0 && (
            <div className="space-y-1.5">
              <h4 className="font-medium">What did not run</h4>
              <ul aria-label="What did not run" className="list-disc space-y-0.5 pl-6">
                {notRun.map((n, i) => (
                  <li key={i} className="break-words">
                    {n}
                  </li>
                ))}
              </ul>
            </div>
          )}

          <p>{countsLine(view.counts)}</p>
          <p className="text-muted break-words">{view.not_checked}</p>
        </div>
      )}
    </section>
  );
}
