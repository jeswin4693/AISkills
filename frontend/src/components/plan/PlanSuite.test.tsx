import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "@/lib/api";
import { COPY_LABEL, PERMISSIONS_TITLE } from "@/lib/permissions";
import { RECORDER_NOTE, SAVE_BUTTON, SAVE_TEXT } from "@/lib/suite";
import type { SuitePermissions, SuiteSaveResult, SuiteView } from "@/lib/types";
import { PlanSuite } from "./PlanSuite";

// Slice BH. Only the server's answers are replaced (`api.planSuite`, `api.saveSuite`); the component and every rule it uses are the real ones.

afterEach(() => {
  vi.restoreAllMocks();
});

const NAME = "task-ab12cd34";

function suite(over: Partial<SuiteView> = {}): SuiteView {
  return {
    name: NAME, files: [{ path: ".claude-plugin/plugin.json", role: "manifest", size: 40, tokens: 10, text: "{}" }], phases: [], left_out: 0, skills_tokens: 900,
    checks: [{ name: "the plugin check", status: "passed", detail: "" }], hooks: false, guard: null, recorder: null, approval_words: {}, permissions: null, ...over,
  };
}

function result(over: Partial<SuiteSaveResult> = {}): SuiteSaveResult {
  const version = { name: NAME, version: 1, tag: "v1", created_at: "", content_hash: "", files: {}, source_kind: "saved", source_label: "", note: "", skill_version: "", checks: [] };
  return { refused: false, created: true, name: NAME, version, previous: null, checks: [], changes: [], risk: null, suite: NAME, hooks: false, approvals: false, ...over };
}

const saveButton = () => screen.getByRole("button", { name: SAVE_BUTTON }) as HTMLButtonElement;

/** Build the suite the way a person does: press the button and wait for the answer. */
async function built(view: SuiteView = suite()) {
  const planSuite = vi.spyOn(api, "planSuite").mockResolvedValue(view);
  const utils = render(<PlanSuite planId="p" />);
  fireEvent.click(screen.getByRole("button", { name: "Build the suite" }));
  await screen.findByRole("button", { name: SAVE_BUTTON });
  return { planSuite, ...utils };
}

describe("before a suite is built", () => {
  it("offers no save: there is nothing on screen to save", () => {
    render(<PlanSuite planId="p" />);
    expect(screen.queryByRole("button", { name: SAVE_BUTTON })).toBeNull();
  });

  it("saves nothing just by building", async () => {
    const save = vi.spyOn(api, "saveSuite").mockResolvedValue(result());
    await built();
    expect(save).not.toHaveBeenCalled();
  });
});

