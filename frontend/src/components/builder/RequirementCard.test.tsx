import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "@/lib/api";
import { CHANGE_HINT, CHANGE_MAX } from "@/lib/builder";
import type { BuildSession, RequirementSpec } from "@/lib/types";
import { RequirementCard } from "./RequirementCard";

// Slice CM (docs/edit-requirement.md): on "Check the requirement" a person can change the ONE item that was read wrongly, without starting over. The box holds the item's present text, the server
// (code, no model) judges the change, and Approve and build waits while a box is open so nothing typed is lost without the person seeing it.

const spec: RequirementSpec = {
  kind: "skill", goal: "Find duplicate functions in a repository", inputs: ["a TypeScript repository"], outputs: ["a list of duplicate pairs"],
  constraints: ["never edit files", "always ask first"], acceptance_criteria: ["every pair is listed with file and line"], failure_behavior: "stop and say so",
  quotes: { goal: "finds duplicate functions", constraints: "It must never edit files." }, user_words: "", rounds: 1,
};

const session = (over: Partial<BuildSession> = {}): BuildSession => ({
  id: "s1", kind: "skill", status: "awaiting_approval", description: "Find duplicate functions", round: 1, max_rounds: 3, with_scripts: false, questions: [], spec, result: null,
  error: "", retryable: false, model_calls: 1, notes: [], saved: null, created_at: "2026-12-18T10:00:00+00:00", updated_at: "2026-12-18T10:00:05+00:00", job: null, edited: [], ...over,
});

beforeEach(() => {
  vi.spyOn(api, "kinds").mockResolvedValue([]); // no kind list: the card uses the skill's own six items
});
afterEach(() => {
  vi.restoreAllMocks();
});

const open = (label: string) => fireEvent.click(screen.getByRole("button", { name: `Change ${label}` }));
const typeInto = (label: RegExp, text: string) => fireEvent.change(screen.getByRole("textbox", { name: label }), { target: { value: text } });

