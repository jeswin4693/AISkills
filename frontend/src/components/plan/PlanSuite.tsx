"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import { api } from "@/lib/api";
import { withKindParam } from "@/lib/kind";
import {
  GUARD_READ_FIRST, HOOK_CHOICE_LABEL, HOOK_CHOICE_TEXT, RECORDER_NOTE, SAVE_BUTTON, SAVE_TEXT, approvalWords, checksHeadline, downloadBlocked, groupFiles, hasApprovalWords, hookState, leftOutText, saveBlocked, savedMessage, statusLabel, suiteHeadline,
  tokensText,
} from "@/lib/suite";
import type { SuiteSaveResult, SuiteView } from "@/lib/types";
import { CheckList } from "../CheckList";
import { Alert, Badge, Button } from "../ui";
import { PlanPermissions } from "./PlanPermissions";

const TONE = { passed: "ok", warning: "warn", failed: "bad" } as const;

/**
 * The suite of an approved plan (slice AP, Task Conductor step C2): one skill for each phase, as a plugin Claude Code can load. It is made by CODE from the approved plan each time you
 * ask: no model is asked, nothing is installed or changed, nothing is stored. Every check that ran is shown beside what did NOT run. A skill is guidance: nothing in the suite enforces a rule,
 * unless the person asks for the hook (slice AQ, step C3): a guard of the file tools that runs on the computer where the suite is loaded. The person is asked first, and the box starts CLEARED.
 * The zip repeats the choice the suite on screen was BUILT with, never the box's current state, so what is downloaded is what was looked at.
 * The same goes for "Save to the plugin library" (slice BH): the server makes the suite again from the approved plan with that choice and keeps it through the library's checked import, so
 * what is kept is what the zip holds. What a save says belongs to the suite on screen, so building it again clears the sentence.
 */