describe("a built suite", () => {
  it("offers the save beside the download, and says first what the suite holds and where the copy goes", async () => {
    await built();
    expect(screen.getByRole("button", { name: "Download zip" })).toBeTruthy();
    expect(saveButton().disabled).toBe(false);
    expect(screen.getByText(SAVE_TEXT)).toBeTruthy();
  });

  it("is saved with the choice of the hook it was BUILT with, not the box's state now: what is kept is what was looked at", async () => {
    const save = vi.spyOn(api, "saveSuite").mockResolvedValue(result({ hooks: true }));
    await built(suite({ hooks: true })); // built with the hook; the box on the page is still cleared
    fireEvent.click(saveButton());
    await screen.findByText(/Saved 'task-ab12cd34'/);
    expect(save).toHaveBeenCalledTimes(1);
    expect(save).toHaveBeenCalledWith("p", true);
  });

  it("is saved without the hook when it was built without it, even if the box was ticked afterwards", async () => {
    const save = vi.spyOn(api, "saveSuite").mockResolvedValue(result());
    await built(suite({ hooks: false }));
    fireEvent.click(screen.getByLabelText(/Include the enforcement hook/)); // ticked after building
    fireEvent.click(saveButton());
    await screen.findByText(/Saved 'task-ab12cd34'/);
    expect(save).toHaveBeenCalledWith("p", false);
  });

  it("says a first save in words and links to the entry in the plugin library", async () => {
    vi.spyOn(api, "saveSuite").mockResolvedValue(result());
    await built();
    fireEvent.click(saveButton());
    await screen.findByText("Saved 'task-ab12cd34' as v1 in the plugin library.");
    const link = screen.getByRole("link", { name: /Open it in the library/ });
    expect(link.getAttribute("href")).toBe(`/library/${NAME}?kind=plugin`);
  });

  it("says the same suite was already there, and that nothing new was saved", async () => {
    vi.spyOn(api, "saveSuite").mockResolvedValue(result({ created: false }));
    await built();
    fireEvent.click(saveButton());
    expect(await screen.findByText("Already in the library: 'task-ab12cd34' has these same files as v1, so nothing new was saved.")).toBeTruthy();
  });

  it("says what got riskier when the same plan is saved again with the hook, and never that it is safe", async () => {
    const base = result().version!;
    vi.spyOn(api, "saveSuite").mockResolvedValue(
      result({
        hooks: true, version: { ...base, version: 2, tag: "v2" }, previous: "v1",
        changes: [{ path: "hooks/hooks.json", status: "added", text: "", binary: false }],
        risk: { older: "v1", newer: "v2", level: "more_risk", counts: { riskier: 1, look: 0, safer: 0 }, changes: [], note: "" },
      }),
    );
    await built(suite({ hooks: true }));
    fireEvent.click(saveButton());
    await screen.findByText("Saved 'task-ab12cd34' as v2, the next version after v1, in the plugin library.");
    expect(screen.getByText("1 file changed since v1.")).toBeTruthy();
    expect(screen.getByText(/Compared with v1, 1 change makes it riskier/)).toBeTruthy();
    expect(screen.getByText(/carries the enforcement hook/)).toBeTruthy();
    expect(document.body.textContent?.toLowerCase()).not.toMatch(/\b(is|are|was|looks) safe\b/);
  });

  it("shows the library's refusal as an alert with its checks, and no link to an entry that was not made", async () => {
    vi.spyOn(api, "saveSuite").mockResolvedValue(
      result({ refused: true, created: false, version: null, checks: [{ name: "the library's own check", status: "failed", detail: "no" }] }),
    );
    await built();
    fireEvent.click(saveButton());
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Refused: nothing was saved.");
    expect(alert.textContent).toContain("the library's own check");
    expect(screen.queryByRole("link", { name: /Open it in the library/ })).toBeNull();
  });

  it("says the server's own words when it refuses (the plan was reopened, the record changed) and stays where it is", async () => {
    vi.spyOn(api, "saveSuite").mockRejectedValue(new ApiError(409, "This plan is not approved."));
    await built();
    fireEvent.click(saveButton());
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("The suite could not be saved");
    expect(alert.textContent).toContain("This plan is not approved.");
    expect(saveButton().disabled).toBe(false); // it can be tried again
  });

  it("is off, with the reason, while a check has failed: nothing is asked", async () => {
    const save = vi.spyOn(api, "saveSuite").mockResolvedValue(result());
    await built(suite({ checks: [{ name: "a failing check", status: "failed", detail: "bad" }] }));
    expect(saveButton().disabled).toBe(true);
    expect(screen.getByText("A check failed, so the suite is not saved: see the checks above.")).toBeTruthy();
    fireEvent.click(saveButton());
    expect(save).not.toHaveBeenCalled();
  });

  it("asks once, and is off while the request is out", async () => {
    let finish: (r: SuiteSaveResult) => void = () => undefined;
    const save = vi.spyOn(api, "saveSuite").mockReturnValue(new Promise<SuiteSaveResult>((resolve) => (finish = resolve)));
    await built();
    fireEvent.click(saveButton());
    await waitFor(() => expect(saveButton().disabled).toBe(true));
    fireEvent.click(saveButton());
    expect(save).toHaveBeenCalledTimes(1);
    finish(result());
    await screen.findByText(/Saved 'task-ab12cd34'/);
    await waitFor(() => expect(saveButton().disabled).toBe(false));
  });

  it("asks once even for two clicks in the same moment, before the page has drawn the button as off", async () => {
    let finish: (r: SuiteSaveResult) => void = () => undefined;
    const save = vi.spyOn(api, "saveSuite").mockReturnValue(new Promise<SuiteSaveResult>((resolve) => (finish = resolve)));
    await built();
    act(() => {
      const button = saveButton();
      button.click();
      button.click(); // one batch of updates: the button is still drawn as on for the second click
    });
    expect(save).toHaveBeenCalledTimes(1);
    finish(result());
    await screen.findByText(/Saved 'task-ab12cd34'/);
  });

  it("clears the words of an earlier refusal when it is tried again and works", async () => {
    vi.spyOn(api, "saveSuite").mockRejectedValueOnce(new ApiError(409, "This plan is not approved.")).mockResolvedValueOnce(result());
    await built();
    fireEvent.click(saveButton());
    await screen.findByText("This plan is not approved.");
    fireEvent.click(saveButton());
    await screen.findByText(/Saved 'task-ab12cd34'/);
    expect(screen.queryByText("This plan is not approved.")).toBeNull();
  });

  it("takes the old sentence away while a new save is out: it must not stand beside a request that may end differently", async () => {
    let finish: (r: SuiteSaveResult) => void = () => undefined;
    vi.spyOn(api, "saveSuite")
      .mockResolvedValueOnce(result())
      .mockReturnValueOnce(new Promise<SuiteSaveResult>((resolve) => (finish = resolve)));
    await built();
    fireEvent.click(saveButton());
    await screen.findByText(/Saved 'task-ab12cd34' as v1/);
    fireEvent.click(saveButton());
    await waitFor(() => expect(screen.queryByText(/Saved 'task-ab12cd34' as v1/)).toBeNull());
    finish(result({ created: false }));
    await screen.findByText(/Already in the library/);
  });

  it("forgets what an earlier save said when the suite is built again: the sentence is about the suite on screen", async () => {
    vi.spyOn(api, "saveSuite").mockResolvedValue(result());
    await built();
    fireEvent.click(saveButton());
    await screen.findByText(/Saved 'task-ab12cd34'/);
    fireEvent.click(screen.getByRole("button", { name: "Build it again" }));
    await waitFor(() => expect(screen.queryByText(/Saved 'task-ab12cd34'/)).toBeNull());
  });

  it("forgets an earlier refusal too, when the suite is built again", async () => {
    vi.spyOn(api, "saveSuite").mockRejectedValue(new ApiError(400, "The suite did not pass its checks, so it is not saved: x"));
    await built();
    fireEvent.click(saveButton());
    await screen.findByText(/The suite could not be saved/);
    fireEvent.click(screen.getByRole("button", { name: "Build it again" }));
    await waitFor(() => expect(screen.queryByText(/The suite could not be saved/)).toBeNull());
  });
});