describe("RequirementCard: changing one item", () => {
  it("offers a Change button for each of the six items, and says an item can be changed instead of starting over", () => {
    render(<RequirementCard session={session()} onSession={vi.fn()} />);
    const names = screen.getAllByRole("button", { name: /^Change / }).map((b) => b.getAttribute("aria-label"));
    expect(names).toEqual([
      "Change Goal", "Change What it receives", "Change What it produces", "Change Rules it must respect", "Change How we will know it works", "Change When something goes wrong",
    ]);
    expect(document.body.textContent ?? "").toMatch(/If one item is wrong, change it/);
    expect(screen.getByRole("link", { name: "Start over" })).toBeTruthy();
  });

  it("opens a box holding the item's present text, one entry on each line, with what to type under it", () => {
    render(<RequirementCard session={session()} onSession={vi.fn()} />);
    open("Rules it must respect");
    const box = screen.getByRole("textbox", { name: /Rules it must respect/ }) as HTMLTextAreaElement;
    expect(box.value).toBe("never edit files\nalways ask first");
    expect(screen.getByText('One rule on each line. Say "none" if there are none.')).toBeTruthy();
    expect(screen.getByRole("button", { name: "Save change" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeTruthy();
    expect(screen.getAllByRole("textbox")).toHaveLength(1); // only this item is in a box; the other five are still read-only text
  });

  it("holds a single item (the goal) as one sentence", () => {
    render(<RequirementCard session={session()} onSession={vi.fn()} />);
    open("Goal");
    expect((screen.getByRole("textbox", { name: /Goal/ }) as HTMLTextAreaElement).value).toBe("Find duplicate functions in a repository");
  });

  it("stops a text at the server's limit", () => {
    render(<RequirementCard session={session()} onSession={vi.fn()} />);
    open("Goal");
    expect((screen.getByRole("textbox", { name: /Goal/ }) as HTMLTextAreaElement).maxLength).toBe(5000);
  });

  it("closes the box on Cancel and throws the typing away without asking the server anything", () => {
    const change = vi.spyOn(api, "changeRequirement");
    render(<RequirementCard session={session()} onSession={vi.fn()} />);
    open("Rules it must respect");
    typeInto(/Rules it must respect/, "something else");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.getByText("never edit files")).toBeTruthy(); // the requirement is as it was
    expect(change).not.toHaveBeenCalled();
    open("Rules it must respect"); // and opening it again starts from the requirement, not from what was typed
    expect((screen.getByRole("textbox") as HTMLTextAreaElement).value).toBe("never edit files\nalways ask first");
  });

  it("saves exactly what was typed for that item, hands the session back to the page and closes the box", async () => {
    const changed = session({ edited: ["constraints"], spec: { ...spec, constraints: ["never touch the network"], quotes: { ...spec.quotes, constraints: "never touch the network" } } });
    const change = vi.spyOn(api, "changeRequirement").mockResolvedValue(changed);
    const onSession = vi.fn();
    render(<RequirementCard session={session()} onSession={onSession} />);
    open("Rules it must respect");
    typeInto(/Rules it must respect/, "never touch the network");
    fireEvent.click(screen.getByRole("button", { name: "Save change" }));
    await waitFor(() => expect(onSession).toHaveBeenCalledWith(changed));
    expect(change).toHaveBeenCalledWith("s1", "constraints", "never touch the network");
    expect(screen.queryByRole("textbox")).toBeNull();
  });

  it("shows the words of a refusal and keeps the box open with what was typed", async () => {
    const words = "That change would leave the goal unanswered: it needs at least 10 characters.";
    vi.spyOn(api, "changeRequirement").mockRejectedValue(new Error(words));
    const onSession = vi.fn();
    render(<RequirementCard session={session()} onSession={onSession} />);
    open("Goal");
    typeInto(/Goal/, "too short");
    fireEvent.click(screen.getByRole("button", { name: "Save change" }));
    await screen.findByText(words);
    expect(screen.getByRole("alert")).toBeTruthy();
    expect((screen.getByRole("textbox", { name: /Goal/ }) as HTMLTextAreaElement).value).toBe("too short");
    expect((screen.getByRole("button", { name: "Save change" }) as HTMLButtonElement).disabled).toBe(false); // not stuck busy: it can be fixed and sent again
    expect(onSession).not.toHaveBeenCalled();
  });

  it("clears an old refusal when the person cancels", async () => {
    vi.spyOn(api, "changeRequirement").mockRejectedValue(new Error("No."));
    render(<RequirementCard session={session()} onSession={vi.fn()} />);
    open("Goal");
    typeInto(/Goal/, "too short");
    fireEvent.click(screen.getByRole("button", { name: "Save change" }));
    await screen.findByText("No.");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    open("Goal");
    expect(screen.queryByText("No.")).toBeNull();
  });

  it("can only save a text that says something and is not what is already there", () => {
    render(<RequirementCard session={session()} onSession={vi.fn()} />);
    open("Goal");
    const save = () => screen.getByRole("button", { name: "Save change" }) as HTMLButtonElement;
    expect(save().disabled).toBe(true); // nothing has been changed yet
    typeInto(/Goal/, "   ");
    expect(save().disabled).toBe(true);
    typeInto(/Goal/, "Find the same function written twice");
    expect(save().disabled).toBe(false);
  });

  it("allows one box at a time: the other Change buttons wait until this one is saved or cancelled", () => {
    render(<RequirementCard session={session()} onSession={vi.fn()} />);
    open("Rules it must respect");
    typeInto(/Rules it must respect/, "half a thought");
    for (const label of ["Goal", "What it receives", "What it produces", "How we will know it works", "When something goes wrong"]) {
      expect((screen.getByRole("button", { name: `Change ${label}` }) as HTMLButtonElement).disabled).toBe(true);
    }
    expect((screen.getByRole("textbox") as HTMLTextAreaElement).value).toBe("half a thought"); // nothing typed was lost to another box opening
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect((screen.getByRole("button", { name: "Change Goal" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("holds Approve and build back while a box is open, says why, and approves when the box is closed", async () => {
    const approve = vi.spyOn(api, "approve").mockResolvedValue(session({ status: "working" }));
    const onSession = vi.fn();
    render(<RequirementCard session={session()} onSession={onSession} />);
    const approveButton = () => screen.getByRole("button", { name: "Approve and build" }) as HTMLButtonElement;
    expect(approveButton().disabled).toBe(false);
    expect(screen.queryByText("Save or cancel your change before you approve.")).toBeNull();
    open("Goal");
    expect(approveButton().disabled).toBe(true);
    expect(screen.getByText("Save or cancel your change before you approve.")).toBeTruthy();
    fireEvent.click(approveButton());
    expect(approve).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(approveButton().disabled).toBe(false);
    fireEvent.click(approveButton());
    await waitFor(() => expect(onSession).toHaveBeenCalled());
    expect(approve).toHaveBeenCalledWith("s1");
  });

  it("says Changed by you for the items the person changed, and only for those", () => {
    render(<RequirementCard session={session({ edited: ["constraints"] })} onSession={vi.fn()} />);
    const badges = screen.getAllByText("Changed by you");
    expect(badges).toHaveLength(1);
    const row = badges[0].closest("div.grid") as HTMLElement;
    expect(within(row).getByText("Rules it must respect")).toBeTruthy();
    expect(within(row).getByText("Your words")).toBeTruthy(); // the words behind a changed item are what the person typed (the server stores them as the quote)
  });

  it("says nothing about changes when the server does not say which items were changed", () => {
    const { edited: _gone, ...older } = session();
    render(<RequirementCard session={older as BuildSession} onSession={vi.fn()} />);
    expect(screen.queryByText("Changed by you")).toBeNull();
  });
});

// Slice CN (docs/superpowers/specs/2026-12-21-cleanup-after-cm-design.md, "Contract"): the Change box as a keyboard user meets it (focus goes back, Escape, read-only while it saves), a 409 on Save, a multi-line
// "Your words", and a text over the 5,000-character limit. A test whose name starts with "control:" passes on the code as it was before the slice: it pins a behaviour the slice must not break.

const MOVED_ON = "This session just moved on. Reload it.";

function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

const changeButton = (label: string) => screen.getByRole("button", { name: `Change ${label}` }) as HTMLButtonElement;
const expectFocusOnChangeButton = (label: string) => waitFor(() => expect(document.activeElement).toBe(changeButton(label)));
const pressEscape = (el: Element) => fireEvent.keyDown(el, { key: "Escape", code: "Escape" });
const clickSave = () => fireEvent.click(screen.getByRole("button", { name: /Save change/ }));
const saveButton = () => screen.getByRole("button", { name: /Save change/ }) as HTMLButtonElement;
const box = () => screen.getByRole("textbox") as HTMLTextAreaElement;

describe("RequirementCard: focus goes back to the Change button when the box closes", () => {
  it("after Save change worked, the focus is on that item's Change button", async () => {
    const changed = session({ edited: ["constraints"], spec: { ...spec, constraints: ["never touch the network"], quotes: { ...spec.quotes, constraints: "never touch the network" } } });
    vi.spyOn(api, "changeRequirement").mockResolvedValue(changed);
    const onSession = vi.fn();
    render(<RequirementCard session={session()} onSession={onSession} />);
    open("Rules it must respect");
    typeInto(/Rules it must respect/, "never touch the network");
    clickSave();
    await waitFor(() => expect(onSession).toHaveBeenCalledWith(changed));
    await waitFor(() => expect(screen.queryByRole("textbox")).toBeNull());
    await expectFocusOnChangeButton("Rules it must respect");
  });

  it("after Cancel, the focus is on that item's Change button", async () => {
    render(<RequirementCard session={session()} onSession={vi.fn()} />);
    open("How we will know it works");
    typeInto(/How we will know it works/, "half a thought");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("textbox")).toBeNull();
    await expectFocusOnChangeButton("How we will know it works");
  });

  it("after Escape, the focus is on that item's Change button", async () => {
    render(<RequirementCard session={session()} onSession={vi.fn()} />);
    open("What it produces");
    pressEscape(box());
    await expectFocusOnChangeButton("What it produces");
  });
});

describe("RequirementCard: Escape and the box while it saves", () => {
  it("Escape in the open box closes it, changes nothing and asks the server nothing", () => {
    const change = vi.spyOn(api, "changeRequirement");
    const onSession = vi.fn();
    render(<RequirementCard session={session()} onSession={onSession} />);
    open("Rules it must respect");
    typeInto(/Rules it must respect/, "something else");
    pressEscape(box());
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.getByText("never edit files")).toBeTruthy(); // the requirement is as it was
    expect(change).not.toHaveBeenCalled();
    expect(onSession).not.toHaveBeenCalled();
    open("Rules it must respect"); // and opening it again starts from the requirement, not from what was typed
    expect(box().value).toBe("never edit files\nalways ask first");
  });

  it("only Escape closes the box: any other key typed in it leaves the box open with its text (review of slice CN, A, Important 2)", () => {
    const onSession = vi.fn();
    render(<RequirementCard session={session()} onSession={onSession} />);
    open("Rules it must respect");
    typeInto(/Rules it must respect/, "something else");
    for (const key of ["a", "Enter", "Tab", "ArrowDown", " "]) fireEvent.keyDown(box(), { key, code: key });
    expect(screen.queryByRole("textbox")).not.toBeNull(); // the first letter a person types must never throw their text away
    expect(box().value).toBe("something else");
    expect(onSession).not.toHaveBeenCalled();
  });

  it("the textarea is read-only while a save is in flight, and is editable again when the server refuses", async () => {
    const d = deferred<BuildSession>();
    vi.spyOn(api, "changeRequirement").mockReturnValue(d.promise);
    render(<RequirementCard session={session()} onSession={vi.fn()} />);
    open("Goal");
    expect(box().readOnly).toBe(false);
    typeInto(/Goal/, "Find the same function written twice");
    clickSave();
    expect(box().readOnly).toBe(true);
    d.reject(new Error("No."));
    await screen.findByText("No.");
    expect(box().readOnly).toBe(false); // the box is still open with the typing, and it can be fixed and sent again
    expect(box().value).toBe("Find the same function written twice");
  });

  it("control: Escape does not close the box while a save is in flight", async () => {
    const d = deferred<BuildSession>();
    const changed = session({ edited: ["goal"] });
    vi.spyOn(api, "changeRequirement").mockReturnValue(d.promise);
    const onSession = vi.fn();
    render(<RequirementCard session={session()} onSession={onSession} />);
    open("Goal");
    typeInto(/Goal/, "Find the same function written twice");
    clickSave();
    pressEscape(box());
    expect(screen.queryByRole("textbox")).not.toBeNull();
    expect(box().value).toBe("Find the same function written twice");
    d.resolve(changed); // let the save finish, so nothing is left hanging
    await waitFor(() => expect(onSession).toHaveBeenCalledWith(changed));
  });

  it("control: Save change is disabled while the save is in flight, so one change cannot be sent twice", async () => {
    const d = deferred<BuildSession>();
    const change = vi.spyOn(api, "changeRequirement").mockReturnValue(d.promise);
    const onSession = vi.fn();
    render(<RequirementCard session={session()} onSession={onSession} />);
    open("Goal");
    typeInto(/Goal/, "Find the same function written twice");
    clickSave();
    expect(saveButton().disabled).toBe(true);
    clickSave();
    expect(change).toHaveBeenCalledTimes(1);
    d.resolve(session({ edited: ["goal"] }));
    await waitFor(() => expect(onSession).toHaveBeenCalled());
  });

  it("control: every Change button is disabled while Approve and build is busy", () => {
    const approve = vi.spyOn(api, "approve").mockReturnValue(new Promise<BuildSession>(() => {}));
    render(<RequirementCard session={session()} onSession={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Approve and build" }));
    expect(approve).toHaveBeenCalledWith("s1");
    const buttons = screen.getAllByRole("button", { name: /^Change / }) as HTMLButtonElement[];
    expect(buttons).toHaveLength(6);
    for (const b of buttons) expect(b.disabled).toBe(true);
  });
});

describe("RequirementCard: a save refused because the session moved on", () => {
  it("a 409 loads the session as it is now and hands it to the page", async () => {
    const moved = session({ id: "s77", status: "working" });
    const change = vi.spyOn(api, "changeRequirement").mockRejectedValue(new ApiError(409, MOVED_ON));
    const build = vi.spyOn(api, "build").mockResolvedValue(moved);
    const onSession = vi.fn();
    render(<RequirementCard session={session({ id: "s77" })} onSession={onSession} />);
    open("Goal");
    typeInto(/Goal/, "Find the same function written twice");
    clickSave();
    await waitFor(() => expect(onSession).toHaveBeenCalledWith(moved));
    expect(change).toHaveBeenCalledWith("s77", "goal", "Find the same function written twice");
    expect(build).toHaveBeenCalledTimes(1);
    expect(build).toHaveBeenCalledWith("s77"); // the session's own id
    expect(onSession).toHaveBeenCalledTimes(1);
  });

  it("when loading the session fails too, the box stays open with what was typed and the 409 sentence", async () => {
    vi.spyOn(api, "changeRequirement").mockRejectedValue(new ApiError(409, MOVED_ON));
    const build = vi.spyOn(api, "build").mockRejectedValue(new Error("Could not reach the server."));
    const onSession = vi.fn();
    render(<RequirementCard session={session()} onSession={onSession} />);
    open("Goal");
    typeInto(/Goal/, "Find the same function written twice");
    clickSave();
    await waitFor(() => expect(build).toHaveBeenCalledWith("s1"));
    await screen.findByText(MOVED_ON);
    expect(box().value).toBe("Find the same function written twice");
    expect(saveButton().disabled).toBe(false); // not stuck busy
    expect(onSession).not.toHaveBeenCalled();
  });

  it("a 409 after which the session still waits for approval is about something else (the saved requirement cannot be read): the box and the sentence stay, nothing is handed over", async () => {
    const sentence = "The saved requirement cannot be read, so it cannot be changed. Start over."; // the server also answers 409 for this, and the session is then still awaiting approval
    vi.spyOn(api, "changeRequirement").mockRejectedValue(new ApiError(409, sentence));
    const build = vi.spyOn(api, "build").mockResolvedValue(session());
    const onSession = vi.fn();
    render(<RequirementCard session={session()} onSession={onSession} />);
    open("Goal");
    typeInto(/Goal/, "Find the same function written twice");
    clickSave();
    await screen.findByText(sentence);
    expect(build).toHaveBeenCalledTimes(1);
    expect(box().value).toBe("Find the same function written twice"); // what was typed is not thrown away without a word
    expect(onSession).not.toHaveBeenCalled();
  });

  const otherFailures: [string, Error][] = [
    ["404 (the session is gone)", new ApiError(404, "That session was not found.")],
    ["plain error (no status)", new Error("Something broke.")],
  ];
  it.each(otherFailures)("control: a %s keeps the box open with the sentence and does not load the session", async (_name, failure) => {
    vi.spyOn(api, "changeRequirement").mockRejectedValue(failure);
    const build = vi.spyOn(api, "build").mockResolvedValue(session());
    const onSession = vi.fn();
    render(<RequirementCard session={session()} onSession={onSession} />);
    open("Goal");
    typeInto(/Goal/, "Find the same function written twice");
    clickSave();
    await screen.findByText(failure.message);
    expect(screen.getByRole("alert")).toBeTruthy();
    expect(box().value).toBe("Find the same function written twice");
    expect(build).not.toHaveBeenCalled();
    expect(onSession).not.toHaveBeenCalled();
  });
});

describe("RequirementCard: a multi-line 'Your words' keeps its line break", () => {
  it("the element that holds the quote has whitespace-pre-line, and both lines are there", () => {
    const quote = "It must never edit files.\nIt must always ask first.";
    render(<RequirementCard session={session({ spec: { ...spec, quotes: { ...spec.quotes, constraints: quote } } })} onSession={vi.fn()} />);
    const holder = screen.getByText(/It must never edit files\./);
    expect(holder.textContent).toContain(quote); // the stored line break is in the text
    expect(document.body.textContent ?? "").toContain("It must always ask first.");
    expect(holder.className).toContain("whitespace-pre-line"); // and it is shown, not collapsed into one line
  });
});

describe("RequirementCard: a text over the 5,000-character limit", () => {
  const LIMIT_LINE = (n: string) => `This text has ${n} characters; the limit is 5,000.`;
  const tooLong = /This text has .* characters; the limit is 5,000\./;

  // Slice CO (item F4): the box has maxLength, so a browser never lets a person TYPE or PASTE a text past 5,000 characters. The only way a person meets a text over the limit is a box that OPENS over it
  // (an item the model read at length: "prefilled"). These tests start from such an item, and a person's own edit is one a browser allows: a replacement or a deletion, never an addition.
  const longGoal = (n: number) => session({ spec: { ...spec, goal: "x".repeat(n) } });
  const replaceFirstCharacter = (label: RegExp) => typeInto(label, "z" + box().value.slice(1)); // a different text of the same length: still over the limit, and no longer the item's own text

  it("a prefilled text of 5,001 characters keeps Save change off and says how many characters it has", () => {
    const change = vi.spyOn(api, "changeRequirement");
    render(<RequirementCard session={longGoal(5001)} onSession={vi.fn()} />);
    open("Goal");
    expect(box().value).toHaveLength(5001);
    expect(screen.getByText(LIMIT_LINE("5,001"))).toBeTruthy();
    expect(saveButton().disabled).toBe(true);
    replaceFirstCharacter(/Goal/); // now it is different from the item, so only the limit can keep Save off
    expect(box().value).toHaveLength(5001);
    expect(screen.getByText(LIMIT_LINE("5,001"))).toBeTruthy();
    expect(saveButton().disabled).toBe(true);
    clickSave();
    expect(change).not.toHaveBeenCalled();
  });

  it("the line of a prefilled over-limit text counts the real length, with a thousands separator", () => {
    render(<RequirementCard session={longGoal(12345)} onSession={vi.fn()} />);
    open("Goal");
    expect(box().value).toHaveLength(12345);
    expect(screen.getByText(LIMIT_LINE("12,345"))).toBeTruthy();
    expect(saveButton().disabled).toBe(true);
    replaceFirstCharacter(/Goal/);
    expect(screen.getByText(LIMIT_LINE("12,345"))).toBeTruthy();
    expect(saveButton().disabled).toBe(true);
  });

  it("a prefilled item that is already over the limit (a long model reading) says so when its box opens", () => {
    const half = "a".repeat(2500);
    const longSpec: RequirementSpec = { ...spec, constraints: [half, half.replace(/a/g, "b")] }; // two entries: 2,500 + a line break + 2,500 = 5,001
    render(<RequirementCard session={session({ spec: longSpec })} onSession={vi.fn()} />);
    expect(screen.queryByText(tooLong)).toBeNull(); // nothing is said before a box is open
    open("Rules it must respect");
    expect(box().value).toHaveLength(5001);
    expect(screen.getByText(LIMIT_LINE("5,001"))).toBeTruthy();
    expect(saveButton().disabled).toBe(true);
    replaceFirstCharacter(/Rules it must respect/); // still over, and now it is different: the limit alone keeps Save off
    expect(screen.getByText(LIMIT_LINE("5,001"))).toBeTruthy();
    expect(saveButton().disabled).toBe(true);
  });

  it("the card's own check does not rely on the browser's maxLength: a text of 5,002 characters put in the box by a program still says so and keeps Save off", () => {
    // A browser would cut this text at 5,000 before the card saw it, so no person gets here by typing. The card judges the length itself anyway (maxLength is only the first guard).
    render(<RequirementCard session={session()} onSession={vi.fn()} />);
    open("Goal");
    typeInto(/Goal/, "x".repeat(5002));
    expect(screen.getByText(LIMIT_LINE("5,002"))).toBeTruthy();
    expect(saveButton().disabled).toBe(true);
  });

  it("cutting a prefilled over-limit text down to exactly 5,000 characters turns Save change on and takes the line away", () => {
    render(<RequirementCard session={longGoal(5001)} onSession={vi.fn()} />);
    open("Goal");
    expect(saveButton().disabled).toBe(true);
    typeInto(/Goal/, "x".repeat(5000)); // a person deleting one character: a change a browser allows
    expect(saveButton().disabled).toBe(false);
    expect(screen.queryByText(tooLong)).toBeNull();
  });

  it("control: a text of exactly 5,000 characters can be saved and no line is shown", async () => {
    const text = "x".repeat(5000);
    const changed = session({ edited: ["goal"] });
    const change = vi.spyOn(api, "changeRequirement").mockResolvedValue(changed);
    const onSession = vi.fn();
    render(<RequirementCard session={session()} onSession={onSession} />);
    open("Goal");
    typeInto(/Goal/, text);
    expect(saveButton().disabled).toBe(false);
    expect(screen.queryByText(tooLong)).toBeNull();
    clickSave();
    await waitFor(() => expect(onSession).toHaveBeenCalledWith(changed));
    expect(change).toHaveBeenCalledWith("s1", "goal", text);
  });

  it("control: a short text shows no limit line", () => {
    render(<RequirementCard session={session()} onSession={vi.fn()} />);
    open("Goal");
    typeInto(/Goal/, "Find the same function written twice");
    expect(screen.queryByText(tooLong)).toBeNull();
  });

  // The box's own limit: a paste is cut by the browser at maxLength. jsdom cuts nothing for a programmatic change and this project has no user-event library, so the attribute is what is pinned here.
  it("a long paste is cut at 5,000 characters by the box itself: its maxLength is 5,000, also when it opened over the limit", () => {
    render(<RequirementCard session={longGoal(5001)} onSession={vi.fn()} />);
    open("Goal");
    expect(CHANGE_MAX).toBe(5000);
    expect(box().getAttribute("maxlength")).toBe("5000");
    expect(box().maxLength).toBe(CHANGE_MAX);
    replaceFirstCharacter(/Goal/);
    expect(box().maxLength).toBe(CHANGE_MAX); // typing does not loosen it
  });

  describe("aria-describedby of the box", () => {
    const described = () => {
      const ids = (box().getAttribute("aria-describedby") ?? "").split(/\s+/).filter(Boolean);
      return ids.map((id) => ({ id, el: document.getElementById(id) }));
    };

    it("over the limit it points at the hint and at the over-limit line, and each of those is on the page", () => {
      render(<RequirementCard session={longGoal(5001)} onSession={vi.fn()} />);
      open("Goal");
      const targets = described();
      for (const t of targets) expect(t.el, `no element has the id ${t.id}`).not.toBeNull(); // no dangling id
      const texts = targets.map((t) => t.el?.textContent ?? "");
      expect(texts).toContain(CHANGE_HINT.goal); // the hint stays described
      expect(texts).toContain(LIMIT_LINE("5,001")); // and so does the line that says the text is too long (a box that only points at the hint fails here)
    });

    it("the over-limit line it points at follows the count as it changes", () => {
      render(<RequirementCard session={longGoal(12345)} onSession={vi.fn()} />);
      open("Goal");
      expect(described().map((t) => t.el?.textContent ?? "")).toContain(LIMIT_LINE("12,345"));
    });

    it("under the limit it points at the hint only, and never at an id that is not there", () => {
      render(<RequirementCard session={longGoal(5001)} onSession={vi.fn()} />);
      open("Goal");
      typeInto(/Goal/, "x".repeat(5000)); // cut under the limit: the line is gone
      expect(screen.queryByText(tooLong)).toBeNull();
      const targets = described();
      expect(targets.length).toBeGreaterThan(0);
      for (const t of targets) expect(t.el, `no element has the id ${t.id}`).not.toBeNull();
      expect(targets.map((t) => t.el?.textContent ?? "")).toEqual([CHANGE_HINT.goal]);
    });

    it("control: a short text points at the hint only", () => {
      render(<RequirementCard session={session()} onSession={vi.fn()} />);
      open("Goal");
      expect(described().map((t) => t.el?.textContent ?? "")).toEqual([CHANGE_HINT.goal]);
    });
  });
});

// ---- Slice CO (docs/superpowers/specs/2026-12-21-cleanup-after-cn-design.md, items F1 to F3) ----

describe("RequirementCard: a change that was not saved because the build had already started (onLost, F1)", () => {
  const TYPED = "a table of pairs\nwith the file and line of each  "; // a line break and trailing spaces: what is handed over is exactly what was typed, not tidied
  type Lost = { label: string; text: string };

  it("calls onLost once with the item's label and the exact typed text, and does it before it hands the session over", async () => {
    const moved = session({ status: "working" });
    const change = vi.spyOn(api, "changeRequirement").mockRejectedValue(new ApiError(409, MOVED_ON));
    vi.spyOn(api, "build").mockResolvedValue(moved);
    const calls: string[] = [];
    const onLost = vi.fn((_lost: Lost) => {
      calls.push("onLost");
    });
    const onSession = vi.fn((_s: BuildSession) => {
      calls.push("onSession");
    });
    render(<RequirementCard session={session()} onSession={onSession} onLost={onLost} />);
    open("What it produces");
    typeInto(/What it produces/, TYPED);
    clickSave();
    await waitFor(() => expect(onSession).toHaveBeenCalledWith(moved));
    expect(change).toHaveBeenCalledWith("s1", "outputs", TYPED);
    expect(onLost).toHaveBeenCalledTimes(1);
    expect(onLost).toHaveBeenCalledWith({ label: "What it produces", text: TYPED });
    expect(calls).toEqual(["onLost", "onSession"]); // the page must hold the notice before it swaps the cards, or the text is gone for a moment
  });

  it("gives the label of whichever item was open, not a fixed one", async () => {
    vi.spyOn(api, "changeRequirement").mockRejectedValue(new ApiError(409, MOVED_ON));
    vi.spyOn(api, "build").mockResolvedValue(session({ status: "working" }));
    const onLost = vi.fn((_lost: Lost) => {});
    const onSession = vi.fn();
    render(<RequirementCard session={session()} onSession={onSession} onLost={onLost} />);
    open("When something goes wrong");
    typeInto(/When something goes wrong/, "tell me which file broke");
    clickSave();
    await waitFor(() => expect(onSession).toHaveBeenCalled());
    expect(onLost).toHaveBeenCalledTimes(1);
    expect(onLost).toHaveBeenCalledWith({ label: "When something goes wrong", text: "tell me which file broke" });
  });

  it("is not called when the 409 left the session waiting for approval: the box stays open with its sentence", async () => {
    const sentence = "The saved requirement cannot be read, so it cannot be changed. Start over.";
    vi.spyOn(api, "changeRequirement").mockRejectedValue(new ApiError(409, sentence));
    vi.spyOn(api, "build").mockResolvedValue(session());
    const onLost = vi.fn((_lost: Lost) => {});
    const onSession = vi.fn();
    render(<RequirementCard session={session()} onSession={onSession} onLost={onLost} />);
    open("Goal");
    typeInto(/Goal/, "Find the same function written twice");
    clickSave();
    await screen.findByText(sentence);
    expect(box().value).toBe("Find the same function written twice");
    expect(onLost).not.toHaveBeenCalled();
    expect(onSession).not.toHaveBeenCalled();
  });

  it("is not called when the 409 is followed by a session that cannot be loaded: the box stays open", async () => {
    vi.spyOn(api, "changeRequirement").mockRejectedValue(new ApiError(409, MOVED_ON));
    const build = vi.spyOn(api, "build").mockRejectedValue(new Error("Could not reach the server."));
    const onLost = vi.fn((_lost: Lost) => {});
    const onSession = vi.fn();
    render(<RequirementCard session={session()} onSession={onSession} onLost={onLost} />);
    open("Goal");
    typeInto(/Goal/, "Find the same function written twice");
    clickSave();
    await screen.findByText(MOVED_ON);
    expect(build).toHaveBeenCalledTimes(1);
    expect(onLost).not.toHaveBeenCalled();
    expect(onSession).not.toHaveBeenCalled();
  });

  const otherRefusals: [string, Error][] = [
    ["400 (the server refused the text)", new ApiError(400, "That change would leave the goal unanswered.")],
    ["404 (the session is gone)", new ApiError(404, "That session was not found.")],
    ["500 (the server broke)", new ApiError(500, "The server could not do that.")],
    ["plain error (no status)", new Error("Something broke.")],
  ];
  it.each(otherRefusals)("is not called for a %s: only a 409 means the build had already started", async (_name, failure) => {
    vi.spyOn(api, "changeRequirement").mockRejectedValue(failure);
    const build = vi.spyOn(api, "build").mockResolvedValue(session({ status: "working" }));
    const onLost = vi.fn((_lost: Lost) => {});
    const onSession = vi.fn();
    render(<RequirementCard session={session()} onSession={onSession} onLost={onLost} />);
    open("Goal");
    typeInto(/Goal/, "Find the same function written twice");
    clickSave();
    await screen.findByText(failure.message);
    expect(build).not.toHaveBeenCalled();
    expect(onLost).not.toHaveBeenCalled();
    expect(onSession).not.toHaveBeenCalled();
  });

  it("is not called when the change was saved", async () => {
    const changed = session({ edited: ["goal"] });
    vi.spyOn(api, "changeRequirement").mockResolvedValue(changed);
    const onLost = vi.fn((_lost: Lost) => {});
    const onSession = vi.fn();
    render(<RequirementCard session={session()} onSession={onSession} onLost={onLost} />);
    open("Goal");
    typeInto(/Goal/, "Find the same function written twice");
    clickSave();
    await waitFor(() => expect(onSession).toHaveBeenCalledWith(changed));
    expect(onLost).not.toHaveBeenCalled();
  });

  it("is not called when the person only cancels", () => {
    const onLost = vi.fn((_lost: Lost) => {});
    render(<RequirementCard session={session()} onSession={vi.fn()} onLost={onLost} />);
    open("Goal");
    typeInto(/Goal/, "half a thought");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onLost).not.toHaveBeenCalled();
  });
});

describe("RequirementCard: the focus goes back to the Change button only if the person did not move it (F2)", () => {
  const outside = () => screen.getByRole("button", { name: "Outside" }) as HTMLButtonElement;
  const renderBeside = (onSession = vi.fn()) =>
    render(
      <>
        <RequirementCard session={session()} onSession={onSession} />
        <button type="button">Outside</button>
      </>,
    );
  const settle = () => new Promise((resolve) => setTimeout(resolve, 30)); // a late focus (a timer, a frame) would land in this time

  it("a focus moved outside the card during a save that worked stays where the person put it", async () => {
    const d = deferred<BuildSession>();
    vi.spyOn(api, "changeRequirement").mockReturnValue(d.promise);
    const onSession = vi.fn();
    renderBeside(onSession);
    open("Goal");
    typeInto(/Goal/, "Find the same function written twice");
    clickSave();
    outside().focus(); // the person went on to something else while the save was running
    expect(document.activeElement).toBe(outside());
    d.resolve(session({ edited: ["goal"] }));
    await waitFor(() => expect(onSession).toHaveBeenCalled());
    await waitFor(() => expect(screen.queryByRole("textbox")).toBeNull());
    await settle();
    expect(document.activeElement).toBe(outside());
  });

  it("a focus moved outside the card during a save that found the build already started stays where the person put it", async () => {
    const d = deferred<BuildSession>();
    vi.spyOn(api, "changeRequirement").mockReturnValue(d.promise);
    vi.spyOn(api, "build").mockResolvedValue(session({ status: "working" }));
    const onSession = vi.fn();
    renderBeside(onSession);
    open("Goal");
    typeInto(/Goal/, "Find the same function written twice");
    clickSave();
    outside().focus();
    d.reject(new ApiError(409, MOVED_ON));
    await waitFor(() => expect(onSession).toHaveBeenCalled());
    await waitFor(() => expect(screen.queryByRole("textbox")).toBeNull());
    await settle();
    expect(document.activeElement).toBe(outside());
  });

  it("a focus outside the card stays there when the box is cancelled", async () => {
    renderBeside();
    open("Goal");
    outside().focus();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("textbox")).toBeNull();
    await settle();
    expect(document.activeElement).toBe(outside());
  });

  it("a focus outside the card stays there when Escape closes the box", async () => {
    renderBeside();
    open("Goal");
    outside().focus();
    pressEscape(box());
    expect(screen.queryByRole("textbox")).toBeNull();
    await settle();
    expect(document.activeElement).toBe(outside());
  });

  it("a focus that is nowhere (the page body) goes back to the Change button when the save has worked", async () => {
    const d = deferred<BuildSession>();
    vi.spyOn(api, "changeRequirement").mockReturnValue(d.promise);
    const onSession = vi.fn();
    renderBeside(onSession);
    open("Goal");
    typeInto(/Goal/, "Find the same function written twice");
    clickSave();
    (document.activeElement as HTMLElement).blur(); // the focus is now nowhere
    expect(document.activeElement).toBe(document.body);
    d.resolve(session({ edited: ["goal"] }));
    await waitFor(() => expect(onSession).toHaveBeenCalled());
    await expectFocusOnChangeButton("Goal");
  });

  it("a focus on another part of the card (the Start over link) still goes back to the Change button: it is inside the card", async () => {
    const d = deferred<BuildSession>();
    vi.spyOn(api, "changeRequirement").mockReturnValue(d.promise);
    const onSession = vi.fn();
    renderBeside(onSession);
    open("Goal");
    typeInto(/Goal/, "Find the same function written twice");
    clickSave();
    const startOver = screen.getByRole("link", { name: "Start over" }) as HTMLElement;
    startOver.focus();
    expect(document.activeElement).toBe(startOver);
    d.resolve(session({ edited: ["goal"] }));
    await waitFor(() => expect(onSession).toHaveBeenCalled());
    await expectFocusOnChangeButton("Goal");
  });

  it("a focus on the Cancel button that closes the box goes back to the Change button", async () => {
    renderBeside();
    open("Goal");
    const cancelButton = screen.getByRole("button", { name: "Cancel" });
    cancelButton.focus();
    expect(document.activeElement).toBe(cancelButton);
    fireEvent.click(cancelButton);
    await expectFocusOnChangeButton("Goal");
  });

  it("skipping the focus once does not spoil the next close: the next time the focus is nowhere or inside, it goes back", async () => {
    renderBeside();
    open("Goal");
    outside().focus();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await settle();
    expect(document.activeElement).toBe(outside()); // the person's own choice, left alone
    open("What it produces"); // another box, another close, with the focus in the box this time
    pressEscape(box());
    await expectFocusOnChangeButton("What it produces");
  });
});

describe("RequirementCard: Escape from the buttons, and during an input-method composition (F3)", () => {
  const typeSomethingElse = () => {
    open("Rules it must respect");
    typeInto(/Rules it must respect/, "something else");
  };

  it("Escape pressed while the focus is on Save change cancels the box, saves nothing, and the focus goes to the Change button", async () => {
    const change = vi.spyOn(api, "changeRequirement");
    const onSession = vi.fn();
    render(<RequirementCard session={session()} onSession={onSession} />);
    typeSomethingElse();
    saveButton().focus();
    expect(document.activeElement).toBe(saveButton());
    pressEscape(document.activeElement as Element);
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.getByText("never edit files")).toBeTruthy(); // the requirement is as it was
    expect(change).not.toHaveBeenCalled();
    expect(onSession).not.toHaveBeenCalled();
    await expectFocusOnChangeButton("Rules it must respect");
  });

  it("Escape pressed while the focus is on Cancel cancels the box, saves nothing, and the focus goes to the Change button", async () => {
    const change = vi.spyOn(api, "changeRequirement");
    const onSession = vi.fn();
    render(<RequirementCard session={session()} onSession={onSession} />);
    typeSomethingElse();
    const cancelButton = screen.getByRole("button", { name: "Cancel" });
    cancelButton.focus();
    expect(document.activeElement).toBe(cancelButton);
    pressEscape(document.activeElement as Element);
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(change).not.toHaveBeenCalled();
    expect(onSession).not.toHaveBeenCalled();
    await expectFocusOnChangeButton("Rules it must respect");
    open("Rules it must respect"); // and opening it again starts from the requirement, not from what was typed
    expect(box().value).toBe("never edit files\nalways ask first");
  });

  it("Escape on a button of the box does nothing while a save is in flight", async () => {
    const d = deferred<BuildSession>();
    const changed = session({ edited: ["goal"] });
    vi.spyOn(api, "changeRequirement").mockReturnValue(d.promise);
    const onSession = vi.fn();
    render(<RequirementCard session={session()} onSession={onSession} />);
    open("Goal");
    typeInto(/Goal/, "Find the same function written twice");
    clickSave();
    pressEscape(saveButton());
    pressEscape(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("textbox")).not.toBeNull();
    expect(box().value).toBe("Find the same function written twice");
    expect(onSession).not.toHaveBeenCalled();
    d.resolve(changed); // let the save finish, so nothing is left hanging
    await waitFor(() => expect(onSession).toHaveBeenCalledWith(changed));
  });

  it("Escape pressed outside the open item's block (the Start over link, another item's Change button, the page) leaves the box open with its text", () => {
    const onSession = vi.fn();
    render(<RequirementCard session={session()} onSession={onSession} />);
    typeSomethingElse();
    pressEscape(screen.getByRole("link", { name: "Start over" }));
    pressEscape(changeButton("Goal"));
    pressEscape(screen.getByRole("button", { name: "Approve and build" }));
    pressEscape(document.body);
    expect(screen.queryByRole("textbox")).not.toBeNull(); // a person's typing is not thrown away by an Escape that was meant for something else
    expect(box().value).toBe("something else");
    expect(onSession).not.toHaveBeenCalled();
  });

  it("harness check: the keydown events of these tests really carry isComposing and key code 229", () => {
    render(<RequirementCard session={session()} onSession={vi.fn()} />);
    open("Goal");
    const field = box(); // kept in a variable: a card that closes the box on the first event would have removed it before the second
    const seen: { composing: boolean; code: number }[] = [];
    field.addEventListener("keydown", (e) => seen.push({ composing: e.isComposing, code: e.keyCode }));
    fireEvent.keyDown(field, { key: "Escape", isComposing: true });
    fireEvent.keyDown(field, { key: "Escape", keyCode: 229 });
    expect(seen).toEqual([
      { composing: true, code: 0 },
      { composing: false, code: 229 },
    ]);
  });

  it("Escape during an IME composition (isComposing) does not close the box: that Escape belongs to the input method", () => {
    const change = vi.spyOn(api, "changeRequirement");
    const onSession = vi.fn();
    render(<RequirementCard session={session()} onSession={onSession} />);
    typeSomethingElse();
    fireEvent.keyDown(box(), { key: "Escape", code: "Escape", isComposing: true });
    expect(screen.queryByRole("textbox")).not.toBeNull();
    expect(box().value).toBe("something else"); // what was typed is still there
    expect(change).not.toHaveBeenCalled();
    expect(onSession).not.toHaveBeenCalled();
  });

  it("Escape with key code 229 (what a browser sends for a key the input method took) does not close the box", () => {
    render(<RequirementCard session={session()} onSession={vi.fn()} />);
    typeSomethingElse();
    fireEvent.keyDown(box(), { key: "Escape", keyCode: 229 });
    expect(screen.queryByRole("textbox")).not.toBeNull();
    expect(box().value).toBe("something else");
  });

  it("a normal Escape (key code 27, not composing) still closes the box, also after an Escape that the input method took", () => {
    render(<RequirementCard session={session()} onSession={vi.fn()} />);
    typeSomethingElse();
    fireEvent.keyDown(box(), { key: "Escape", code: "Escape", isComposing: true });
    expect(screen.queryByRole("textbox")).not.toBeNull();
    fireEvent.keyDown(box(), { key: "Escape", code: "Escape", keyCode: 27, isComposing: false });
    expect(screen.queryByRole("textbox")).toBeNull();
  });
});
