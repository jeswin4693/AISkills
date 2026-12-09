"use client";

import { useEffect, useState } from "react";
import { Field } from "@/components/SkillVersionPicker";
import { api } from "@/lib/api";
import { runIntroSentence } from "@/lib/runChecks";
import { CONSENT_LABEL, canStart, capProblem, runLine, startBody } from "@/lib/taskRun";
import type { TaskRunPreview, TaskRunSummary } from "@/lib/types";
import { useRunChecks } from "@/lib/useRunChecks";
import { useTaskRun } from "@/lib/useTaskRun";
import { Alert, Button, Spinner } from "../ui";
import { PlanApply } from "./PlanApply";
import { PlanCheck } from "./PlanCheck";
import { PlanCommit } from "./PlanCommit";
import { RunChecksChoice } from "./RunChecks";
import { RunView } from "./RunView";

const INPUT = "block w-full rounded-md border border-border bg-bg px-3 py-2 text-sm";
const n = (value: number): string => value.toLocaleString("en-US");

/**
 * Run an approved plan, read-only (slice AS, Task Conductor step C5, first part). A model works through the plan on the folder, one action at a time (read a file, list a folder, propose an
 * edit, ask you, finish); CODE judges every action first, and every edit is kept as a diff and never applied. This is the first thing on the page that sends file CONTENTS to a model, so it says
 * what leaves the computer before anything is sent and starts only after the box is ticked. The folder is given again (a plan never keeps one), and it is never shown back.
 *
 * Slice AW adds one more choice, cleared by default: let the model check its own change (docs/check-loop.md). It adds a second thing that leaves the computer (the end of the project's test output)
 * and a second thing that runs unseen (the model's own code, in the sandbox), so it has its own confirmation, and the sentence below that says whether a test or command is run follows the box.
 */