describe("the approval recorder (slice BN)", () => {
  const phase = (id: string, approval: boolean, file: string) => ({ id, title: id, skill: `${NAME}-${id}`, reads: "00-plan.md", writes: file || "the code", gate: "done", approval, file });
  const phases = [phase("requirements", false, "01-requirements.md"), phase("design", true, "02-design.md"), phase("implement", true, "")];
  const guard = { title: "Keep an approved task to its allowed files", summary: "Stops a file change that is not allowed." };
  const recorder = { title: "Record the person's approval of a phase", summary: "Writes a marker. It is not a signature." };
  const withRecorder = (over: Partial<SuiteView> = {}) =>
    suite({ hooks: true, phases, guard, recorder, approval_words: { design: `approve ${NAME} design`, implement: `approve ${NAME} implement` }, ...over });

  it("is shown beside the guard, with what it keeps and what it is not, and its own words say it is not a signature", async () => {
    await built(withRecorder());
    const block = screen.getByLabelText("The approval recorder");
    expect(block.textContent).toContain(recorder.title);
    expect(block.textContent).toContain(recorder.summary);
    expect(block.textContent).toContain(RECORDER_NOTE);
    expect(screen.getByLabelText("The hook").textContent).toContain(guard.title); // the guard keeps its own block
  });

  it("names both hook blocks as groups, so a screen reader announces them", async () => {
    await built(withRecorder());
    expect(screen.getByRole("group", { name: "The hook" }).textContent).toContain(guard.title);
    expect(screen.getByRole("group", { name: "The approval recorder" }).textContent).toContain(recorder.title);
  });

  it("gives the exact words to type next to each phase the person approves, and a dash for a phase they do not", async () => {
    await built(withRecorder());
    expect(screen.getByRole("columnheader", { name: "Words to type" })).toBeTruthy();
    const rows = within(screen.getByRole("table", { name: "The phases of the suite" })).getAllByRole("row");
    const cells = (row: HTMLElement) => within(row).getAllByRole("cell").map((c) => c.textContent);
    expect(cells(rows[1]).at(-1)).toBe("—"); // requirements: nobody approves it
    const dash = within(rows[1]).getAllByRole("cell").at(-1)!;
    expect(dash.getAttribute("aria-label")).toBe("no words to type"); // a screen reader says that instead of reading a dash
    expect(within(rows[2]).getAllByRole("cell").at(-1)!.getAttribute("aria-label")).toBeNull(); // a real phrase is read as it is
    expect(cells(rows[2]).at(-1)).toBe(`approve ${NAME} design`);
    expect(cells(rows[3]).at(-1)).toBe(`approve ${NAME} implement`); // a phase that writes code is approved too
  });

  it("is not there for a suite with only the guard, or with no hook: no block and no column", async () => {
    await built(suite({ hooks: true, phases, guard }));
    expect(screen.queryByLabelText("The approval recorder")).toBeNull();
    expect(screen.queryByRole("columnheader", { name: "Words to type" })).toBeNull();
  });

  it("draws everything the server wrote as plain text: words that look like markup stay text", async () => {
    const hostile = '<img src=x onerror="document.title=1"> approve';
    const { container } = await built(withRecorder({ recorder: { title: hostile, summary: hostile }, approval_words: { design: hostile } }));
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getAllByText(hostile, { exact: false }).length).toBeGreaterThan(0);
  });

  it("says which suite is on screen in the plural when it carries both hooks", async () => {
    await built(withRecorder());
    fireEvent.click(screen.getByLabelText(/Include the enforcement hook/)); // the box now matches the suite that was built with the hooks
    expect(screen.getByText("This suite carries the enforcement hooks.")).toBeTruthy();
  });
});

