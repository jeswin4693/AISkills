"use client";

import { useId, useState } from "react";
import { api } from "@/lib/api";
import { CHANGE_HINT, CHANGE_MAX, canSaveChange, changeText, isChanged, slotsOf, specRows } from "@/lib/builder";
import type { BuildSession } from "@/lib/types";
import { useKinds } from "@/lib/useKinds";
import { Alert, Badge, Button, ButtonLink, Card } from "../ui";

/**
 * The requirement, each item next to the words of the person that back it. Approving it is the only thing that starts
 * a build: until then nothing has been written.
 *
 * A person can change the ONE item that was read wrongly (slice CM, docs/edit-requirement.md) instead of starting over. No model is asked: the server
 * reads the text into the item, the text is the person's own words and so its own evidence, and the checklist still judges. One box is open at a
 * time, and Approve and build waits while it is, so nothing typed is lost without the person seeing it.
 */
export function RequirementCard({ session, onSession }: { session: BuildSession; onSession: (s: BuildSession) => void }) {
  const base = useId();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<{ slot: string; text: string } | null>(null); // the one item that is open in a box, with what has been typed so far
  const [saving, setSaving] = useState(false);
  const [changeError, setChangeError] = useState<string | null>(null);
  const kinds = useKinds();
  const rows = session.spec ? specRows(session.spec, slotsOf(kinds.data, session.kind)) : [];

  async function approve() {
    setBusy(true);
    setError(null);
    try {
      onSession(await api.approve(session.id));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  }

  function openBox(slot: string, values: string[]) {
    setChangeError(null);
    setEditing({ slot, text: changeText(values) });
  }

  function cancel() {
    setChangeError(null);
    setEditing(null);
  }

  async function saveChange() {
    if (!editing) return;
    setSaving(true);
    setChangeError(null);
    try {
      const next = await api.changeRequirement(session.id, editing.slot, editing.text);
      setEditing(null);
      onSession(next);
    } catch (e) {
      setChangeError(e instanceof Error ? e.message : String(e)); // the box stays open with what was typed, so it can be fixed and sent again
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card className="p-5">
      <h2 className="font-semibold">Check the requirement</h2>
      <p className="mt-1 text-sm text-muted">
        This is how I read your words. Each line is backed by a quote that was <strong>checked against what you typed</strong>: a line without your words behind
        it would not be here. If one item is wrong, change it with its Change button: it is then backed by the words you type for it, and the same checks still
        apply. If most of it is wrong, start over with a clearer description. Nothing has been built yet.
      </p>
      <dl className="mt-4 space-y-4">
        {rows.map((r) => {
          const open = editing?.slot === r.slot;
          const id = `${base}-${r.slot}`;
          return (
            <div key={r.slot} className="grid gap-1 border-t border-border pt-3 md:grid-cols-[12rem_1fr]">
              <dt className="text-sm">
                <span className="block font-semibold">{r.label}</span>
                {isChanged(session, r.slot) && (
                  <span className="mt-1 inline-block">
                    <Badge tone="info" title="You changed this item yourself. No model was asked.">
                      Changed by you
                    </Badge>
                  </span>
                )}
                <span className="mt-1.5 block">
                  <Button className="px-2 py-0.5 text-xs" aria-label={`Change ${r.label}`} disabled={editing !== null || busy} onClick={() => openBox(r.slot, r.values)}>
                    Change
                  </Button>
                </span>
              </dt>
              <dd className="min-w-0 text-sm">
                {open && editing ? (
                  <div>
                    <label htmlFor={id} className="sr-only">
                      New text for {r.label}
                    </label>
                    <textarea
                      id={id}
                      aria-describedby={`${id}-hint`}
                      rows={Math.min(10, Math.max(2, editing.text.split("\n").length))}
                      maxLength={CHANGE_MAX}
                      value={editing.text}
                      onChange={(e) => setEditing({ slot: r.slot, text: e.target.value })}
                      autoFocus
                      className="block w-full rounded-md border border-border bg-bg px-3 py-2 text-sm"
                    />
                    <p id={`${id}-hint`} className="mt-1 text-xs text-muted">
                      {CHANGE_HINT[r.slot] ?? ""}
                    </p>
                    {changeError && (
                      <div className="mt-2">
                        <Alert tone="bad" title="This change was not saved">
                          {changeError}
                        </Alert>
                      </div>
                    )}
                    <div className="mt-2 flex flex-wrap gap-2">
                      <Button variant="primary" busy={saving} disabled={!canSaveChange(editing.text, r.values)} onClick={() => void saveChange()}>
                        Save change
                      </Button>
                      <Button disabled={saving} onClick={cancel}>
                        Cancel
                      </Button>
                    </div>
                  </div>
                ) : (
                  <>
                    {r.values.length === 0 ? (
                      <span className="text-muted">Nothing recorded</span>
                    ) : (
                      <ul className="list-disc space-y-0.5 pl-5">
                        {r.values.map((v, i) => (
                          <li key={i}>{v}</li>
                        ))}
                      </ul>
                    )}
                    {r.quote && (
                      <blockquote className="mt-1.5 border-l-2 border-accent pl-3 text-muted">
                        <span className="text-xs font-medium tracking-wide uppercase">Your words</span>
                        <br />
                        &ldquo;{r.quote}&rdquo;
                      </blockquote>
                    )}
                  </>
                )}
              </dd>
            </div>
          );
        })}
      </dl>
      {error && (
        <div className="mt-4">
          <Alert tone="bad" title="It could not be approved">
            {error}
          </Alert>
        </div>
      )}
      <div className="mt-5 flex flex-wrap items-center gap-2">
        <Button variant="primary" busy={busy} disabled={editing !== null} onClick={() => void approve()}>
          Approve and build
        </Button>
        <ButtonLink href="/builder">Start over</ButtonLink>
        <span className="text-sm text-muted">
          {editing !== null
            ? "Save or cancel your change before you approve."
            : session.with_scripts
              ? "Helper scripts will be written and tested in the sandbox."
              : "Instructions only: no scripts."}
        </span>
      </div>
    </Card>
  );
}
