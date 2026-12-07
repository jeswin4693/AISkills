"use client";

import { useEffect, useState } from "react";
import { checkTitle } from "@/lib/applyChange";
import {
  COMMIT_ACK_LABEL, COMMIT_CONFIRM, COMMIT_WILL_NOT, SUBJECT_MAX, byHandCommands, canCommitNow, commitLine, logCommand, showCommit, subjectProblem, switchHelp,
} from "@/lib/commitBranch";
import { outcomeTone } from "@/lib/taskCheck";
import type { TaskCheckOutcome, TaskRun } from "@/lib/types";
import { useTaskCommit } from "@/lib/useTaskCommit";
import { Alert, Badge, Button, Spinner } from "../ui";

const TONE = { ok: "ok", warn: "warn", bad: "bad", muted: "neutral" } as const;
const OUTCOMES: readonly string[] = ["stale", "patch_fails", "syntax_errors", "tests_regressed", "nothing_found", "not_run"];
const INPUT = "block w-full rounded-md border border-border bg-bg px-3 py-2 text-sm";

/** A commit's state as a badge. "Committed" is a fact about the repository, not a grade of the change, so it is never green. */
const STATE_TONE: Record<string, "info" | "neutral" | "warn"> = { committing: "info", committed: "info", interrupted: "warn" };