describe("the permission suggestion (slice BM)", () => {
  const perms = (over: Partial<SuitePermissions> = {}): SuitePermissions => ({
    path: `skills/${NAME}/files/suggested-permissions.json`, text: '{\n  "permissions": {}\n}\n', allow: ["Edit(/src/a.py)"], ask: [], deny: ["Read(**/.env)"], dropped: [], ...over,
  });

  it("is shown in section 7 once a suite is built, with its own heading", async () => {
    await built(suite({ permissions: perms() }));
    expect(screen.getByRole("heading", { name: PERMISSIONS_TITLE })).toBeTruthy();
    expect(screen.getByRole("list", { name: "Allowed without asking" })).toBeTruthy();
  });

  it("is not shown before a suite is built", () => {
    render(<PlanSuite planId="p" />);
    expect(screen.queryByRole("heading", { name: PERMISSIONS_TITLE })).toBeNull();
  });

  it("is left out without a word and without a crash when the suite holds none", async () => {
    await built(suite({ permissions: null }));
    expect(screen.queryByRole("heading", { name: PERMISSIONS_TITLE })).toBeNull();
    expect(screen.getByRole("button", { name: SAVE_BUTTON })).toBeTruthy();
  });

  it("sits between the files and what was checked, so it is read before the download is offered", async () => {
    await built(suite({ permissions: perms() }));
    const before = screen.getByRole("heading", { name: "The files" });
    const block = screen.getByRole("heading", { name: PERMISSIONS_TITLE });
    const after = screen.getByRole("heading", { name: "What was checked" });
    expect(before.compareDocumentPosition(block) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(block.compareDocumentPosition(after) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("forgets that it was copied when the suite is built again with a different suggestion: the sentence is about the text on screen", async () => {
    Object.defineProperty(navigator, "clipboard", { value: { writeText: async () => {} }, configurable: true });
    const first = suite({ permissions: perms() });
    const planSuite = vi.spyOn(api, "planSuite").mockResolvedValue(first);
    render(<PlanSuite planId="p" />);
    fireEvent.click(screen.getByRole("button", { name: "Build the suite" }));
    await screen.findByRole("button", { name: COPY_LABEL });
    fireEvent.click(screen.getByRole("button", { name: COPY_LABEL }));
    await screen.findByText("Copied.");
    planSuite.mockResolvedValue(suite({ permissions: perms({ text: "{}\n", allow: [] }) }));
    fireEvent.click(screen.getByRole("button", { name: "Build it again" }));
    await waitFor(() => expect(screen.queryByText("Copied.")).toBeNull());
    Reflect.deleteProperty(navigator, "clipboard");
  });

  it("sends nothing and saves nothing by being shown or copied", async () => {
    const save = vi.spyOn(api, "saveSuite");
    await built(suite({ permissions: perms() }));
    expect(save).not.toHaveBeenCalled();
  });
});
