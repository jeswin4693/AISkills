"use client";

import { useState } from "react";
import { Field } from "@/components/SkillVersionPicker";
import { api } from "@/lib/api";
import { canRetry, downloadName, headline, meterLabel, meterTone, needsReload, pauseActions, proposalLine, statusLabel, stepLine, stopState, type MeterTone } from "@/lib/taskRun";
import type { TaskRun, TaskRunStatus } from "@/lib/types";
import { Alert, Badge, Button } from "../ui";
import { RunChecksList } from "./RunChecks";

const TEXTAREA = "block w-full rounded-md border border-border bg-bg px-3 py-2 text-sm";
const BAR: Record<MeterTone, string> = { ok: "bg-ok", warn: "bg-warn", over: "bg-bad" };
const BADGE: Record<TaskRunStatus, "info" | "warn" | "ok" | "neutral" | "bad"> = { working: "info", paused: "warn", done: "ok", stopped: "neutral", failed: "bad" };

/** One budget as a bar with a mark at 80% (where a run pauses and asks) and its numbers in words. */
function Meter({ label, percent, text }: { label: string; percent: number; text: string }) {
  const width = Math.max(0, Math.min(percent, 100));
  return (
    <div>
      <p className="flex flex-wrap justify-between gap-x-3">
        <span className="font-medium">{label}</span>
        <span className="text-muted break-words">{text}</span>
      </p>
      <div role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={width} aria-valuetext={text} className="relative mt-1 h-2 rounded bg-surface-2">
        <div className={`h-2 rounded ${BAR[meterTone(percent)]}`} style={{ width: `${width}%` }} />
        <div aria-hidden="true" title="80%: the run pauses and asks you" className="absolute inset-y-0 w-px bg-muted" style={{ left: "80%" }} />
      </div>
    </div>
  );
}

/**
 * A run of an approved plan as it stands (slice AS): what it says about itself in words made by code, the three budgets (reading, model tokens, the size of the change), what it waits for, every step, and every edit it proposed as a diff.
 * Everything the model or the project wrote (a step's result, a diff, a question, a summary, a path) is shown as plain text and never as markup. The page never says a run was right or safe:
 * nothing was applied, and the list at the end says what did not run (a check the model asked for, slice AW, is listed with its verdict, which never says the change is right).
 */
