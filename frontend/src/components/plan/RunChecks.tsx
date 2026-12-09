"use client";

import { CHECKS_CONFIRM_LABEL, checkPlanLine, checksCountLine, recordLine, testFilesLine } from "@/lib/runChecks";
import { NONE, installSentence, notOfferedLine, offerKey, offerOf, testsLabel } from "@/lib/taskCheck";
import type { RunChecksChoice } from "@/lib/useRunChecks";
import type { TaskRun } from "@/lib/types";
import { Alert, Button, Spinner } from "../ui";

/**
 * Before a run starts: let the model check its own change (slice AW, docs/check-loop.md). The box is CLEARED by default; nothing here is sent or run until the person ticks it, reads what the
 * project offers, and ticks the confirmation. The person chooses the test command, the folder and the install: the model chooses none of it, and can only ask "check what I proposed" up to a few
 * times. Every rule (what may be started, what is sent) is in `lib/runChecks.ts`; this only draws.
 */
export function RunChecksChoice({ checks, repoGiven }: { checks: RunChecksChoice; repoGiven: boolean }) {
  const { options } = checks;
  const offer = options ? offerOf(options, checks.choice) : null;
  const sending = Boolean(offer && checks.install && offer.install.needs_network); // an install that would send package names and versions to the registry

  return (
    <fieldset aria-label="Let the model check its own change" className="space-y-3 rounded-md border border-border p-3">
      <label className="flex items-start gap-2 font-medium">
        <input type="checkbox" className="mt-1 size-4" checked={checks.on} onChange={(e) => checks.setOn(e.target.checked)} />
        <span>Let the model check its own change</span>
      </label>
      <p className="text-xs text-muted">
        The model may ask for a check of the edits it proposed, a few times, and see what it found, so it can try again. A check runs on a throwaway copy of your project in the sandbox. You
        choose what it runs; the model chooses nothing about that.
      </p>

      {checks.on && (
        <div className="space-y-3">
          <div className="space-y-1.5">
            <Button busy={checks.asking} disabled={!repoGiven || checks.asking} onClick={() => void checks.read()}>
              Read what this project offers
            </Button>
            {!repoGiven && <p className="text-xs text-muted">Give the folder or link above first.</p>}
            <div role="status">{checks.stale && <p className="text-xs text-warn">The folder in the box has changed since this was read. Read it again before starting.</p>}</div>
          </div>
          {checks.asking && (
            <p role="status" className="flex items-center gap-2 text-muted">
              <Spinner /> Reading what the project offers…
            </p>
          )}
          {checks.error && (
            <Alert tone="bad" title="What this project offers could not be read" onDismiss={checks.dismissError}>
              {checks.error}
            </Alert>
          )}

          {options && (
            <div className="space-y-3">
              {!options.sandbox.available && (
                <Alert tone="warn" title="The sandbox is not available">
                  {options.sandbox.reason} Checks need it, so a run cannot be started with them until it is.
                </Alert>
              )}
              <Alert tone="warn" title="Test output leaves this computer, and the model's code runs unread">
                {options.sends_output}
              </Alert>

              <fieldset className="space-y-2 rounded-md border border-border p-3">
                <legend className="px-1 font-medium">Tests the model&apos;s checks run</legend>
                {[
                  ...options.tests.map((o) => ({ key: offerKey(o), text: `${o.folder === "" ? "" : `${o.folder}: `}${o.label}` })),
                  { key: NONE, text: testsLabel(NONE) },
                ].map((option) => (
                  <label key={option.key} className="flex items-start gap-2">
                    <input type="radio" name="run-check-tests" className="mt-1 size-4" checked={checks.choice === option.key} onChange={() => checks.setChoice(option.key)} />
                    <span className="break-all">{option.text}</span>
                  </label>
                ))}
                {options.tests.length === 0 && <p className="text-xs text-muted">No tests the check knows how to run were found in this project.</p>}
                {options.not_offered.length > 0 && (
                  <details>
                    <summary className="cursor-pointer text-muted">Tests the project has that are not offered ({options.not_offered.length})</summary>
                    <ul aria-label="Not offered for the model's checks" className="mt-1 list-disc space-y-1 pl-5 text-muted">
                      {options.not_offered.map((o) => (
                        <li key={offerKey(o)} className="break-words">
                          {notOfferedLine(o)}
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
              </fieldset>

              {offer && (
                <fieldset className="space-y-2 rounded-md border border-border p-3">
                  <legend className="px-1 font-medium">The project&apos;s packages</legend>
                  <p>{installSentence(offer.install)}</p>
                  {offer.install.refused.length > 0 && (
                    <ul aria-label="Why these packages cannot be installed for the model's checks" className="list-disc space-y-1 pl-5">
                      {offer.install.refused.map((line, i) => (
                        <li key={`${i}:${line}`} className="break-words">
                          {line}
                        </li>
                      ))}
                    </ul>
                  )}
                  {offer.install.needs_network && <p className="text-xs text-muted">{options.sends_packages}</p>}
                  <label className="flex items-start gap-2">
                    <input
                      type="checkbox"
                      className="mt-1 size-4"
                      checked={checks.install}
                      disabled={offer.install.refused.length > 0}
                      onChange={(e) => checks.setInstall(e.target.checked)}
                    />
                    <span>Install the project&apos;s packages first</span>
                  </label>
                  {sending && (
                    <label className="flex items-start gap-2">
                      <input type="checkbox" className="mt-1 size-4" checked={checks.confirmPackages} onChange={(e) => checks.setConfirmPackages(e.target.checked)} />
                      <span>I confirm that the names and versions of these packages may be sent to the public package registry.</span>
                    </label>
                  )}
                </fieldset>
              )}

              <label className="flex items-start gap-2 font-medium">
                <input type="checkbox" className="mt-1 size-4" checked={checks.confirmOutput} onChange={(e) => checks.setConfirmOutput(e.target.checked)} />
                <span>{CHECKS_CONFIRM_LABEL}</span>
              </label>
            </div>
          )}
        </div>
      )}
    </fieldset>
  );
}

/**
 * The checks a run's model asked for (slice AW): what they run, how many were made, and for each one the server's verdict sentence, the tests that newly failed by name (or that the names
 * could not be compared), the proposed files that look like tests, and exactly what the model was shown. All of it is project or model text or the server's words, so it is shown as plain
 * text in a `<pre>` and never as markup. Nothing here says the change works, is safe or was tested: a check finds the problems it can see.
 */
export function RunChecksList({ run }: { run: Pick<TaskRun, "check_plan" | "checks"> }) {
  const { check_plan: plan, checks } = run;
  if (!plan && checks.items.length === 0) return null; // a run started without checks has nothing to show here

  return (
    <div aria-label="Checks the model asked for">
      <h4 className="font-medium">
        Checks the model asked for ({checks.used} of {checks.max})
      </h4>
      <p className="mt-1 text-muted">{checksCountLine(checks.made, checks.max, checks.used)}</p>
      {plan && <p className="mt-1 break-words">The model&apos;s checks run: {checkPlanLine(plan)}.</p>}
      {checks.items.length === 0 ? (
        <p className="mt-1 text-muted">The model has not asked for a check yet.</p>
      ) : (
        <ol aria-label="Checks" className="mt-2 space-y-3">
          {checks.items.map((r) => {
            const tests = testFilesLine(r);
            return (
              <li key={r.n} className="space-y-1">
                <p className="break-words">
                  <span className="font-medium">Check {r.n}</span> (asked in step {r.step}): {recordLine(r)}
                </p>
                {tests && <p className="break-words text-warn">{tests}. A failing test can be made to pass by weakening it, so read those edits yourself.</p>}
                <details>
                  <summary className="cursor-pointer text-muted">What the model was shown of this check</summary>
                  <pre className="mt-1 max-h-60 overflow-auto rounded-md border border-border bg-surface-2 p-2 text-xs break-words whitespace-pre-wrap">{r.shown || "(nothing)"}</pre>
                </details>
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}
