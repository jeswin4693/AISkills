"use client";

import { useEffect, useId, useState } from "react";
import { api } from "@/lib/api";
import { plural } from "@/lib/format";
import {
  LIMITS_SENTENCE, NONE, OUTCOME_LABEL, SCOPE_LABEL, allRanSentence, canCheck, canStart, checkLine, checkStatusLabel, checksLabel, copySentence, defaultChoice, installSentence, limitsSentence,
  notOfferedLine, STOPPED_SENTENCE, offerKey, offerOf, outcomeTone, outputCutNote, ranFilesLine, requestLine, selectionSentence, startBody, statusTone, suiteLine, testsLabel, workingSentence,
} from "@/lib/taskCheck";
import type { TaskCheckScope } from "@/lib/taskCheck";
import type { TaskCheck, TaskCheckOffer, TaskCheckPreview, TaskRun } from "@/lib/types";
import { useTaskCheck } from "@/lib/useTaskCheck";
import { Alert, Badge, Button, Spinner } from "../ui";

/** The sentence that says a tool's output was cut, by the sandbox (the server marks it) or for the page, or nothing at all (a project's own text is never taken for a cut: see `outputCutNote`). */
function CutNote({ output, limit, sandboxCut }: { output: string; limit: number | undefined; sandboxCut: boolean | undefined }) {
  const note = outputCutNote(output, limit, sandboxCut);
  return note ? <p className="mt-1 text-xs text-muted">{note}</p> : null;
}

const TONE = { ok: "ok", warn: "warn", bad: "bad", muted: "neutral" } as const;

/**
 * Check the change (slice AU, Task Conductor step C5, third part). A run only ever KEPT its edits as diffs; this puts them into a throwaway COPY of the project and runs four checks on the copy in the
 * sandbox (a locked Docker container with no network): the files are still as the run read them, the patch applies, the changed files compile, and, if chosen, the project's tests before and after.
 * Your folder is only read. No model is asked, so by default nothing leaves the computer. The headline is written by code from a code and never says the change works, is safe or is right.
 * Everything a tool or the project printed (a failing test's text, a compiler's complaint, a path) is shown as plain text and never as markup.
 *
 * Slice AV adds a fifth step, only if you ask for it: installing the project's packages first (so tests that import them can run). It is the one step that uses the network, so the box is cleared
 * by default and, unless a saved copy of the same packages exists, Start waits for a second tick that confirms their names and versions are sent to the public registry. Every rule of that (what
 * may be started, what is sent) is a function in `lib/taskCheck.ts`; this file only draws.
 */
