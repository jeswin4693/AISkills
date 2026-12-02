"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import {
  LIMITS_SENTENCE, OUTCOME_LABEL, canCheck, checkLine, checkStatusLabel, copySentence, defaultTests, limitsSentence, outcomeTone, startBody, statusTone, suiteLine, testsLabel,
} from "@/lib/taskCheck";
import type { TaskCheck, TaskCheckPreview, TaskCheckTests, TaskRun } from "@/lib/types";
import { useTaskCheck } from "@/lib/useTaskCheck";
import { Alert, Badge, Button, Spinner } from "../ui";

const TONE = { ok: "ok", warn: "warn", bad: "bad", muted: "neutral" } as const;

/**
 * Check the change (slice AU, Task Conductor step C5, third part). A run only ever KEPT its edits as diffs; this puts them into a throwaway COPY of the project and runs four checks on the copy in the
 * sandbox (a locked Docker container with no network): the files are still as the run read them, the patch applies, the changed files compile, and, if chosen, the project's tests before and after.
 * Your folder is only read. No model is asked, so nothing leaves the computer. The headline is written by code from a code and never says the change works, is safe or is right.
 * Everything a tool or the project printed (a failing test's text, a compiler's complaint, a path) is shown as plain text and never as markup.
 */
export function PlanCheck({ run }: { run: TaskRun }) {
  const reason = canCheck(run);
  const allowed = reason === null;
  const [preview, setPreview] = useState<TaskCheckPreview | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [picked, setPicked] = useState<TaskCheckTests | null>(null);
  const [earlier, setEarlier] = useState<TaskCheck[] | null>(null);
  const [checkId, setCheckId] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);
  const [removing, setRemoving] = useState(false);
  const [removeError, setRemoveError] = useState<string | null>(null);
  const { check, error, adopt, stalled, recheck } = useTaskCheck(run.id, checkId);

  async function refresh(select = false) {
    try {
      const list = await api.taskChecks(run.id);
      setEarlier(list);
      if (select) {
        const going = list.find((c) => c.status === "working") ?? list[0]; // a reload comes back to the check that is going, else the newest
        if (going) setCheckId((now) => now ?? going.id);
      }
    } catch {
      setEarlier((old) => old ?? []); // the list is a convenience: the page works without it
    }
  }

  useEffect(() => {
    setPreview(null);
    setPreviewError(null);
    setPicked(null);
    if (!allowed) return;
    let alive = true;
    api
      .taskCheckPreview(run.id)
      .then((p) => alive && setPreview(p))
      .catch((e) => alive && setPreviewError(e instanceof Error ? e.message : String(e)));
    return () => {
      alive = false;
    };
  }, [run.id, allowed]);

  useEffect(() => {
    void refresh(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once for each run: the page mounts this section again for another run
  }, [run.id]);

  const status = check?.status;
  useEffect(() => {
    if (status) void refresh(); // a check that ended changes the list
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [status]);

  const tests: TaskCheckTests = picked ?? (preview ? defaultTests(preview) : "none");
  const going = check?.status === "working" || (earlier ?? []).some((c) => c.status === "working");
  const why = starting
    ? "Starting…"
    : going
      ? "A check of this run is already going."
      : !preview
        ? previewError
          ? "A check cannot be set up: see above."
          : "Reading what a check would do…"
        : preview.copy.refused
          ? preview.copy.refused
          : null;

  async function start() {
    setStarting(true);
    setStartError(null);
    try {
      const made = await api.startTaskCheck(run.id, startBody(tests).tests);
      setCheckId(made.id);
      adopt(made);
      void refresh();
    } catch (err) {
      setStartError(err instanceof Error ? err.message : String(err));
    } finally {
      setStarting(false);
    }
  }

  async function remove(c: TaskCheck) {
    setRemoving(true);
    setRemoveError(null);
    try {
      await api.deleteTaskCheck(run.id, c.id);
      setCheckId(null);
      void refresh();
    } catch (err) {
      setRemoveError(err instanceof Error ? err.message : String(err));
    } finally {
      setRemoving(false);
    }
  }

  if (!allowed && (earlier ?? []).length === 0) return null; // nothing to check yet, and nothing earlier to show

  const result = check?.result ?? null;

  return (
    <section id="check" aria-label="Check the change" className="space-y-4 border-t border-border pt-5">
      <h3 className="text-base font-semibold">9. Check the change</h3>
      <p className="text-sm text-muted">
        Put the model&apos;s proposed edits into a <strong>throwaway copy</strong> of your project and check them there, in the sandbox (a locked Docker container with no network). Four checks: the files are
        still as the run read them; the patch applies; the changed files compile; and, if you choose, the project&apos;s tests run before and after, so only tests the change broke count against it.{" "}
        <strong>Your folder is never changed</strong>, and no model is asked.
      </p>

      {reason && <p className="text-sm text-muted">{reason}</p>}

      {allowed && (
        <div className="space-y-4 text-sm">
          {previewError && (
            <Alert tone="bad" title="A check cannot be set up">
              {previewError}
            </Alert>
          )}
          {!preview && !previewError && (
            <p role="status" className="flex items-center gap-2 text-muted">
              <Spinner /> Reading what a check would do…
            </p>
          )}
          {preview && (
            <div className="space-y-4">
              <ul aria-label="What a check would do" className="list-disc space-y-1 pl-5">
                <li>
                  The change touches {preview.files.length === 1 ? "1 file" : `${preview.files.length} files`}:{" "}
                  <span className="font-mono text-xs break-all">{preview.files.join(", ")}</span>
                </li>
                <li>{copySentence(preview.copy)}</li>
                <li>{limitsSentence(preview)}</li>
              </ul>
              {preview.copy.refused && (
                <Alert tone="bad" title="This project is too large to check">
                  {preview.copy.refused}
                </Alert>
              )}
              {!preview.sandbox.available && (
                <Alert tone="warn" title="The sandbox is not available">
                  {preview.sandbox.reason} A check can still say whether the patch applies, but nothing can be compiled or tested, and it will say so.
                </Alert>
              )}
              <Alert tone="info" title="Nothing leaves this computer">
                {preview.sends}
              </Alert>
              <details>
                <summary className="cursor-pointer">What a check does not do</summary>
                <ul aria-label="What a check does not do" className="mt-2 list-disc space-y-1 pl-5 text-muted">
                  {preview.not_run.map((line) => (
                    <li key={line}>{line}</li>
                  ))}
                </ul>
              </details>

              <fieldset className="space-y-2 rounded-md border border-border p-3">
                <legend className="px-1 font-medium">Tests to run before and after the change</legend>
                {[...preview.tests.map((t) => ({ id: t.id as TaskCheckTests, label: t.label })), { id: "none" as TaskCheckTests, label: testsLabel("none") }].map((option) => (
                  <label key={option.id} className="flex items-start gap-2">
                    <input type="radio" name="check-tests" className="mt-1 size-4" checked={tests === option.id} onChange={() => setPicked(option.id)} />
                    <span>{option.label}</span>
                  </label>
                ))}
                {preview.tests.length === 0 && <p className="text-xs text-muted">No tests the check knows how to run were found in this project.</p>}
                <p className="text-xs text-muted">
                  The project&apos;s own test code runs inside the container. It can run only if it needs nothing installed: the sandbox has no network and none of the project&apos;s packages. A test run that
                  needs one says so and is shown as &ldquo;Could not run&rdquo;, never as a pass.
                </p>
              </fieldset>

              <div className="space-y-1.5">
                <Button variant="primary" busy={starting} disabled={why !== null} onClick={() => void start()}>
                  Check the change
                </Button>
                {why && <p className="text-xs text-muted">{why}</p>}
              </div>
              {startError && (
                <Alert tone="bad" title="The check could not be started" onDismiss={() => setStartError(null)}>
                  {startError}
                </Alert>
              )}
            </div>
          )}
        </div>
      )}

      {checkId && !check && !error && (
        <p role="status" className="flex items-center gap-2 text-sm text-muted">
          <Spinner /> Opening the check…
        </p>
      )}
      {checkId && error && !check && (
        <Alert tone="bad" title="The check could not be opened">
          {error.message}
        </Alert>
      )}

      {check && (
        <div aria-label="The check" className="space-y-4 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            {check.status === "working" && <Badge tone="info">Checking</Badge>}
            {check.status === "failed" && <Badge tone="bad">Did not finish</Badge>}
            {check.status === "done" && check.outcome !== "" && <Badge tone={TONE[outcomeTone(check.outcome)]}>{OUTCOME_LABEL[check.outcome]}</Badge>}
            <span className="text-muted">{testsLabel(check.tests_choice)}</span>
          </div>
          {check.status === "working" && (
            <p role="status" aria-live="polite" className="flex items-center gap-2">
              <Spinner /> Checking: a copy is being made and the checks are running in the sandbox. This page updates by itself.
            </p>
          )}
          {check.status === "failed" && (
            <Alert tone="bad" title="The check did not finish">
              {check.error || "No reason was recorded."} Press &ldquo;Check the change&rdquo; to try again.
            </Alert>
          )}
          {check.status === "done" && (
            <p role="status" aria-live="polite" className="font-medium">
              {check.headline}
            </p>
          )}
          {stalled && (
            <Alert tone="warn" title="This page lost touch with the server">
              <span className="block">The check may well still be going.</span>
              <Button className="mt-2" onClick={recheck}>
                Check again
              </Button>
            </Alert>
          )}

          {result && (
            <>
              <ol aria-label="The four checks" className="space-y-3">
                {result.checks.map((item) => (
                  <li key={item.id} className="space-y-1 rounded-md border border-border p-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone={TONE[statusTone(item.status)]}>{checkStatusLabel(item.status)}</Badge>
                      <span className="font-medium">{item.title}</span>
                    </div>
                    {item.detail && <p className="break-words">{item.detail}</p>}
                    {item.output && (
                      <details>
                        <summary className="cursor-pointer text-muted">What the tool printed</summary>
                        <pre className="mt-1 max-h-72 overflow-auto rounded-md bg-surface-2 p-2 text-xs break-words whitespace-pre-wrap">{item.output}</pre>
                      </details>
                    )}
                  </li>
                ))}
              </ol>

              {result.tests.command && (
                <div aria-label="The tests, before and after" className="space-y-1">
                  <p className="font-medium">{result.tests.command}</p>
                  <ul className="list-disc space-y-1 pl-5">
                    <li>Before the change: {suiteLine(result.tests.before)}</li>
                    <li>After the change: {suiteLine(result.tests.after)}</li>
                  </ul>
                  {result.tests.newly_failing.length > 0 && (
                    <div>
                      <p className="font-medium">Failing after the change, not before it</p>
                      <ul aria-label="Newly failing tests" className="list-disc pl-5 font-mono text-xs">
                        {result.tests.newly_failing.map((name) => (
                          <li key={name} className="break-all">
                            {name}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {result.tests.compared_by === "exit_code" && <p className="text-xs text-muted">The failing tests could not be named reliably (or the end of the output was cut), so this was compared by exit code only.</p>}
                </div>
              )}

              <p className="text-muted">{copySentence(result.copy)}</p>

              <div aria-label="What did not run">
                <p className="font-medium">What did not run</p>
                {result.did_not_run.length > 0 ? (
                  <ul className="list-disc space-y-1 pl-5">
                    {result.did_not_run.map((line) => (
                      <li key={line} className="break-words">
                        {line}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-muted">Each of the four checks ran.</p>
                )}
              </div>
            </>
          )}

          <p className="text-xs text-muted">{LIMITS_SENTENCE}</p>

          {check.status !== "working" && (
            <div className="space-y-1.5">
              <Button variant="danger" busy={removing} disabled={removing} onClick={() => void remove(check)}>
                Delete this check
              </Button>
              {removeError && (
                <Alert tone="bad" title="The check could not be deleted" onDismiss={() => setRemoveError(null)}>
                  {removeError}
                </Alert>
              )}
            </div>
          )}
        </div>
      )}

      {earlier && earlier.length > 0 && (
        <div>
          <h4 className="text-sm font-medium">Checks of this run</h4>
          <ul aria-label="Checks of this run" className="mt-1 divide-y divide-border rounded-md border border-border text-sm">
            {earlier.map((c) => (
              <li key={c.id}>
                <button
                  type="button"
                  aria-current={c.id === checkId ? "true" : undefined}
                  onClick={() => setCheckId(c.id)}
                  className={`block w-full px-3 py-2 text-left hover:bg-surface-2 ${c.id === checkId ? "bg-surface-2 font-medium" : ""}`}
                >
                  {checkLine(c)}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
