"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { Field, SELECT } from "@/components/SkillVersionPicker";
import { Alert, Button, Card, PageHeader, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { buildPlanRequest, EMPTY_FORM, formProblem, KINDS, MAX_BUDGET, sentSummary, taskProblem, type PlanForm } from "@/lib/plan";
import { replanRequest } from "@/lib/planSession";
import { loadRemembered } from "@/lib/repository";
import { traceMode } from "@/lib/taskTrace";
import type { PlanSessionView } from "@/lib/types";
import { useAsync } from "@/lib/useAsync";
import { KeptPlans } from "./KeptPlans";
import { PlanAnswers } from "./PlanAnswers";
import { PlanRun } from "./PlanRun";
import { PlanSuite } from "./PlanSuite";
import { PlanTrace } from "./PlanTrace";
import { PlanView } from "./PlanView";

const INPUT = "block w-full rounded-md border border-border bg-bg px-3 py-2 text-sm";

/**
 * A request planned before any work: what it contains and does not say, its size from the code graph, the process, the rules and a token plan. It is the
 * command line's `plan`, unchanged, behind one request. Nothing in the repository is changed or run. Every plan made here is KEPT (slice AN), so its questions
 * can be answered, its assumptions decided and the whole approved, and so the person can come back to it.
 */
export function PlanPage() {
  const provider = useAsync(api.provider, "provider-plan");
  const kept = useAsync(api.keptPlans, "kept-plans");
  const [form, setForm] = useState<PlanForm>(EMPTY_FORM);
  const [view, setView] = useState<PlanSessionView | null>(null); // the plan that is open: the server's state of it
  const [planning, setPlanning] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null); // the kept plan being opened or deleted
  const [error, setError] = useState<string | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false); // the open plan has typing that is not saved
  const [pending, setPending] = useState<(() => void) | null>(null); // what the person asked for while there was unsaved typing
  const seq = useRef(0); // an answer that comes back after a newer request was made is ignored
  const openRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    // after mount, so the first render matches the server's: the folder the Repository page last read is offered, and can be changed
    setForm((f) => ({ ...f, repo: loadRemembered().path }));
  }, []);

  // A plan that has just been made or opened is brought into view: the list of kept plans is above it.
  const openId = view?.id ?? null;
  useEffect(() => {
    if (openId) openRef.current?.scrollIntoView({ block: "start" });
  }, [openId]);

  // Reloading the page or closing the tab would also throw unsaved answers away: the browser is asked to say so first (it words the question itself).
  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  const set = <K extends keyof PlanForm>(key: K, value: PlanForm[K]) => setForm((f) => ({ ...f, [key]: value }));
  const taskText = taskProblem(form.task); // shown under the task box
  const otherText = formProblem({ ...form, task: "" }); // the first problem of the other boxes (folder, budget, patterns), shown above the button
  const problem = taskText ?? otherText;
  const modelReady = provider.data?.configured === true;
  const blockedByModel = !form.noAi && !modelReady; // a plan that asks a model needs one; "facts only" never does
  const busy = planning || busyId !== null; // one thing at a time: planning, opening and deleting never overlap

  /** Typing the person has not saved is never thrown away silently: they are asked first. */
  const guarded = (action: () => void) => (dirty ? setPending(() => action) : action());

  async function make() {
    const mine = ++seq.current;
    setPlanning(true);
    setError(null);
    try {
      const answer = await api.keepPlan(buildPlanRequest(form));
      if (mine === seq.current) {
        setView(answer);
        kept.reload();
      }
    } catch (err) {
      if (mine === seq.current) setError(err instanceof Error ? err.message : String(err));
    } finally {
      if (mine === seq.current) setPlanning(false);
    }
  }

  function run(e: FormEvent) {
    e.preventDefault();
    guarded(() => void make());
  }

  /** Make the open plan again from its saved answers: a NEW plan, opened here. The folder and options are the form's, because none of them is kept. A refusal is thrown for the answers box to say. */
  async function replan(id: string) {
    const mine = ++seq.current;
    setPlanning(true);
    setError(null);
    try {
      const made = await api.replanPlan(id, replanRequest(form));
      if (mine === seq.current) {
        setView(made);
        kept.reload();
      }
    } finally {
      if (mine === seq.current) setPlanning(false);
    }
  }

  async function open(id: string) {
    setBusyId(id);
    setListError(null);
    try {
      setView(await api.keptPlan(id));
    } catch (err) {
      setListError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyId(null);
    }
  }

  async function remove(id: string) {
    setBusyId(id);
    setListError(null);
    try {
      await api.deletePlan(id);
      if (id === openId) setView(null); // the open plan is gone: so is its unsaved typing (the answers box tells us on its way out)
      kept.reload();
    } catch (err) {
      setListError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyId(null);
    }
  }

  // The answers box reports every state of the plan the server gave back: a save, an approval, a reopen. The list shows how far each plan has got, so it is read again.
  const onView = (v: PlanSessionView) => {
    setView(v);
    kept.reload();
  };

  return (
    <>
      <PageHeader
        title="Task Plan"
        subtitle="Plan a task before doing it. It says what your request contains (with your own words as proof) and what it leaves out, how big the task is from the code graph, which phases it needs and when it stops to ask, which rules apply, and what reading it would cost. Then answer its questions and approve it. Nothing is run, and nothing in the repository is changed."
      />
      <div className="space-y-6">
        <Card className="p-5">
          <form onSubmit={(e) => void run(e)} className="space-y-4">
            <Field label="What should be done?">
              {(id) => (
                <textarea
                  id={id}
                  value={form.task}
                  onChange={(e) => set("task", e.target.value)}
                  rows={5}
                  placeholder={"Add a --json option to the `library list` command in `cli.py`. Do not change any other command."}
                  className={`${INPUT} resize-y`}
                />
              )}
            </Field>
            <p className="-mt-2 text-xs text-muted">Write code names in backticks, such as `parse_config` or `src/util.py`: only a name written that way is looked up as code.</p>
            {taskText && <p className="-mt-2 text-sm text-warn">{taskText}</p>}

            <Field label="Folder or GitHub link (optional)">
              {(id) => (
                <input
                  id={id}
                  value={form.repo}
                  onChange={(e) => set("repo", e.target.value)}
                  placeholder="C:\code\shop-api   or   https://github.com/owner/repo"
                  autoComplete="off"
                  spellCheck={false}
                  className={`${INPUT} font-mono`}
                />
              )}
            </Field>
            <p className="-mt-2 text-xs text-muted">
              Without a repository the size of the change, the rules and the reading plan cannot be measured. The path stays on this computer and is never shown back.
            </p>

            <label className="flex items-start gap-2 text-sm">
              <input type="checkbox" checked={form.noAi} onChange={(e) => set("noAi", e.target.checked)} className="mt-1" />
              <span>
                <span className="font-medium">Don&apos;t use a model (plan from facts only)</span>
                <span className="block text-muted">Only what the code can measure is planned; the request itself is not read.</span>
              </span>
            </label>

            <details className="text-sm">
              <summary className="cursor-pointer font-medium">Options</summary>
              <div className="mt-3 grid gap-4 sm:grid-cols-2">
                <Field label="Kind of task">
                  {(id) => (
                    <select id={id} value={form.kind} onChange={(e) => set("kind", e.target.value)} className={`${SELECT} w-full`}>
                      <option value="">Work it out from the request</option>
                      {KINDS.map((k) => (
                        <option key={k.value} value={k.value}>
                          {k.label}
                        </option>
                      ))}
                    </select>
                  )}
                </Field>
                <Field label="Raise the tier to">
                  {(id) => (
                    <select id={id} value={form.tier} onChange={(e) => set("tier", e.target.value)} className={`${SELECT} w-full`}>
                      <option value="">Work it out from the code</option>
                      {[0, 1, 2, 3].map((t) => (
                        <option key={t} value={String(t)}>
                          Tier {t}
                        </option>
                      ))}
                    </select>
                  )}
                </Field>
                <Field label="Reading budget (tokens)">
                  {(id) => <input id={id} value={form.budget} onChange={(e) => set("budget", e.target.value)} inputMode="numeric" placeholder={`up to ${MAX_BUDGET.toLocaleString("en-US")}`} className={INPUT} />}
                </Field>
                <Field label="Sensitive paths">
                  {(id) => (
                    <textarea
                      id={id}
                      value={form.sensitive}
                      onChange={(e) => set("sensitive", e.target.value)}
                      rows={2}
                      placeholder="src/auth/**, migrations/*"
                      className={`${INPUT} font-mono`}
                    />
                  )}
                </Field>
              </div>
              <p className="mt-2 text-xs text-muted">
                Tiers run from 0 (a typo) to 3 (complex or risky). Here a tier can only be raised. A task that touches a sensitive path is always tier 3.
              </p>
            </details>

            {blockedByModel && provider.data && (
              <Alert tone="warn" title="No AI model is set up yet">
                <p>{provider.data.detail}</p>
                <p className="mt-1">Set one up in Settings, or tick &ldquo;Don&apos;t use a model&rdquo; to plan from facts only.</p>
              </Alert>
            )}
            {otherText && <p className="text-sm text-warn">{otherText}</p>}

            <div className="flex flex-wrap items-center gap-3">
              <Button type="submit" variant="primary" busy={planning} disabled={!form.task.trim() || !!problem || blockedByModel || busy}>
                Plan it
              </Button>
              <p className="text-sm text-muted" aria-live="polite">
                {sentSummary(form)}
              </p>
            </div>
          </form>
        </Card>

        {planning && (
          <p role="status" className="flex items-center gap-2 text-sm text-muted">
            <Spinner /> {form.noAi ? "Reading the code…" : "Reading the request and the code. This takes a few seconds."}
          </p>
        )}
        {error && (
          <Alert tone="bad" title="The plan could not be made">
            {error}
          </Alert>
        )}

        {pending && (
          <Alert tone="warn" title="Your answers to the open plan are not saved">
            <p>Carrying on leaves them out. Saving them first keeps them with the plan.</p>
            <div className="mt-2 flex flex-wrap gap-2">
              <Button
                variant="danger"
                onClick={() => {
                  const next = pending;
                  setPending(null);
                  next(); // the typing is given up only when the answers box is really replaced (it then says so itself); if the request fails it is still there and still guarded
                }}
              >
                Leave them out and carry on
              </Button>
              <Button onClick={() => setPending(null)}>Stay and save them</Button>
            </div>
          </Alert>
        )}

        {listError && (
          <Alert tone="bad" title="That did not work" onDismiss={() => setListError(null)}>
            {listError}
          </Alert>
        )}
        {kept.error ? (
          <Alert tone="bad" title="The kept plans could not be read">
            {kept.error.message}
          </Alert>
        ) : kept.data ? (
          <KeptPlans
            plans={kept.data}
            openId={openId}
            busyId={planning ? "planning" : busyId}
            onOpen={(id) => guarded(() => void open(id))}
            onDelete={(id) => void remove(id)}
          />
        ) : (
          <p role="status" className="flex items-center gap-2 text-sm text-muted">
            <Spinner /> Reading your kept plans…
          </p>
        )}

        <div ref={openRef} className="space-y-6 scroll-mt-4">
          {view && (
            <>
              <PlanView plan={view.plan} answersBelow origin={view.origin} onOpenEarlier={(id) => guarded(() => void open(id))} busy={busy} />
              <Card className="space-y-6 p-5">
                <PlanAnswers key={view.id} view={view} onView={onView} onDirty={setDirty} frozen={busy} form={form} onReplan={replan} modelMissing={provider.data?.configured === false} />
                {view.status === "approved" && view.approval && <PlanSuite key={`${view.id}:${view.approval.fingerprint}`} planId={view.id} />}
                {view.status === "approved" && view.approval && <PlanRun key={`run:${view.id}:${view.approval.fingerprint}`} planId={view.id} repoHint={form.repo} />}
                {view.status === "approved" && view.approval && (
                  <PlanTrace key={`trace:${view.id}:${view.approval.fingerprint}`} planId={view.id} repoHint={form.repo} mode={traceMode(view.plan.phases)} />
                )}
              </Card>
            </>
          )}
        </div>
      </div>
    </>
  );
}
