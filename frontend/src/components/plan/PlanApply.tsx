"use client";

import { useEffect, useState } from "react";
import {
  ACK_LABEL, APPLY_WARNING, CONFIRM_LABEL, KEEP_CONFIRM, UNDO_CONFIRM, appliedLine, applyFormShown, canApplyNow, canKeepNow, canUndoNow, changedTestsSentence, checkTitle, keepNote, showApply, statusLabel,
  undoButton, verdictShown,
} from "@/lib/applyChange";
import { undoBranchNote } from "@/lib/commitBranch";
import { outcomeTone } from "@/lib/taskCheck";
import type { TaskApply, TaskCheckOutcome, TaskRun } from "@/lib/types";
import { useTaskApply } from "@/lib/useTaskApply";
import { Alert, Badge, Button, Spinner } from "../ui";

const TONE = { ok: "ok", warn: "warn", bad: "bad", muted: "neutral" } as const;
const OUTCOMES: readonly string[] = ["stale", "patch_fails", "syntax_errors", "tests_regressed", "nothing_found", "not_run"];

/** Apply's state as a badge. "Applied" is a fact about the folder, not a grade of the change, so it is never green. */
const STATUS_TONE: Record<string, "info" | "neutral" | "warn" | "bad"> = { applying: "info", applied: "info", interrupted: "warn", restore_failed: "bad", undone: "neutral", failed: "bad", kept: "neutral" };

/** What an apply that did not end well is called, above the server's own words. */
const PROBLEM_TITLE: Record<string, string> = { failed: "The change was not written", interrupted: "The write did not finish", restore_failed: "Some files could not be put back" };

/**
 * Apply the change to your folder (slice AX, Task Conductor step C5, sixth part): the ONLY step of a run that writes into the person's own folder. It writes exactly the files the run proposed (all of
 * them or none), keeps a copy of every original, and offers an exact Undo and "Keep this change". No git command is run, nothing is committed, no model is asked, nothing leaves the computer and
 * none of the project's code runs. Two ticks guard it: one for the write, and a second that names the problem when the last check of THIS change found one. Everything the server or the project
 * said is shown as plain text. Every rule (what may be pressed, what is sent, what is said) is a function in `lib/applyChange.ts`; this file only draws.
 */
