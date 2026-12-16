import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import type { TaskCheck, TaskCheckInstall, TaskCheckOffer, TaskCheckSelection } from "@/lib/types";
import { sampleCheck, sampleCheckPreview, sampleRun } from "@/test/fixtures";
import { PlanCheck } from "./PlanCheck";

// Slice CB (docs/check-this-repo.md): "Only the tests named for the changed files". What is pinned here is what a person sees and what the page sends: the choice is there only for a test command that
// takes file names, it starts as "all the tests", it is forgotten when another test command is picked, nothing is sent for it unless it was chosen, and what ran is told in words afterwards.

afterEach(() => {
  vi.restoreAllMocks();
});

const install = (over: Partial<TaskCheckInstall> = {}): TaskCheckInstall => ({
  kind: "python", files: ["requirements.txt"], packages: 12, install_scripts: 0, floating: false, refused: [], not_read: [], cached: { installed_at: "2026-12-01T10:00:00+00:00", floating: false },
  needs_network: false, workspaces: 0, ...over,
});

const selection = (over: Partial<TaskCheckSelection> = {}): TaskCheckSelection => ({ named: ["tests/test_util.py"], ran: 1, of: 3, new: 0, outside: 0, cut: 0, unplain: 0, unnamed: [], ...over });

const pytest = (over: Partial<TaskCheckOffer> = {}): TaskCheckOffer => ({ id: "python-pytest", folder: "backend", label: "Python pytest (python -m pytest)", install: install(), selection: selection(), ...over });
const unittest = (over: Partial<TaskCheckOffer> = {}): TaskCheckOffer => ({ id: "python-unittest", folder: "", label: "Python unittest (python -m unittest discover)", install: install(), selection: null, ...over });

const working = (): TaskCheck => sampleCheck("", { status: "working", outcome: "", headline: "", result: null });

/** Draw the section for a finished run with these offers, and no check yet. */
async function openWith(...tests: TaskCheckOffer[]) {
  vi.spyOn(api, "taskCheckPreview").mockResolvedValue(sampleCheckPreview({ tests }));
  vi.spyOn(api, "taskChecks").mockResolvedValue([]);
  vi.spyOn(api, "taskCheck").mockResolvedValue(working());
  render(<PlanCheck run={sampleRun({ proposed: 2, status: "done" })} />);
  await screen.findByText("Tests to run before and after the change");
}

const SCOPE = "Which of these tests";
const ALL = /All the tests in this folder/;
const CHANGED = /Only the tests named for the changed files/;
const radio = (name: RegExp) => screen.getByRole("radio", { name }) as HTMLInputElement;

