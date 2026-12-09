"use client";

import { useEffect, useId, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { PlanForm } from "@/lib/plan";
import { answerProblem, answersRequest, draftProblem, draftsOf, eventLine, isDirty, carriedMark, movedOn, replanBlocked, replanSent, statusSentence, stopsOf, type Drafts } from "@/lib/planSession";
import type { PlanDecision, PlanSessionView } from "@/lib/types";
import { Alert, Badge, Button } from "../ui";

const INPUT = "block w-full rounded-md border border-border bg-bg px-3 py-2 text-sm disabled:opacity-70";

type Busy = "save" | "approve" | "reopen" | "reload" | "replan" | null;

/**
 * The person's side of a kept plan: an answer to each question in their own words, a decision on each assumption, and the approval. The SERVER decides whether
 * the plan can be approved (every blocking question answered, every assumption decided); this shows what is missing as the person types, and every request names
 * the state of the plan the person was looking at, so an approval is always of what was on the screen.
 *
 * While anything is being sent (here, or `frozen` by the page: a new plan is being made, another opened or deleted) the boxes cannot be typed in: the answer to a save
 * starts the boxes again from the server's state, so typing done meanwhile would be wiped without a word.
 *
 * **Plan again with my answers** (slice AO) makes a NEW plan from the request and the saved answers, measured again; this plan stays as it is. It uses the folder, model
 * setting and options of the page's form (`form`), because none of them is kept; the page does the request (`onReplan`) and shows the new plan.
 */
export function PlanAnswers({
  view, onView, onDirty, frozen = false, form, onReplan, modelMissing = false,
}: {
  view: PlanSessionView;
  onView: (v: PlanSessionView) => void;
  onDirty: (dirty: boolean) => void;
  frozen?: boolean;
  form: PlanForm;
  onReplan: (id: string) => Promise<void>;
  /** True only when the page read the model's status and no model is set up: planning again would ask one. */
  modelMissing?: boolean;
}) {
  const base = useId();
  const [drafts, setDrafts] = useState<Drafts>(() => draftsOf(view));
  const [busy, setBusy] = useState<Busy>(null);
  const [error, setError] = useState<string | null>(null);
  const [missing, setMissing] = useState<string[]>([]);
  const [stale, setStale] = useState(false); // the plan moved on in another window: only a reload gets this window back in step
  const locked = view.status === "approved";

  // The boxes start again from the server's state whenever it moves: after a save, an approval or a reopen, or when another plan is opened.
  useEffect(() => {
    setDrafts(draftsOf(view));
    setError(null);
    setMissing([]);
    setStale(false);
  }, [view.id, view.rev, view.status]); // eslint-disable-line react-hooks/exhaustive-deps -- `view` as a whole changes on every poll; these three are what mark a new state

  const dirty = isDirty(view, drafts);
  useEffect(() => onDirty(dirty), [dirty, onDirty]);
  useEffect(() => () => onDirty(false), [onDirty]);

  const problem = draftProblem(view, drafts);
  const stops = stopsOf(view, drafts);
  const working = busy !== null;
  const readOnly = locked || working || frozen; // nothing can be typed or decided while a request is in flight

  const setAnswer = (index: number, text: string) => setDrafts((d) => ({ ...d, questions: { ...d.questions, [index]: text } }));
  const setDecision = (index: number, decision: PlanDecision) => setDrafts((d) => ({ ...d, assumptions: { ...d.assumptions, [index]: decision } }));

  async function run(kind: Exclude<Busy, null>, work: () => Promise<void>) {
    setBusy(kind);
    setError(null);
    setMissing([]);
    setStale(false);
    try {
      await work();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setStale(err instanceof ApiError && movedOn(err.status, []));
    } finally {
      setBusy(null);
    }
  }

  const save = () => run("save", async () => onView(await api.savePlanAnswers(view.id, answersRequest(view, drafts))));

  const approve = () =>
    run("approve", async () => {
      let current = view;
      if (dirty) {
        current = await api.savePlanAnswers(view.id, answersRequest(view, drafts)); // what is approved is what is saved, never what is only on the screen
        onView(current);
      }
      const result = await api.approvePlan(current.id, current.rev);
      if (result.ok) onView(result.view);
      else {
        setError(result.detail);
        setMissing(result.missing);
        setStale(movedOn(409, result.missing));
      }
    });

  const reopen = () => run("reopen", async () => onView(await api.reopenPlan(view.id)));

  const replanBlock = replanBlocked(view, drafts, form, modelMissing); // why the button is off, in words, or null
  const replan = () =>
    run("replan", async () => {
      let current = view;
      if (dirty) {
        current = await api.savePlanAnswers(view.id, answersRequest(view, drafts)); // what the new plan is made from is what is saved, never what is only on the screen
        onView(current);
      }
      await onReplan(current.id);
    });

  // The plan as the server holds it now. What was typed since the last save is given up, and the button says so.
  const reload = () =>
    run("reload", async () => {
      const fresh = await api.keptPlan(view.id);
      onView(fresh);
      setDrafts(draftsOf(fresh)); // even when the state number is the same, the boxes start again from the server
    });

  const nothingToAnswer = view.questions.length === 0 && view.assumptions.length === 0;

  return (
    <section id="answers" aria-label="Your answers and approval" className="space-y-4 border-t border-border pt-5">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-base font-semibold">6. Your answers and approval</h3>
        <Badge tone={locked ? "ok" : "warn"}>{locked ? "Approved" : "Not approved yet"}</Badge>
      </div>
      <p className="text-sm" role="status" aria-live="polite">
        {statusSentence(view, drafts)}
      </p>
      <p className="text-sm text-muted">
        Answer in your own words. The code checks that an answer exists, not that it is right. Assumptions are not facts: none is used until you approve it. The size of the
        change, the tier and the token plan above were measured before the answers on this page and are not measured again here: <strong>Plan again with my answers</strong>{" "}
        below makes a new plan from them.
      </p>

      {(view.questions.some((q) => carriedMark(q.carried, drafts.questions[q.index] ?? "", q.answer)) || view.assumptions.some((a) => carriedMark(a.carried, drafts.assumptions[a.index] ?? "", a.decision))) && (
        <p className="text-sm">
          Items marked <strong>Carried over from the earlier plan</strong> were not typed or decided on this plan: this plan asked or assumed the same thing word for word, so the earlier answer or decision
          came with it. Read them before you approve. Change one and it becomes yours.
        </p>
      )}

      {nothingToAnswer && <p className="text-sm text-muted">This plan has no questions and no assumptions, so there is nothing to answer. You can approve it as it is.</p>}

      {view.questions.length > 0 && (
        <div className="space-y-4">
          <h4 className="text-sm font-medium">Questions</h4>
          <ol className="space-y-4">
            {view.questions.map((q) => {
              const id = `${base}-q${q.index}`;
              const text = drafts.questions[q.index] ?? "";
              const bad = answerProblem(text);
              return (
                <li key={q.index} className="space-y-1.5 text-sm">
                  <label htmlFor={id} className="block">
                    {q.blocking && <Badge tone="bad">Blocking</Badge>} {carriedMark(q.carried, text, q.answer) && <Badge tone="info">Carried over from the earlier plan</Badge>}{" "}
                    <span className="font-medium">{q.question}</span>
                  </label>
                  <p className="text-muted">{q.why}</p>
                  <textarea
                    id={id}
                    value={text}
                    onChange={(e) => setAnswer(q.index, e.target.value)}
                    readOnly={readOnly}
                    rows={2}
                    aria-invalid={bad ? true : undefined}
                    aria-describedby={bad ? `${id}-problem` : undefined}
                    placeholder={q.blocking ? "Required before you can approve" : "Optional"}
                    className={`${INPUT} resize-y`}
                  />
                  {bad && (
                    <p id={`${id}-problem`} className="text-warn">
                      {bad}
                    </p>
                  )}
                </li>
              );
            })}
          </ol>
        </div>
      )}

      {view.assumptions.length > 0 && (
        <div className="space-y-4">
          <h4 className="text-sm font-medium">Assumptions</h4>
          <ul className="space-y-4">
            {view.assumptions.map((a) => {
              const choice = drafts.assumptions[a.index] ?? "";
              const name = `${base}-a${a.index}`;
              return (
                <li key={a.index} className="text-sm">
                  <fieldset disabled={readOnly} className="space-y-1.5">
                    <legend className="font-medium">
                      {carriedMark(a.carried, choice, a.decision) && <Badge tone="info">Carried over from the earlier plan</Badge>} {a.text}
                    </legend>
                    <p className="text-muted">{a.why}</p>
                    <div className="flex flex-wrap gap-x-5 gap-y-1">
                      <label className="inline-flex items-center gap-2">
                        <input type="radio" name={name} checked={choice === "approve"} onChange={() => setDecision(a.index, "approve")} />
                        <span>Approve (the work may rely on it)</span>
                      </label>
                      <label className="inline-flex items-center gap-2">
                        <input type="radio" name={name} checked={choice === "reject"} onChange={() => setDecision(a.index, "reject")} />
                        <span>Do not approve (the work must ask instead)</span>
                      </label>
                    </div>
                  </fieldset>
                </li>
              );
            })}
          </ul>
        </div>
      )}

      {problem && <p className="text-sm text-warn">{problem}</p>}
      {error && (
        <Alert tone={missing.length ? "warn" : "bad"} title={missing.length ? "Not ready to approve" : "That did not work"}>
          <p>{error}</p>
          {missing.length > 0 && (
            <ul className="mt-1 list-disc space-y-0.5 pl-5">
              {missing.map((m) => (
                <li key={m}>{m}</li>
              ))}
            </ul>
          )}
          {stale && (
            <div className="mt-2">
              <Button onClick={() => void reload()} busy={busy === "reload"} disabled={working || frozen}>
                Reload this plan (what you typed since the last save is left out)
              </Button>
            </div>
          )}
        </Alert>
      )}

      <div className="flex flex-wrap items-center gap-3">
        {locked ? (
          <Button onClick={() => void reopen()} busy={busy === "reopen"} disabled={working || frozen}>
            Reopen to change
          </Button>
        ) : (
          <>
            <Button onClick={() => void save()} busy={busy === "save"} disabled={!dirty || !!problem || working || frozen}>
              Save answers
            </Button>
            <Button variant="primary" onClick={() => void approve()} busy={busy === "approve"} disabled={stops.length > 0 || !!problem || working || frozen}>
              Approve this plan
            </Button>
          </>
        )}
        {!locked && dirty && <span className="text-sm text-muted">You have changes that are not saved. Approving saves them first.</span>}
      </div>

      <div className="space-y-1.5 border-t border-border pt-3">
        <Button onClick={() => void replan()} busy={busy === "replan"} disabled={working || frozen || !!replanBlock}>
          Plan again with my answers
        </Button>
        <p className="text-sm text-muted">
          {replanBlock ??
            "Makes a new plan from the request and your answers, measures it again, and keeps it as a separate plan. Answers you have typed are saved first; after that this plan stays as it is. It uses the folder, the model setting and the options in the form above (none of them is kept)."}
        </p>
        {!replanBlock && <p className="text-sm text-muted">{replanSent(form)}</p>}
      </div>

      {view.events.length > 0 && (
        <details className="text-sm">
          <summary className="cursor-pointer font-medium">History of this plan</summary>
          <ul className="mt-2 list-disc space-y-0.5 pl-5">
            {view.events.map((e, i) => (
              <li key={`${e.at}|${e.what}|${i}`}>{eventLine(e)}</li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