export function PlanApply({ run, refresh = 0, onChanged }: { run: TaskRun; refresh?: number; onChanged?: () => void }) {
  const eligible = run.proposed > 0 && (run.status === "done" || run.status === "stopped");
  const { preview, error, actionError, busy, apply, undo, keep, reload } = useTaskApply(eligible ? run.id : null, refresh);
  const [confirm, setConfirm] = useState(false); // every tick starts cleared
  const [ack, setAck] = useState(false);
  const [confirmUndo, setConfirmUndo] = useState(false);
  const [confirmKeep, setConfirmKeep] = useState(false);
  // What section 11 shows depends on what this section did: an apply, an undo or a keep (a refusal changes nothing, so nothing is told).
  const told = async (action: Promise<boolean>) => {
    if (await action) onChanged?.();
  };

  // A tick belongs to what the person saw when they gave it. When the change itself moved, the last check changed, or the apply went somewhere (written, undone, kept, failed), the page was redrawn from a
  // new read, so every tick goes back to cleared. A refusal that leaves all of that as it was keeps what was ticked.
  const seen = preview ? `${preview.digest}|${preview.check?.outcome ?? ""}|${preview.check?.needs_acknowledge ?? ""}|${preview.apply?.id ?? ""}|${preview.apply?.status ?? ""}` : "";
  useEffect(() => {
    setConfirm(false);
    setAck(false);
    setConfirmUndo(false);
    setConfirmKeep(false);
  }, [seen]);

  if (!eligible) return null;
  if (!preview && !error) {
    return (
      <section id="apply" aria-label="Apply the change" className="space-y-4 border-t border-border pt-5">
        <h3 className="text-base font-semibold">10. Apply the change to your folder</h3>
        <p role="status" className="flex items-center gap-2 text-sm text-muted">
          <Spinner /> Reading what applying would do…
        </p>
      </section>
    );
  }
  if (!preview) {
    return (
      <section id="apply" aria-label="Apply the change" className="space-y-4 border-t border-border pt-5">
        <h3 className="text-base font-semibold">10. Apply the change to your folder</h3>
        <Alert tone="bad" title="Applying cannot be set up">
          {error}
        </Alert>
        <Button onClick={() => void reload()}>Try again</Button>
      </section>
    );
  }
  if (!preview.local) {
    // A copy of a public GitHub repository is kept by this server: there is no folder of yours to write to. Say why, in the server's words, and point at the patch in section 8.
    return (
      <section id="apply" aria-label="Apply the change" className="space-y-3 border-t border-border pt-5">
        <h3 className="text-base font-semibold">10. Apply the change to your folder</h3>
        <ul aria-label="Why this change cannot be applied" className="list-disc space-y-1 pl-5 text-sm text-muted">
          {preview.reasons.map((reason, i) => (
            <li key={`${i}:${reason}`} className="break-words">
              {reason}
            </li>
          ))}
        </ul>
      </section>
    );
  }
  if (!showApply(run, preview)) return null;

  const a: TaskApply | null = preview.apply;
  const holding = a !== null && a.live; // the folder holds a change that can still be taken back
  const kept = a !== null && a.status === "kept";
  const files = holding && a ? a.files : preview.files;
  const gate = canApplyNow(preview, confirm, ack);
  const idle = busy === "";

  return (
    <section id="apply" aria-label="Apply the change" className="space-y-4 border-t border-border pt-5">
      <h3 className="text-base font-semibold">10. Apply the change to your folder</h3>
      <p className="text-sm text-muted">
        When you have read the change, you can have it written into your folder. Only the files below are written, <strong>all of them or none</strong>, and a copy of every original is kept so the change
        can be undone exactly. No git command is run, nothing is committed, no model is asked, and nothing leaves this computer.
      </p>

      <div className="space-y-4 text-sm">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="font-medium">{files.length === 1 ? "1 file" : `${files.length} files`}</p>
            <Button onClick={() => void reload()} disabled={!idle}>
              Read the change again
            </Button>
          </div>
          <ul aria-label="Files this change writes" className="space-y-1">
            {files.map((f) => (
              <li key={f.path} className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-xs break-all">{f.path}</span>
                {f.new && <Badge tone="info">new file</Badge>}
                <span className="text-xs text-muted">
                  +{f.added} −{f.removed}
                </span>
              </li>
            ))}
          </ul>
        </div>

        {/* A read that fails AFTER the section already shows a change keeps what was shown (the server judges every action again), so the person is told it may be old. */}
        {error && (
          <Alert tone="bad" title="The change could not be read again">
            {error} What is shown here may be out of date. Use &ldquo;Read the change again&rdquo; to try once more.
          </Alert>
        )}

        {/* The run's own verdict is section 8's, directly above: it is not repeated here. It says "Nothing was applied" and was true when the run ended, so once an apply holds the folder this says so. */}
        {!verdictShown(preview) && <p className="text-xs text-muted">The sentence about the run above was written when the run ended. This section says what your folder holds now.</p>}

        <div aria-label="What the last check found" className="flex flex-wrap items-center gap-2">
          {preview.check ? (
            <>
              <Badge tone={OUTCOMES.includes(preview.check.outcome) ? TONE[outcomeTone(preview.check.outcome as TaskCheckOutcome)] : "neutral"}>{checkTitle(preview.check)}</Badge>
              <span>{preview.check.words}</span>
            </>
          ) : (
            <span className="text-muted">Not checked: no check of this exact change has been made. Section 9 can check it on a throwaway copy.</span>
          )}
        </div>

        <Alert tone="warn" title="This writes into your folder">
          {APPLY_WARNING}
        </Alert>

        {preview.changed_tests.length > 0 && (
          <Alert tone="warn" title="Test files are part of this change">
            {changedTestsSentence(preview.changed_tests)}
          </Alert>
        )}

        {a && (
          <div aria-label="What became of the last apply" className="space-y-2 rounded-md border border-border p-3">
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={STATUS_TONE[a.status] ?? "neutral"}>{statusLabel(a.status)}</Badge>
              <span>{appliedLine(a)}</span>
            </div>
            {a.error && (
              <Alert tone={a.status === "interrupted" ? "warn" : "bad"} title={PROBLEM_TITLE[a.status] ?? "Something went wrong"}>
                {a.error}
              </Alert>
            )}
            {a.status === "applying" && <p>Another request is writing this change right now. Read the change again in a moment.</p>}
            {kept && <p className="text-muted">This change was kept. The saved originals are gone, so there is no Undo.</p>}
          </div>
        )}

        {busy === "apply" && (
          <p role="status" aria-live="polite" className="flex items-center gap-2">
            <Spinner /> Writing the files…
          </p>
        )}
        {actionError && (
          <Alert tone="bad" title="That did not go through">
            {actionError}
          </Alert>
        )}

        {a !== null && a.can_undo && (
          <fieldset className="space-y-2 rounded-md border border-border p-3">
            <legend className="px-1 font-medium">{undoButton(a.status)}</legend>
            <label className="flex items-start gap-2">
              <input type="checkbox" className="mt-1 size-4" checked={confirmUndo} onChange={(e) => setConfirmUndo(e.target.checked)} />
              <span>{UNDO_CONFIRM}</span>
            </label>
            <p className="text-xs text-muted">It puts back exactly the files this apply wrote. If you edited one of them since, nothing is put back and it says so: your later edit is never overwritten.</p>
            {a.commit !== null && a.commit.state !== "" && <p className="text-xs text-muted">{undoBranchNote(a.commit)}</p>}
            <Button busy={busy === "undo"} disabled={!canUndoNow(a, confirmUndo).ok || !idle} onClick={() => void told(undo(confirmUndo))}>
              {undoButton(a.status)}
            </Button>
            {!canUndoNow(a, confirmUndo).ok && <p className="text-xs text-muted">{canUndoNow(a, confirmUndo).why}</p>}
          </fieldset>
        )}

        {a !== null && a.can_keep && (
          <fieldset className="space-y-2 rounded-md border border-border p-3">
            <legend className="px-1 font-medium">Keep this change</legend>
            <p>{keepNote(a.status)}</p>
            <label className="flex items-start gap-2">
              <input type="checkbox" className="mt-1 size-4" checked={confirmKeep} onChange={(e) => setConfirmKeep(e.target.checked)} />
              <span>{KEEP_CONFIRM}</span>
            </label>
            <Button busy={busy === "keep"} disabled={!canKeepNow(a, confirmKeep).ok || !idle} onClick={() => void told(keep(confirmKeep))}>
              Keep this change
            </Button>
            {!canKeepNow(a, confirmKeep).ok && <p className="text-xs text-muted">{canKeepNow(a, confirmKeep).why}</p>}
          </fieldset>
        )}

        {applyFormShown(preview) && (
          <div className="space-y-3">
            {preview.reasons.length > 0 && (
              <Alert tone="warn" title="This change cannot be applied now">
                <ul aria-label="Why this change cannot be applied" className="list-disc space-y-1 pl-5">
                  {preview.reasons.map((reason, i) => (
                    <li key={`${i}:${reason}`} className="break-words">
                      {reason}
                    </li>
                  ))}
                </ul>
              </Alert>
            )}
            <fieldset className="space-y-2 rounded-md border border-border p-3">
              <legend className="px-1 font-medium">Write this change</legend>
              <label className="flex items-start gap-2">
                <input type="checkbox" className="mt-1 size-4" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} />
                <span>{CONFIRM_LABEL}</span>
              </label>
              {preview.check?.needs_acknowledge && (
                <label className="flex items-start gap-2">
                  <input type="checkbox" className="mt-1 size-4" checked={ack} onChange={(e) => setAck(e.target.checked)} />
                  <span>{ACK_LABEL(preview.check.outcome)}</span>
                </label>
              )}
              <div className="space-y-1.5">
                <Button variant="primary" busy={busy === "apply"} disabled={!gate.ok || !idle} onClick={() => void told(apply(confirm, ack))}>
                  Apply the change
                </Button>
                {!gate.ok && preview.reasons.length === 0 && <p className="text-xs text-muted">{gate.why}</p>}
              </div>
            </fieldset>
          </div>
        )}
      </div>
    </section>
  );
}