describe("the choice of which tests to run", () => {
  it("is not there for a test command that takes no file names", async () => {
    await openWith(unittest());
    expect(screen.queryByText(SCOPE)).toBeNull();
    expect(screen.queryByRole("radio", { name: CHANGED })).toBeNull();
  });

  it("is not there for an offer from a server that does not send a selection at all", async () => {
    const older = pytest();
    delete older.selection;
    await openWith(older);
    expect(screen.queryByText(SCOPE)).toBeNull();
  });

  it("is not there for 'Do not run tests'", async () => {
    await openWith(pytest());
    fireEvent.click(radio(/Do not run tests/));
    expect(screen.queryByText(SCOPE)).toBeNull();
  });

  it("offers both choices for a command that takes file names, starting with all the tests", async () => {
    await openWith(pytest());
    expect(screen.getByText(SCOPE)).toBeTruthy();
    expect(radio(ALL).checked).toBe(true);
    expect(radio(CHANGED).checked).toBe(false);
    expect(radio(CHANGED).closest("label")?.textContent).toMatch(/\(1 of 3 test files\)/); // how many test files it would run, before anything is chosen
  });

  it("links the choice to the sentence that says which test files it means, once it is chosen, so a screen reader reads it with the group", async () => {
    await openWith(pytest());
    const group = screen.getByRole("group", { name: SCOPE });
    expect(group.getAttribute("aria-describedby")).toBeNull(); // nothing is described while the choice is "all the tests"
    fireEvent.click(radio(CHANGED));
    const id = group.getAttribute("aria-describedby");
    expect(id).toBeTruthy();
    const described = document.getElementById(id as string);
    expect(described?.textContent).toMatch(/named for the changed files/);
    expect(described?.textContent).toMatch(/by file name only/);
    fireEvent.click(radio(ALL));
    expect(group.getAttribute("aria-describedby")).toBeNull(); // never a pointer to a sentence that is not there
  });

  it("tells which test files would run, and that the match is by name only, once it is chosen", async () => {
    await openWith(pytest());
    expect(screen.queryByText(/is named for the changed files/)).toBeNull();
    fireEvent.click(radio(CHANGED));
    expect(screen.getByText(/1 of the 3 test files is named for the changed files: tests\/test_util\.py\./)).toBeTruthy();
    expect(screen.getByText(/by file name only, so nothing here says the tests chosen cover the change/)).toBeTruthy();
  });

  it("says plainly that no test would run when none is named for the changed files", async () => {
    await openWith(pytest({ selection: selection({ named: [], ran: 0, unnamed: ["src/lonely.py"] }) }));
    fireEvent.click(radio(CHANGED));
    expect(screen.getByText(/No test file is named for the changed files, so no test would run\./)).toBeTruthy();
    expect(screen.getByText(/No test is named for: src\/lonely\.py\./)).toBeTruthy();
  });

  it("is forgotten when another test command is picked, so a choice for one is never sent for another", async () => {
    await openWith(pytest(), unittest());
    fireEvent.click(radio(CHANGED));
    fireEvent.click(radio(/Python unittest/));
    fireEvent.click(radio(/backend: Python pytest/));
    expect(radio(ALL).checked).toBe(true);
    expect(radio(CHANGED).checked).toBe(false);
  });
});

describe("starting a check", () => {
  const start = () => vi.spyOn(api, "startTaskCheck").mockResolvedValue(working());

  it("sends no scope when every test was left chosen: the request is what it always was", async () => {
    await openWith(pytest());
    const sent = start();
    fireEvent.click(screen.getByLabelText("Install the project's packages first")); // pytest has to be among the packages
    fireEvent.click(screen.getByRole("button", { name: "Check the change" }));
    await waitFor(() => expect(sent).toHaveBeenCalledTimes(1));
    expect(sent).toHaveBeenCalledWith(sampleRun().id, { tests: "python-pytest", folder: "backend", install: true, confirm_packages_sent: false });
  });

  it("sends scope 'changed' when only the tests named for the changed files were chosen", async () => {
    await openWith(pytest());
    const sent = start();
    fireEvent.click(radio(CHANGED));
    fireEvent.click(screen.getByLabelText("Install the project's packages first"));
    fireEvent.click(screen.getByRole("button", { name: "Check the change" }));
    await waitFor(() => expect(sent).toHaveBeenCalledTimes(1));
    expect(sent).toHaveBeenCalledWith(sampleRun().id, { tests: "python-pytest", folder: "backend", install: true, confirm_packages_sent: false, scope: "changed" });
  });

  it("does not leave the person stuck on a choice they cannot see: a refreshed preview with no selection for the offer starts with every test", async () => {
    // A start the server refuses makes the page read the preview again. If that preview no longer holds a selection for this offer, the choice is gone from the page, so it must also be gone from
    // the rules: it is neither sent nor allowed to keep Start disabled with a reason the person has no control to undo.
    vi.spyOn(api, "taskCheckPreview").mockResolvedValueOnce(sampleCheckPreview({ tests: [pytest()] })).mockResolvedValue(sampleCheckPreview({ tests: [pytest({ selection: null })] }));
    vi.spyOn(api, "taskChecks").mockResolvedValue([]);
    vi.spyOn(api, "taskCheck").mockResolvedValue(working());
    const sent = vi.spyOn(api, "startTaskCheck").mockRejectedValueOnce(new Error("The project changed.")).mockResolvedValue(working());
    render(<PlanCheck run={sampleRun({ proposed: 2, status: "done" })} />);
    await screen.findByText("Tests to run before and after the change");
    fireEvent.click(radio(CHANGED));
    fireEvent.click(screen.getByLabelText("Install the project's packages first"));
    fireEvent.click(screen.getByRole("button", { name: "Check the change" }));
    await screen.findByText("The project changed.");
    await waitFor(() => expect(screen.queryByText(SCOPE)).toBeNull()); // the preview was read again and no longer offers the choice
    const again = screen.getByRole("button", { name: "Check the change" }) as HTMLButtonElement;
    expect(again.disabled).toBe(false);
    fireEvent.click(again);
    await waitFor(() => expect(sent).toHaveBeenCalledTimes(2));
    expect(sent.mock.calls[1][1]).not.toHaveProperty("scope");
  });

  it("never sends a scope for a command that takes no file names", async () => {
    await openWith(unittest());
    const sent = start();
    fireEvent.click(screen.getByRole("button", { name: "Check the change" }));
    await waitFor(() => expect(sent).toHaveBeenCalledTimes(1));
    expect(sent.mock.calls[0][1]).not.toHaveProperty("scope");
  });
});

