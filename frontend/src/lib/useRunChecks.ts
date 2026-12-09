"use client";

import { useState } from "react";
import { api } from "./api";
import { checksPick } from "./runChecks";
import { NONE, defaultChoice } from "./taskCheck";
import type { TaskRunCheckOptions, TaskRunStartChecks } from "./types";

/**
 * The person's choices about letting a run's model check its own change (slice AW), before the run starts. Every tick starts CLEARED, so nothing is sent or run on anyone's behalf until they
 * ask: the box that turns checks on, the box that confirms the output goes to the model and its code runs unread, the install box and its package confirmation.
 *
 * What the project offers is read from the server only when the person clicks (the folder in the box may be a GitHub link, which a read downloads, so it is never done per keystroke), and the
 * answer is kept with the folder it was read for: when the folder in the box changes, the answer is stale and starting waits for a new read. A new read voids the choices made on the old one.
 */
export function useRunChecks(planId: string, repo: string) {
  const [on, setOn] = useState(false);
  const [asked, setAsked] = useState<{ repo: string; options: TaskRunCheckOptions } | null>(null);
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [picked, setPicked] = useState<string | null>(null);
  const [install, setInstallState] = useState(false);
  const [confirmPackages, setConfirmPackages] = useState(false);
  const [confirmOutput, setConfirmOutput] = useState(false);

  const given = repo.trim();
  const options: TaskRunCheckOptions | null = asked && asked.repo === given ? asked.options : null;
  const stale = asked !== null && asked.repo !== given;
  const choice = picked ?? (options ? defaultChoice(options) : NONE);
  const pick = checksPick({ on, options, choice, install, confirmPackages, confirmOutput });

  async function read() {
    if (!given) return;
    setAsking(true);
    setError(null);
    try {
      const found = await api.taskRunCheckOptions(planId, given);
      setAsked({ repo: given, options: found });
      setPicked(null); // what was chosen belongs to the options it was chosen from
      setInstallState(false);
      setConfirmPackages(false);
      setConfirmOutput(false); // the consent about the output was given for the project read before: a new read, possibly of another folder, asks again
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setAsking(false);
    }
  }

  return {
    on,
    options,
    stale,
    asking,
    error,
    dismissError: () => setError(null),
    choice,
    install,
    confirmPackages,
    confirmOutput,
    /** What Start sends for checks, or undefined (checks off, or something still missing). */
    body: pick.body as TaskRunStartChecks | undefined,
    /** Why Start is off because of checks, or null. */
    why: pick.why,
    setOn,
    setChoice: (key: string) => {
      setPicked(key);
      setInstallState(false); // what was ticked belonged to the offer before: another list of packages is another decision (the manual check does the same)
      setConfirmPackages(false);
    },
    setInstall: (value: boolean) => {
      setInstallState(value);
      setConfirmPackages(false);
    },
    setConfirmPackages,
    setConfirmOutput,
    read,
    /** A consent is for one run: after a start every tick goes back to cleared. What was read stays, for the same folder. */
    reset: () => {
      setOn(false);
      setPicked(null);
      setInstallState(false);
      setConfirmPackages(false);
      setConfirmOutput(false);
    },
  };
}

export type RunChecksChoice = ReturnType<typeof useRunChecks>;