export function PlanRun({ planId, repoHint }: { planId: string; repoHint: string }) {
  const [preview, setPreview] = useState<TaskRunPreview | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [repo, setRepo] = useState(repoHint);
  const [capText, setCapText] = useState("");
  const [consent, setConsent] = useState(false);
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);
  const [runId, setRunId] = useState<string | null>(null);
  const [checksChanged, setChecksChanged] = useState(0); // raised by section 9 when the run's checks change, so section 10 reads the change again
  const [applyChanged, setApplyChanged] = useState(0); // raised by section 10 after an apply, an undo or a keep, so section 11 reads the change again
  const [commitChanged, setCommitChanged] = useState(0); // raised by section 11 after a commit, so section 10 shows the branch it made
  const [earlier, setEarlier] = useState<TaskRunSummary[] | null>(null);
  const { run, error, adopt, stalled, check } = useTaskRun(runId);
  const checks = useRunChecks(planId, repo);

  async function refresh(adoptGoing = false) {
    try {
      const list = await api.taskRuns(planId);
      setEarlier(list);
      if (adoptGoing) {
        const going = list.find((r) => r.status === "working" || r.status === "paused");
        if (going) setRunId(going.id); // a reload comes back to the run that is going or waiting
      }
    } catch {
      setEarlier((old) => old ?? []); // the list is a convenience: the page works without it
    }
  }

  useEffect(() => {
    let alive = true;
    api
      .taskRunPreview(planId)
      .then((p) => alive && setPreview(p))
      .catch((e) => alive && setPreviewError(e instanceof Error ? e.message : String(e)));
    void refresh(true);
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once for each plan: the page remounts this section when the plan or its approval changes
  }, [planId]);

  const status = run?.status;
  useEffect(() => {
    if (status) void refresh(); // a run that paused, ended or failed changes the list
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [status]);

  const going = (run ? run.status === "working" || run.status === "paused" : false) || (earlier ?? []).some((r) => r.status === "working" || r.status === "paused");
  const capIssue = preview ? capProblem(capText, preview.limits.min_model_tokens, preview.limits.max_model_tokens) : null;
  const why = canStart({ approved: true, repo, consent, going, busy: starting }) ?? capIssue ?? checks.why;

  async function start() {
    setStarting(true);
    setStartError(null);
    try {
      const made = await api.startTaskRun(startBody(planId, repo, capText, consent, checks.body));
      setRunId(made.id);
      adopt(made);
      setConsent(false); // a consent is for one run
      checks.reset(); // and so is the one for checks
      void refresh();
    } catch (err) {
      setStartError(err instanceof Error ? err.message : String(err));
    } finally {
      setStarting(false);
    }
  }

  return (
    <section id="run" aria-label="Run the plan" className="space-y-4 border-t border-border pt-5">
      <h3 className="text-base font-semibold">8. Run it (reads only)</h3>
      <p className="text-sm text-muted">
        A model works through this approved plan on your folder, one action at a time: read a file, list a folder, propose an edit, ask you a question, or finish. Code judges every action before it
        happens. {runIntroSentence(checks.on && checks.options !== null, checks.options?.limits.max_checks ?? 0)} It pauses and asks you when a budget is 80% used. A
        read that would pass the reading budget is refused, and the run stops when a budget is used up.
      </p>

      {previewError && (
        <Alert tone="bad" title="A run cannot be set up">
          {previewError}
        </Alert>
      )}
      {!preview && !previewError && (
        <p role="status" className="flex items-center gap-2 text-sm text-muted">
          <Spinner /> Reading what a run would use…
        </p>
      )}

      {preview && (
        <div className="space-y-4 text-sm">
          <ul aria-label="What a run would use" className="list-disc space-y-1 pl-5">
            <li>
              Repository: <span className="font-medium break-all">{preview.repo}</span>
            </li>
            <li>Reading budget: {n(preview.reading_budget)} estimated tokens of project text, files and folder listings (the plan&apos;s own budget).</li>
            <li>
              Model tokens: up to {n(preview.max_model_tokens)} by default (you can set it between {n(preview.limits.min_model_tokens)} and {n(preview.limits.max_model_tokens)}). The model meter
              counts what the provider reports, or an estimate when it reports none, and says which.
            </li>
            <li>
              Size of the change: at most {n(preview.max_changed_lines)} lines changed (added plus removed, all files together), by the plan&apos;s tier. The run pauses at 80%, and a change that would pass it
              is refused in words.
            </li>
            <li>
              At most {preview.limits.max_steps} steps. Edits may touch only the {n(preview.allowed_count)} files the plan allows
              {preview.left_out > 0 ? ` (${n(preview.left_out)} more are left out because their names are not plain text)` : ""}.
            </li>
          </ul>
          <details>
            <summary className="cursor-pointer">The files an edit may touch, and what a run refuses</summary>
            <div className="mt-2 space-y-2">
              {preview.allowed.length > 0 ? (
                <ul aria-label="Allowed files" className="max-h-48 overflow-auto rounded-md border border-border p-2 font-mono text-xs">
                  {preview.allowed.map((p) => (
                    <li key={p} className="break-all">
                      {p}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-muted">The plan names no file, so no edit is allowed: the model can only read.</p>
              )}
              <ul aria-label="What a run refuses" className="list-disc space-y-1 pl-5 text-muted">
                {preview.refuses.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            </div>
          </details>
          <Alert tone="warn" title="File text leaves this computer">
            {preview.sends}
          </Alert>

          <div className="space-y-3 rounded-md border border-border p-3">
            <Field label="Folder or GitHub link the plan was made for">
              {(id) => (
                <input
                  id={id}
                  value={repo}
                  onChange={(e) => setRepo(e.target.value)}
                  placeholder="C:\code\shop-api   or   https://github.com/owner/repo"
                  autoComplete="off"
                  spellCheck={false}
                  className={`${INPUT} font-mono`}
                />
              )}
            </Field>
            <p className="-mt-1 text-xs text-muted">The plan does not keep it. It must be the repository the plan was made for, and it is never shown back.</p>
            <Field label={`Most model tokens (empty: ${n(preview.max_model_tokens)})`}>
              {(id) => <input id={id} value={capText} onChange={(e) => setCapText(e.target.value)} inputMode="numeric" autoComplete="off" className={INPUT} aria-invalid={capIssue ? true : undefined} />}
            </Field>
            {capIssue && <p className="-mt-1 text-xs text-bad">{capIssue}</p>}
            <RunChecksChoice checks={checks} repoGiven={repo.trim() !== ""} />
            <label className="flex items-start gap-2 font-medium">
              <input type="checkbox" className="mt-1 size-4" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
              <span>{CONSENT_LABEL}</span>
            </label>
            <div className="space-y-1.5">
              <Button variant="primary" busy={starting} disabled={why !== null} onClick={() => void start()}>
                Start the run
              </Button>
              {/* A live region that is always on the page: the reason changes as boxes are ticked, and a screen reader says what changes inside a region that was already there. */}
              <div role="status">{why && <p className="text-xs text-muted">{why}</p>}</div>
            </div>
            {startError && (
              <Alert tone="bad" title="The run could not be started" onDismiss={() => setStartError(null)}>
                {startError}
              </Alert>
            )}
          </div>
        </div>
      )}

      {runId && !run && !error && (
        <p role="status" className="flex items-center gap-2 text-sm text-muted">
          <Spinner /> Opening the run…
        </p>
      )}
      {runId && error && !run && (
        <Alert tone="bad" title="The run could not be opened">
          {error.message}
        </Alert>
      )}
      {run && (
        <RunView
          key={run.id}
          run={run}
          stalled={stalled}
          onAdopt={adopt}
          onCheck={check}
          onDeleted={() => {
            setRunId(null);
            void refresh();
          }}
        />
      )}
      {run && <PlanCheck key={`check:${run.id}`} run={run} onChanged={() => setChecksChanged((n) => n + 1)} />}
      {run && <PlanApply key={`apply:${run.id}`} run={run} refresh={checksChanged + commitChanged} onChanged={() => setApplyChanged((n) => n + 1)} />}
      {run && <PlanCommit key={`commit:${run.id}`} run={run} refresh={checksChanged + applyChanged} onChanged={() => setCommitChanged((n) => n + 1)} />}

      {earlier && earlier.length > 0 && (
        <div>
          <h4 className="text-sm font-medium">Runs of this plan</h4>
          <ul aria-label="Runs of this plan" className="mt-1 divide-y divide-border rounded-md border border-border text-sm">
            {earlier.map((r) => (
              <li key={r.id}>
                <button
                  type="button"
                  aria-current={r.id === runId ? "true" : undefined}
                  onClick={() => setRunId(r.id)}
                  className={`block w-full px-3 py-2 text-left hover:bg-surface-2 ${r.id === runId ? "bg-surface-2 font-medium" : ""}`}
                >
                  {runLine(r)}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