describe("a finished check that asked for only some of the tests", () => {
  const finished = (): TaskCheck => {
    const base = sampleCheck();
    return {
      ...base, outcome: "tests_regressed", headline: "Tests that passed now fail. Did not run: Python pytest: only 1 of 3 test files ran.", tests_choice: "python-pytest",
      request: { folder: "backend", install: true, scope: "changed" },
      result: {
        ...base.result!, outcome: "tests_regressed",
        tests: {
          command: "python -m pytest", folder: "backend", compared_by: "names", newly_failing: ["tests/test_util.py::test_total"], scope: "changed", selection: selection(),
          before: { exit_code: 0, timed_out: false, ran: 4, failed: [], parsed: true }, after: { exit_code: 1, timed_out: false, ran: 4, failed: ["tests/test_util.py::test_total"], parsed: true },
        },
        did_not_run: ["Python pytest: only 1 of 3 test files ran, the ones named for the changed files; the other 2 were not run."],
      },
    };
  };

  async function show(check: TaskCheck) {
    vi.spyOn(api, "taskCheckPreview").mockResolvedValue(sampleCheckPreview({ tests: [pytest()] }));
    vi.spyOn(api, "taskChecks").mockResolvedValue([check]);
    vi.spyOn(api, "taskCheck").mockResolvedValue(check);
    render(<PlanCheck run={sampleRun({ proposed: 2, status: "done" })} />);
    await screen.findByLabelText("The check");
  }

  it("says what was asked for, which test files ran, and what did not run", async () => {
    await show(finished());
    expect(screen.getAllByText(/only the tests named for the changed files/).length).toBeGreaterThan(0); // the request line, and the line in the list of checks
    expect(screen.getByText("Test files run, the ones named for the changed files (1 of 3): tests/test_util.py")).toBeTruthy();
    expect(screen.getByText(/only 1 of 3 test files ran, the ones named for the changed files; the other 2 were not run\./)).toBeTruthy();
  });

  it("does not say the test files ran when the packages could not be installed and no test was run at all", async () => {
    // The review of slice CB: the server stores which files were asked for before it installs anything, so a check that stopped at the install still has a selection.
    const check = finished();
    const noRun = { ...check, result: { ...check.result!, tests: { ...check.result!.tests, before: null, after: null, newly_failing: [], compared_by: "" } } };
    await show(noRun);
    const shown = within(screen.getByLabelText("The check"));
    expect(shown.getByText(/^Test files asked for, the ones named for the changed files \(1 of 3\), but the tests were not run both before and after the change: tests\/test_util\.py$/)).toBeTruthy();
    expect(shown.queryByText(/Test files run/)).toBeNull();
  });

  it("says nothing about test files for a check that ran every test", async () => {
    const all = sampleCheck();
    await show({ ...all, tests_choice: "python-pytest", result: { ...all.result!, tests: { ...all.result!.tests, command: "python -m pytest" } } });
    const shown = within(screen.getByLabelText("The check")); // the form above it offers the choice, so only the finished check is looked at
    expect(shown.getByText("python -m pytest")).toBeTruthy(); // the tests block is drawn, so the missing line is not just a missing block
    expect(shown.queryByText(/Test files run/)).toBeNull();
    expect(shown.queryByText(/only the tests named for the changed files/i)).toBeNull();
  });
});