/** One command a person can copy. It is drawn as plain text and copied as plain text; the page offers it only when `lib/commitBranch.ts` found every part of it plain. */
function CopyCommand({ command }: { command: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  async function copy() {
    try {
      await navigator.clipboard.writeText(command);
      setState("copied");
    } catch {
      setState("failed"); // a browser that refuses the clipboard: the text above can still be selected
    }
  }
  return (
    <div className="flex flex-wrap items-center gap-2">
      <code className="rounded bg-surface px-2 py-1 font-mono text-xs break-all">{command}</code>
      <Button onClick={() => void copy()} aria-label={`Copy the command: ${command}`}>
        Copy
      </Button>
      <span role="status" className="text-xs text-muted">
        {state === "copied" ? "Copied." : state === "failed" ? "The browser did not allow copying: select the command and copy it yourself." : ""}
      </span>
    </div>
  );
}

/**
 * Put the applied change on a new branch (slice AZ, Task Conductor step C5, seventh part). After section 10 wrote the files, ONE commit with exactly those files can be made on a new branch named by
 * code. The only program started is git, to read the repository and to write the commit with git's low-level commands: nothing is pushed, your current branch, staging area and files are not changed,
 * your project's hooks are not run, nothing is signed, and no model is asked. Two ticks guard it: one for the commit, and a second that names the problem when the last check of THIS change found one.
 * Everything the server or the project said is shown as plain text. Every rule (what may be pressed, what is sent, what is said, which commands may be copied) is a function in
 * `lib/commitBranch.ts`; this file only draws.
 */
export function PlanCommit({ run, refresh = 0, onChanged }: { run: TaskRun; refresh?: number; onChanged?: () => void }) {
  const eligible = run.proposed > 0 && (run.status === "done" || run.status === "stopped");
  const { preview, error, actionError, busy, commit, reload } = useTaskCommit(eligible ? run.id : null, refresh);
  const [confirm, setConfirm] = useState(false); // every tick starts cleared
  const [ack, setAck] = useState(false);
  const [typed, setTyped] = useState<string | null>(null); // null: the subject the server proposed is used

  // A tick belongs to what the person saw when they gave it. When the change moved, the last check changed, or the apply or the commit went somewhere, the page was redrawn from a new read, so both
  // ticks go back to cleared. A refusal that leaves all of that as it was keeps what was ticked.
  const seen = preview
    ? `${preview.digest}|${preview.branch}|${preview.check?.outcome ?? ""}|${preview.check?.needs_acknowledge ?? ""}|${preview.apply_status}|${preview.commit?.state ?? ""}|${preview.commit?.branch ?? ""}`
    : "";
  useEffect(() => {
    setConfirm(false);
    setAck(false);
  }, [seen]);

  // The subject the person typed belongs to this change and this branch: another change or another branch starts again from what the server proposes.
  const subjectFor = preview ? `${preview.digest}|${preview.branch}` : "";
  useEffect(() => {
    setTyped(null);
  }, [subjectFor]);

  if (!eligible) return null;
  if (!preview && !error) return null; // nothing is drawn until the read arrived: a run that was never applied has no use for this section
  if (!preview) {
    return (
      <section id="commit" aria-label="Put it on a new branch" className="space-y-4 border-t border-border pt-5">
        <h3 className="text-base font-semibold">11. Put it on a new branch</h3>
        <Alert tone="bad" title="A branch cannot be set up">
          {error}
        </Alert>
        <Button onClick={() => void reload()}>Try again</Button>
      </section>
    );
  }
  if (!showCommit(run, preview)) return null;

  const c = preview.commit;
  const made = c !== null && c.state !== "";
  const committed = c !== null && c.state === "committed";
  const kept = preview.apply_status === "kept" && !made; // Keep removed the saved originals: a branch cannot be made from this change here, so the page says how to do it by hand
  const subject = typed ?? preview.subject;
  const problem = subjectProblem(subject);
  const gate = canCommitNow(preview, confirm, ack, subject);
  const idle = busy === "";
  const byHand = byHandCommands(preview);
  const log = logCommand(c?.branch || preview.branch);
  const switches = switchHelp({ files: preview.files, branch: c?.branch || preview.branch });

  async function make() {
    if (await commit(subject, confirm, ack)) onChanged?.();
  }

  return (
    <section id="commit" aria-label="Put it on a new branch" className="space-y-4 border-t border-border pt-5">
      <h3 className="text-base font-semibold">11. Put it on a new branch</h3>
      <p className="text-sm text-muted">
        Once your folder holds the change, one commit with exactly the files below can be made on a <strong>new branch</strong>. Reading what a commit would do starts git to look at your repository
        (read only: nothing is written until you press the button). Making it uses git too, and nothing else is run.
      </p>

      <div className="space-y-4 text-sm">
        <div className="space-y-1">
          <p>
            <span className="font-medium">Branch</span> <span className="text-muted">(named for you, it cannot be changed):</span> <span className="font-mono text-xs break-all">{c?.branch || preview.branch}</span>
          </p>
          <p>
            <span className="font-medium">Author</span>{" "}
            {preview.author ? (
              <span className="break-words">
                {preview.author.name} &lt;{preview.author.email}&gt; <span className="text-muted">(from your git settings)</span>
              </span>
            ) : (
              <span className="text-muted">is read from your git settings when the branch is made.</span>
            )}
          </p>
        </div>

        <div className="space-y-1">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="font-medium">{preview.files.length === 1 ? "1 file" : `${preview.files.length} files`}</p>
            <Button onClick={() => void reload()} disabled={!idle}>
              Read it again
            </Button>
          </div>
          <ul aria-label="Files this commit holds" className="space-y-1">
            {preview.files.map((f) => (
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

        <ul aria-label="What this step does not do" className="list-disc space-y-1 pl-5 text-muted">
          {COMMIT_WILL_NOT.map((sentence) => (
            <li key={sentence}>{sentence}</li>
          ))}
        </ul>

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

        {c !== null && made && (
          <div aria-label="What became of the commit" className="space-y-2 rounded-md border border-border p-3">
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={STATE_TONE[c.state] ?? "neutral"}>{c.state === "committed" ? "Committed" : c.state === "committing" ? "Committing" : c.state === "interrupted" ? "Interrupted" : c.state}</Badge>
              <span className="break-words">{commitLine(c)}</span>
            </div>
            {c.error && (
              <Alert tone="warn" title="The commit did not finish cleanly">
                {c.error}
              </Alert>
            )}
            {c.state === "committing" && <p>Another request is making this commit right now. Read it again in a moment.</p>}
          </div>
        )}

        {busy === "commit" && (
          <p role="status" aria-live="polite" className="flex items-center gap-2">
            <Spinner /> Making the commit…
          </p>
        )}
        {actionError && (
          <Alert tone="bad" title="That did not go through">
            {actionError}
          </Alert>
        )}

        {(committed || (c !== null && c.state === "interrupted")) && (
          <div aria-label="Look at the new branch" className="space-y-2 rounded-md border border-border p-3">
            <p className="font-medium">{committed ? "Look at it, and move onto it when you want to:" : "Look at what the branch holds, if it exists:"}</p>
            {log !== "" && <CopyCommand command={log} />}
            {committed &&
              switches.map((s) => (
                <div key={s.command} className="space-y-1">
                  <p className="text-muted">{s.label}</p>
                  <CopyCommand command={s.command} />
                </div>
              ))}
            {log === "" && <p className="text-muted">The branch name is not plain text, so no command is offered: use your own git tools.</p>}
          </div>
        )}

        {!made && (
          <div className="space-y-3">
            {preview.reasons.length > 0 && (
              <Alert tone="warn" title="A branch cannot be made now">
                <ul aria-label="Why a branch cannot be made" className="list-disc space-y-1 pl-5">
                  {preview.reasons.map((reason, i) => (
                    <li key={`${i}:${reason}`} className="break-words">
                      {reason}
                    </li>
                  ))}
                </ul>
              </Alert>
            )}
            {!kept && (
              <fieldset className="space-y-2 rounded-md border border-border p-3">
                <legend className="px-1 font-medium">Make the commit</legend>
                <label className="block space-y-1">
                  <span className="font-medium">Subject line</span>
                  <input
                    type="text"
                    className={INPUT}
                    value={subject}
                    maxLength={SUBJECT_MAX * 4}
                    aria-invalid={problem !== ""}
                    aria-describedby="commit-subject-help"
                    onChange={(e) => setTyped(e.target.value)}
                  />
                </label>
                <p id="commit-subject-help" className={`text-xs ${problem !== "" ? "text-bad" : "text-muted"}`}>
                  {problem !== "" ? problem : `The first line of the commit message, at most ${SUBJECT_MAX} characters. It is the only words you write here.`}
                </p>
                <label className="flex items-start gap-2">
                  <input type="checkbox" className="mt-1 size-4" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} />
                  <span>{COMMIT_CONFIRM}</span>
                </label>
                {preview.check?.needs_acknowledge && (
                  <label className="flex items-start gap-2">
                    <input type="checkbox" className="mt-1 size-4" checked={ack} onChange={(e) => setAck(e.target.checked)} />
                    <span>{COMMIT_ACK_LABEL(preview.check.outcome)}</span>
                  </label>
                )}
                <div className="space-y-1.5">
                  <Button variant="primary" busy={busy === "commit"} disabled={!gate.ok || !idle} onClick={() => void make()}>
                    Put it on a new branch
                  </Button>
                  {!gate.ok && preview.reasons.length === 0 && <p className="text-xs text-muted">{gate.why}</p>}
                </div>
              </fieldset>
            )}

            {(kept || preview.reasons.length > 0 || actionError) && (
              <div aria-label="Doing the same by hand" className="space-y-2 rounded-md border border-border p-3">
                <p className="font-medium">
                  {kept ? "This change was kept, so no branch can be made from it here. To put it on a branch yourself:" : "Or do the same by hand:"}
                </p>
                {byHand.length > 0 ? (
                  byHand.map((command) => <CopyCommand key={command} command={command} />)
                ) : (
                  <p className="text-muted">A file or branch name is not plain text, so no command is offered: use your own git tools.</p>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
