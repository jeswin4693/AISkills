import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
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