export function PlanCheck({ run, onChanged }: { run: TaskRun; onChanged?: () => void }) {
  const reason = canCheck(run);
  const allowed = reason === null;
  const [preview, setPreview] = useState<TaskCheckPreview | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [picked, setPicked] = useState<string | null>(null); // an offer's key (folder and command), or NONE
  const [install, setInstall] = useState(false); // cleared by default: nothing is installed, and nothing is sent, until the person asks
  const [confirmed, setConfirmed] = useState(false); // the tick that package names and versions may be sent to the registry; cleared whenever what it was for changes
  const [scope, setScope] = useState<TaskCheckScope>("all"); // which tests: all of them, or only those named for the changed files (slice CB); belongs to the offer that was picked, so choosing another clears it
  const [earlier, setEarlier] = useState<TaskCheck[] | null>(null);
  const [checkId, setCheckId] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);
  const [removing, setRemoving] = useState(false);
  const [removeError, setRemoveError] = useState<string | null>(null);
  const [stopping, setStopping] = useState(false); // Stop was pressed and the server has been asked: the check ends by itself within a couple of seconds, and the polling shows it
  const [stopError, setStopError] = useState<string | null>(null);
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
    setInstall(false);
    setConfirmed(false);
    setScope("all");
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

  // What a start may send depends on what is saved on this computer: a saved copy of the packages needs no confirmation and sends nothing. A check that ends may have saved them, and a start the
  // server refused may mean they are gone, so the preview is read again. A confirmation belongs to what the page showed when it was given (which packages, and whether a copy was saved), and what
  // was just read may differ, so it is cleared: the next install that would send names asks again. If the preview cannot be read, what is shown stays: the server judges every start again.
  async function reloadPreview() {
    try {
      const next = await api.taskCheckPreview(run.id);
      setPreview(next);
      setConfirmed(false);
    } catch {
      /* keep the preview that is shown, and the tick with it */
    }
  }

  const status = check?.status;
  useEffect(() => {
    if (status) void refresh(); // a check that ended changes the list
    if (status) onChanged?.(); // and what section 10 shows: the last check of the change, and whether one is going (it refuses an apply meanwhile)
    if (status === "done" || status === "failed" || status === "stopped") void reloadPreview(); // and may have saved the project's packages (a check stopped after its install did)
    if (status !== "working") setStopping(false); // the press has had its effect (or the check ended on its own first)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [status]);

  useEffect(() => {
    setStopping(false); // another check is shown: the press belonged to the one before
    setStopError(null);
  }, [checkId]);

  const scopeSentenceId = useId(); // the sentence that says which test files "only the tests named for the changed files" means, so the group can be read with it
  const choice = picked ?? (preview ? defaultChoice(preview) : NONE);
  const offer: TaskCheckOffer | null = preview ? offerOf(preview, choice) : null;
  // A choice of "only the tests named for the changed files" counts only for an offer that can be given file names: what a refreshed preview no longer offers is not sent and does not block.
  const effectiveScope: TaskCheckScope = offer?.selection ? scope : "all";
  const gate = preview ? canStart(preview, choice, install, confirmed, effectiveScope) : null;
  const sending = Boolean(offer && install && offer.install.needs_network); // an install that would send package names and versions to the registry
  const going = check?.status === "working" || (earlier ?? []).some((c) => c.status === "working");
  const why = starting
    ? "Starting…"
    : going
      ? "A check of this run is already going."
      : !preview
        ? previewError
          ? "A check cannot be set up: see above."
          : "Reading what a check would do…"
        : gate && !gate.ok
          ? gate.why
          : null;

  function choose(key: string) {
    setPicked(key);
    setInstall(false); // what was ticked belonged to the offer before: another list of packages is another decision
    setConfirmed(false);
    setScope("all"); // and so is which of its tests: a choice made for one command is never sent for another
  }

  async function start() {
    if (!preview) return;
    setStarting(true);
    setStartError(null);
    try {
      const made = await api.startTaskCheck(run.id, startBody(preview, choice, install, confirmed, effectiveScope));
      setCheckId(made.id);
      adopt(made);
      void refresh();
    } catch (err) {
      setStartError(err instanceof Error ? err.message : String(err));
      void reloadPreview(); // the refusal may be about what the page believed (a saved copy that is gone): show what is true now
    } finally {
      setStarting(false);
    }
  }

  async function stop(c: TaskCheck) {
    setStopping(true);
    setStopError(null);
    try {
      adopt(await api.stopTaskCheck(run.id, c.id)); // the check as it is now (still working): polling goes on until the server says it was stopped
    } catch (err) {
      setStopping(false); // a refusal (it ended first, or it is not yours): say it, and let the person press again if it is still going
      setStopError(err instanceof Error ? err.message : String(err));
      recheck();
    }
  }

  async function remove(c: TaskCheck) {
    setRemoving(true);
    setRemoveError(null);
    try {
      await api.deleteTaskCheck(run.id, c.id);
      setCheckId(null);
      void refresh();
      onChanged?.(); // the newest check may be another one now
    } catch (err) {
      setRemoveError(err instanceof Error ? err.message : String(err));
    } finally {
      setRemoving(false);
    }
  }

  if (!allowed && (earlier ?? []).length === 0) return null; // nothing to check yet, and nothing earlier to show

  const result = check?.result ?? null;
  const ranFiles = result ? ranFilesLine(result.tests) : "";

  return (
    <section id="check" aria-label="Check the change" className="space-y-4 border-t border-border pt-5">
      <h3 className="text-base font-semibold">9. Check the change</h3>
      <p className="text-sm text-muted">
        Put the model&apos;s proposed edits into a <strong>throwaway copy</strong> of your project and check them there, in the sandbox (a locked Docker container with no network). Four checks: the files are
        still as the run read them; the patch applies; the changed files compile; and, if you choose, the project&apos;s tests run before and after, so only tests the change broke count against it. If
        the tests need the project&apos;s packages, you can ask for them to be installed first, which is a fifth step. <strong>Your folder is never changed</strong>, and no model is asked.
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
              <Alert tone={sending ? "warn" : "info"} title={sending ? "Package names and versions leave this computer" : "Nothing leaves this computer"}>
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
                {[
                  ...preview.tests.map((o) => ({ key: offerKey(o), text: `${o.folder === "" ? "" : `${o.folder}: `}${o.label}` })), // the project itself reads as it always did; a folder is named first
                  { key: NONE, text: testsLabel(NONE) },
                ].map((option) => (
                  <label key={option.key} className="flex items-start gap-2">
                    <input type="radio" name="check-tests" className="mt-1 size-4" checked={choice === option.key} onChange={() => choose(option.key)} />
                    <span className="break-all">{option.text}</span>
                  </label>
                ))}
                {preview.tests.length === 0 && <p className="text-xs text-muted">No tests the check knows how to run were found in this project.</p>}
                <p className="text-xs text-muted">
                  The project&apos;s own test code runs inside the container, which has no network. Without the packages installed it can run only if it needs nothing installed; a test run that needs one
                  says so and is shown as &ldquo;Could not run&rdquo;, never as a pass.
                </p>
                {preview.not_offered.length > 0 && (
                  <details>
                    <summary className="cursor-pointer text-muted">Tests the project has that are not offered ({preview.not_offered.length})</summary>
                    <ul aria-label="Not offered" className="mt-1 list-disc space-y-1 pl-5 text-muted">
                      {preview.not_offered.map((o) => (
                        <li key={offerKey(o)} className="break-words">
                          {notOfferedLine(o)}
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
              </fieldset>

              {offer?.selection && (
                <fieldset className="space-y-2 rounded-md border border-border p-3" aria-describedby={scope === "changed" ? scopeSentenceId : undefined}>
                  <legend className="px-1 font-medium">Which of these tests</legend>
                  <label className="flex items-start gap-2">
                    <input type="radio" name="check-scope" className="mt-1 size-4" checked={scope === "all"} onChange={() => setScope("all")} />
                    <span>{SCOPE_LABEL.all}</span>
                  </label>
                  <label className="flex items-start gap-2">
                    <input type="radio" name="check-scope" className="mt-1 size-4" checked={scope === "changed"} onChange={() => setScope("changed")} />
                    <span>
                      {SCOPE_LABEL.changed} ({offer.selection.ran} of {plural(offer.selection.of, "test file")})
                    </span>
                  </label>
                  {scope === "changed" && (
                    <p id={scopeSentenceId} className="text-xs text-muted break-words">
                      {selectionSentence(offer.selection)}
                    </p>
                  )}
                </fieldset>
              )}

              {offer && (
                <fieldset className="space-y-2 rounded-md border border-border p-3">
                  <legend className="px-1 font-medium">The project&apos;s packages</legend>
                  <p>{installSentence(offer.install)}</p>
                  {offer.install.refused.length > 0 && (
                    <ul aria-label="Why these packages cannot be installed" className="list-disc space-y-1 pl-5">
                      {offer.install.refused.map((line, i) => (
                        <li key={`${i}:${line}`} className="break-words">
                          {line}
                        </li>
                      ))}
                    </ul>
                  )}
                  {offer.install.needs_network && <p className="text-xs text-muted">{preview.sends_packages}</p>}
                  <label className="flex items-start gap-2">
                    <input
                      type="checkbox"
                      className="mt-1 size-4"
                      checked={install}
                      disabled={offer.install.refused.length > 0}
                      onChange={(e) => {
                        setInstall(e.target.checked);
                        setConfirmed(false); // asking again, or not at all, is a new decision about what is sent
                      }}
                    />
                    <span>Install the project&apos;s packages first</span>
                  </label>
                  {install && offer.install.needs_network && (
                    <label className="flex items-start gap-2">
                      <input type="checkbox" className="mt-1 size-4" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
                      <span>I confirm that the names and versions of these packages may be sent to the public package registry.</span>
                    </label>
                  )}
                </fieldset>
              )}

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
            {check.status === "stopped" && <Badge tone="warn">Stopped</Badge>}
            {check.status === "done" && check.outcome !== "" && <Badge tone={TONE[outcomeTone(check.outcome)]}>{OUTCOME_LABEL[check.outcome]}</Badge>}
            <span className="text-muted">{requestLine(check.tests_choice, check.request)}</span>
          </div>
          {check.status === "working" && (
            <div className="space-y-1.5">
              <p role="status" aria-live="polite" className="flex items-center gap-2">
                <Spinner /> {workingSentence(check)}
              </p>
              <Button variant="secondary" disabled={stopping} onClick={() => void stop(check)}>
                {stopping ? "Stopping…" : "Stop this check"}
              </Button>
              {stopError && (
                <Alert tone="bad" title="The check could not be stopped" onDismiss={() => setStopError(null)}>
                  {stopError}
                </Alert>
              )}
            </div>
          )}
          {check.status === "stopped" && (
            <div className="space-y-1">
              <p role="status" aria-live="polite">
                {check.error || STOPPED_SENTENCE}
              </p>
              <p className="text-muted">Press &ldquo;Check the change&rdquo; to run it again.</p>
            </div>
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
              <ol aria-label={checksLabel(result.checks.length)} className="space-y-3">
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
                        <CutNote output={item.output} limit={preview?.limits.output_chars} sandboxCut={item.output_cut} />
                        <pre className="mt-1 max-h-72 overflow-auto rounded-md bg-surface-2 p-2 text-xs break-words whitespace-pre-wrap">{item.output}</pre>
                      </details>
                    )}
                  </li>
                ))}
              </ol>

              {result.tests.command && (
                <div aria-label="The tests, before and after" className="space-y-1">
                  <p className="font-medium">
                    {result.tests.command}
                    {result.tests.folder ? ` (started in ${result.tests.folder})` : ""}
                  </p>
                  <ul className="list-disc space-y-1 pl-5">
                    <li>Before the change: {suiteLine(result.tests.before)}</li>
                    <li>After the change: {suiteLine(result.tests.after)}</li>
                  </ul>
                  {ranFiles && <p className="text-xs break-all text-muted">{ranFiles}</p>}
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
                  <p className="text-muted">{allRanSentence(result.checks.length)}</p>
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