export function RunView({ run, stalled, onAdopt, onCheck, onDeleted }: { run: TaskRun; stalled: boolean; onAdopt: (r: TaskRun) => void; onCheck: () => void; onDeleted: () => void }) {
  const [answer, setAnswer] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [reload, setReload] = useState(false);
  const actions = pauseActions(run);
  const stopping = stopState(run);

  /** One action at a time. What the person typed stays in the box while the request goes, and is cleared only if it is still what was sent. */
  async function act(name: string, fn: () => Promise<TaskRun>) {
    const sent = answer;
    setBusy(name);
    setError(null);
    try {
      const next = await fn();
      setAnswer((current) => (current === sent ? "" : current));
      onAdopt(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setReload(needsReload(err));
    } finally {
      setBusy(null);
    }
  }

  async function download() {
    setBusy("patch");
    setSaveError(null);
    try {
      const url = URL.createObjectURL(await api.taskRunPatch(run.id));
      const link = document.createElement("a");
      link.href = url;
      link.download = downloadName(run);
      link.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  }

  async function remove() {
    setBusy("delete");
    setError(null);
    try {
      await api.deleteTaskRun(run.id);
      onDeleted();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setBusy(null);
    }
  }

  const working = run.status === "working";

  return (
    <div aria-label="The run" className="space-y-5 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={BADGE[run.status]}>{statusLabel(run.status)}</Badge>
        <span className="font-medium break-all">{run.repo}</span>
      </div>
      <p role="status" aria-live="polite">
        {headline(run)}
      </p>
      {stalled && (
        <Alert tone="warn" title="This page lost touch with the server">
          <span className="block">The run may well still be going.</span>
          <Button className="mt-2" onClick={onCheck}>
            Check again
          </Button>
        </Alert>
      )}

      <div className="grid gap-4 sm:grid-cols-3">
        <Meter label="Reading budget" percent={run.meters.reading.percent} text={meterLabel("reading", run.meters)} />
        <Meter label="Model tokens" percent={run.meters.model.percent} text={meterLabel("model", run.meters)} />
        <Meter label="Size of the change" percent={run.meters.change.percent} text={meterLabel("change", run.meters)} />
      </div>

      {stopping !== null && (
        <div className="space-y-1">
          <Button busy={busy === "stop"} disabled={stopping === "stopping" || busy !== null} onClick={() => void act("stop", () => api.stopTaskRun(run.id, run.rev))}>
            {stopping === "stopping" ? "Stopping after this step…" : "Stop after this step"}
          </Button>
          <p className="text-xs text-muted">The run ends at the next step. The model call that is going on cannot be taken back, and what it asks for is not carried out unless it had already begun. What was proposed so far is kept.</p>
        </div>
      )}

      {run.pause && actions.length > 0 && (
        <div aria-label="Waiting for you" className="space-y-3 rounded-md border border-warn p-3">
          {run.pause.kind === "question" ? (
            <>
              <p className="font-medium">The model asks:</p>
              <p className="break-words whitespace-pre-wrap">{run.pause.text}</p>
              <Field label="Your answer (kept in your own words)">
                {(id) => <textarea id={id} value={answer} onChange={(e) => setAnswer(e.target.value)} rows={3} className={TEXTAREA} maxLength={4000} />}
              </Field>
            </>
          ) : (
            <p className="break-words">{run.pause.text}</p>
          )}
          <div className="flex flex-wrap gap-2">
            {actions.includes("answer") && (
              <Button variant="primary" busy={busy === "answer"} disabled={busy !== null || !answer.trim()} onClick={() => void act("answer", () => api.answerTaskRun(run.id, run.rev, answer))}>
                Answer and go on
              </Button>
            )}
            {actions.includes("continue") && (
              <Button variant="primary" busy={busy === "continue"} disabled={busy !== null} onClick={() => void act("continue", () => api.continueTaskRun(run.id, run.rev))}>
                Continue up to the limit
              </Button>
            )}
            {actions.includes("stop") && (
              <Button busy={busy === "stop"} disabled={busy !== null} onClick={() => void act("stop", () => api.stopTaskRun(run.id, run.rev))}>
                Stop here
              </Button>
            )}
          </div>
        </div>
      )}

      {canRetry(run) && (
        <Button variant="primary" busy={busy === "retry"} disabled={busy !== null} onClick={() => void act("retry", () => api.retryTaskRun(run.id))}>
          Try again from the saved steps
        </Button>
      )}

      {error && (
        <Alert tone="bad" title="That could not be done" onDismiss={() => setError(null)}>
          <span className="block">{error}</span>
          {reload && (
            <Button
              className="mt-2"
              onClick={() => {
                setError(null);
                setReload(false);
                onCheck();
              }}
            >
              Reload this run
            </Button>
          )}
        </Alert>
      )}

      {run.summary && (
        <div>
          <h4 className="font-medium">What the model said when it finished</h4>
          <p className="mt-1 break-words whitespace-pre-wrap">{run.summary}</p>
          <p className="text-xs text-muted">These are the model&apos;s own words. Nothing checked them.</p>
        </div>
      )}

      <div>
        <h4 className="font-medium">Proposed edits ({run.proposals.length})</h4>
        {run.proposals.length === 0 ? (
          <p className="mt-1 text-muted">The model proposed no edit.</p>
        ) : (
          <div className="mt-1 space-y-3">
            {run.proposals.map((p) => (
              <div key={p.path} aria-label={`Proposed edit to ${p.path}`}>
                <p className="break-all">{proposalLine(p)}</p>
                <pre aria-label={`Diff of ${p.path}`} className="mt-1 max-h-96 overflow-auto rounded-md border border-border bg-surface-2 p-3 text-xs break-words whitespace-pre-wrap">
                  {p.diff}
                </pre>
              </div>
            ))}
            <div className="space-y-1.5">
              <Button busy={busy === "patch"} disabled={busy !== null} onClick={() => void download()}>
                Download .patch
              </Button>
              {saveError && (
                <Alert tone="bad" title="The patch could not be downloaded" onDismiss={() => setSaveError(null)}>
                  {saveError}
                </Alert>
              )}
              <p className="text-muted">
                Read each diff first. To use them, run <span className="font-mono">git apply {downloadName(run)}</span> in your project, or apply the changes by hand. Nothing was applied by this page.
              </p>
            </div>
          </div>
        )}
      </div>

      <RunChecksList run={run} />

      <div>
        <h4 className="font-medium">Steps ({run.steps.length})</h4>
        {run.steps.length === 0 ? (
          <p className="mt-1 text-muted">No step has been taken yet.</p>
        ) : (
          <ol aria-label="Steps" className="mt-1 space-y-1">
            {run.steps.map((s) => (
              <li key={s.n}>
                <details>
                  <summary className="cursor-pointer break-all">{stepLine(s)}</summary>
                  <pre className="mt-1 max-h-60 overflow-auto rounded-md border border-border bg-surface-2 p-2 text-xs break-words whitespace-pre-wrap">{s.result || "(nothing was returned)"}</pre>
                </details>
              </li>
            ))}
          </ol>
        )}
      </div>

      {run.answers.length > 0 && (
        <div>
          <h4 className="font-medium">What you answered</h4>
          <ul aria-label="Your answers" className="mt-1 space-y-2">
            {run.answers.map((a, i) => (
              <li key={`${a.at}-${i}`}>
                <p className="text-muted break-words">The model asked: {a.question}</p>
                <p className="break-words whitespace-pre-wrap">You said: {a.answer}</p>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div>
        <h4 className="font-medium">What did not run</h4>
        <ul aria-label="What did not run" className="mt-1 list-disc space-y-1 pl-5 text-muted">
          {run.not_run.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      </div>

      {!working && (
        <div>
          <Button busy={busy === "delete"} disabled={busy !== null} onClick={() => void remove()}>
            Delete this run
          </Button>
          <p className="mt-1 text-xs text-muted">This removes the record of the run, including its proposed edits. The plan is not touched.</p>
        </div>
      )}
    </div>
  );
}