export function PlanSuite({ planId }: { planId: string }) {
  const [withHook, setWithHook] = useState(false);
  const [suite, setSuite] = useState<SuiteView | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [shown, setShown] = useState<string | null>(null); // the path of the file being read
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [keeping, setKeeping] = useState(false);
  const [kept, setKept] = useState<SuiteSaveResult | null>(null);
  const [keepError, setKeepError] = useState<string | null>(null);
  const keepLock = useRef(false); // a second click in the same moment must not make a second request

  async function build() {
    setBusy(true);
    setError(null);
    setKept(null); // what a save said was about the suite that was on screen then
    setKeepError(null);
    try {
      setSuite(await api.planSuite(planId, withHook));
      setShown(null);
    } catch (err) {
      setSuite(null);
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  /** The zip is fetched in the page and saved from there: if the server refuses, the page says why and stays where it is. */
  async function download() {
    if (!suite) return;
    setSaving(true);
    setSaveError(null);
    try {
      const url = URL.createObjectURL(await api.planSuiteZip(planId, suite.hooks)); // the choice the suite on screen was built with, not the box's state now
      const link = document.createElement("a");
      link.href = url;
      link.download = `${suite.name}.zip`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  }

  /** Keep it in the plugin library. The choice sent is the one the suite on screen was built with, as for the zip. A refusal in words is shown and the button can be pressed again. */
  async function keep() {
    if (!suite || keepLock.current) return;
    keepLock.current = true;
    setKeeping(true);
    setKeepError(null);
    setKept(null);
    try {
      setKept(await api.saveSuite(planId, suite.hooks));
    } catch (err) {
      setKeepError(err instanceof Error ? err.message : String(err));
    } finally {
      keepLock.current = false;
      setKeeping(false);
    }
  }

  const blocked = suite ? downloadBlocked(suite) : null;
  const saveWhyNot = suite ? saveBlocked(suite) : null;
  const message = kept ? savedMessage(kept) : null;
  const open = suite?.files.find((f) => f.path === shown) ?? null;

  return (
    <section id="suite" aria-label="The suite" className="space-y-4 border-t border-border pt-5">
      <h3 className="text-base font-semibold">7. The suite</h3>
      <p className="text-sm text-muted">
        Turns this approved plan into skills an agent can follow: one for each phase, each starting from the file the previous phase wrote and not from the whole conversation. It is made on this
        computer by code from the plan you approved: <strong>no model is asked, nothing is installed or changed, and nothing is stored</strong>. It is guidance for an agent: nothing in it enforces a rule,
        unless you ask for the hook below.
      </p>
      <div className="rounded-md border border-border p-3">
        <label className="flex items-start gap-2 font-medium">
          <input type="checkbox" className="mt-1 size-4" checked={withHook} onChange={(e) => setWithHook(e.target.checked)} aria-describedby="hook-choice-text" />
          <span>{HOOK_CHOICE_LABEL}</span>
        </label>
        <p id="hook-choice-text" className="mt-1 pl-6 text-sm text-muted">
          {HOOK_CHOICE_TEXT}
        </p>
      </div>
      <Button variant="primary" onClick={() => void build()} busy={busy} disabled={busy}>
        {suite ? "Build it again" : "Build the suite"}
      </Button>

      {error && (
        <Alert tone="bad" title="The suite could not be made">
          {error}
        </Alert>
      )}

      {suite && (
        <div className="space-y-5 text-sm">
          <p>
            <span className="font-medium">{suite.name}.</span> {suiteHeadline(suite)}
          </p>
          <p role="status" aria-live="polite" className={suite.hooks === withHook ? "text-muted" : "text-warn"}>
            {hookState(suite, withHook)}
          </p>
          {suite.guard && (
            <div role="group" aria-label="The hook" className="rounded-md border border-border p-3">
              <h4 className="font-medium">{suite.guard.title}</h4>
              <p className="mt-1 text-muted break-words">{suite.guard.summary}</p>
              <p className="mt-1 text-muted">It runs on the computer where you load the suite, with your permissions. Read its files below before you do.</p>
              <p className="mt-1 text-muted">{GUARD_READ_FIRST}</p>
            </div>
          )}
          {suite.recorder && (
            <div role="group" aria-label="The approval recorder" className="rounded-md border border-border p-3">
              <h4 className="font-medium">{suite.recorder.title}</h4>
              <p className="mt-1 text-muted break-words">{suite.recorder.summary}</p>
              <p className="mt-1 text-muted">{RECORDER_NOTE}</p>
            </div>
          )}

          <div>
            <h4 className="font-medium">The phases, in order</h4>
            <div className="overflow-x-auto">
              <table aria-label="The phases of the suite" className="mt-1 w-full min-w-[30rem] border-collapse">
                <thead>
                  <tr>
                    {["#", "Skill", "Reads", "Writes", "Person approves", ...(hasApprovalWords(suite) ? ["Words to type"] : [])].map((h) => (
                      <th key={h} scope="col" className="border-b border-border px-2 py-1.5 text-left font-medium">
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {suite.phases.map((p, i) => (
                    <tr key={p.id}>
                      <td className="border-b border-border px-2 py-1.5 align-top">{i + 1}</td>
                      <td className="border-b border-border px-2 py-1.5 align-top font-mono break-all">{p.skill}</td>
                      <td className="border-b border-border px-2 py-1.5 align-top break-words">{p.reads}</td>
                      <td className="border-b border-border px-2 py-1.5 align-top break-words">{p.writes}</td>
                      <td className="border-b border-border px-2 py-1.5 align-top">{p.approval ? "yes" : "no"}</td>
                      {hasApprovalWords(suite) && (
                        <td aria-label={approvalWords(suite, p.id) === null ? "no words to type" : undefined} className="border-b border-border px-2 py-1.5 align-top font-mono break-all">
                          {approvalWords(suite, p.id) ?? "—"}
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="space-y-3">
            <h4 className="font-medium">The files</h4>
            {groupFiles(suite.files).map((group) => (
              <div key={group.label}>
                <p className="text-muted">{group.label}</p>
                <ul aria-label={group.label} className="mt-1 divide-y divide-border rounded-md border border-border">
                  {group.files.map((f) => (
                    <li key={f.path}>
                      <button
                        type="button"
                        aria-expanded={shown === f.path}
                        onClick={() => setShown(shown === f.path ? null : f.path)}
                        className="flex w-full flex-wrap items-baseline justify-between gap-2 px-3 py-2 text-left hover:bg-surface-2"
                      >
                        <span className="font-mono break-all">{f.path}</span>
                        <span className="text-xs text-muted">{tokensText(f.tokens)}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
            {leftOutText(suite.left_out) && <p className="text-muted">{leftOutText(suite.left_out)}</p>}
            {open && (
              <div>
                <p className="font-medium break-all">{open.path}</p>
                <pre aria-label={`Text of ${open.path}`} className="mt-1 max-h-96 overflow-auto rounded-md border border-border bg-surface-2 p-3 text-xs break-words whitespace-pre-wrap">
                  {open.text}
                </pre>
              </div>
            )}
          </div>

          {suite.permissions && <PlanPermissions key={suite.permissions.text} permissions={suite.permissions} />}

          <div className="space-y-2">
            <h4 className="font-medium">What was checked</h4>
            <p role="status" aria-live="polite">
              {checksHeadline(suite.checks)}. A check is passed only if it ran, and what did not run is listed.
            </p>
            <ul aria-label="Checks" className="space-y-1.5">
              {suite.checks.map((c) => (
                <li key={`${c.name}|${c.status}`}>
                  <Badge tone={TONE[c.status as keyof typeof TONE] ?? "neutral"}>{statusLabel(c.status)}</Badge> {c.name}
                  {c.detail && <span className="block text-xs text-muted break-words">{c.detail}</span>}
                </li>
              ))}
            </ul>
          </div>

          <div className="space-y-1.5">
            {blocked ? (
              <>
                <Button disabled>Download zip</Button>
                <p className="text-warn">{blocked}</p>
              </>
            ) : (
              <Button onClick={() => void download()} busy={saving} disabled={saving}>
                Download zip
              </Button>
            )}
            {saveError && (
              <Alert tone="bad" title="The zip could not be downloaded" onDismiss={() => setSaveError(null)}>
                {saveError}
              </Alert>
            )}
            <p className="text-muted">
              Unzip it, then load it with <span className="font-mono">claude --plugin-dir ./{suite.name}</span>, or copy its <span className="font-mono">skills</span> folders into your project&apos;s{" "}
              <span className="font-mono">.claude/skills</span>
              {suite.hooks ? " (do not copy only the skills: they speak of a hook that would not be there)" : ""}. Nothing was installed by this page.
            </p>
          </div>

          <div className="space-y-1.5">
            {saveWhyNot ? (
              <>
                <Button disabled>{SAVE_BUTTON}</Button>
                <p className="text-warn">{saveWhyNot}</p>
              </>
            ) : (
              <Button onClick={() => void keep()} busy={keeping} disabled={keeping}>
                {SAVE_BUTTON}
              </Button>
            )}
            <p className="text-muted">{SAVE_TEXT}</p>
            {keepError && (
              <Alert tone="bad" title="The suite could not be saved" onDismiss={() => setKeepError(null)}>
                {keepError}
              </Alert>
            )}
            {kept && message && (
              <Alert tone={message.tone} title={message.title}>
                {message.notes.map((note) => (
                  <p key={note}>{note}</p>
                ))}
                {kept.refused ? (
                  <CheckList checks={kept.checks} />
                ) : (
                  <p>
                    <Link href={withKindParam(`/library/${kept.name ?? kept.suite}`, "plugin")} className="font-medium text-accent underline">
                      Open it in the library
                    </Link>{" "}
                    to export it or install it from a folder.
                  </p>
                )}
              </Alert>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
