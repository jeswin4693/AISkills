import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { LostChangeNotice } from "./LostChangeNotice";

// Slice CO (docs/superpowers/specs/2026-12-21-cleanup-after-cn-design.md, item F1): a person typed a change, the build was started in another tab, so "Save change" answered 409 and the item was NOT
// changed. The page shows this notice above the cards and keeps the typed text in it, so it is not lost without a word. The component only shows what it is given: the page owns the state.
// The text is the person's own and may hold anything: it is shown as text, never read as markup.

afterEach(() => {
  vi.restoreAllMocks();
});

const lost = (over: Partial<{ label: string; text: string }> = {}) => ({ label: "What it produces", text: "a list of duplicate pairs", ...over });

describe("LostChangeNotice", () => {
  it("says the change was not saved", () => {
    render(<LostChangeNotice lost={lost()} onDismiss={vi.fn()} />);
    expect(screen.getByText("Your change was not saved")).toBeTruthy();
  });

  it("names the item, and says the typed text is kept so it can be copied", () => {
    render(<LostChangeNotice lost={lost({ label: "Rules it must respect" })} onDismiss={vi.fn()} />);
    const said = document.body.textContent ?? "";
    expect(said).toContain("Rules it must respect"); // which item the text was meant for
    expect(said).toMatch(/kept/i); // the text is still here
    expect(said).toMatch(/cop(y|ied)/i); // and it can be copied
  });

  it("names whichever item it is given, not a fixed one", () => {
    render(<LostChangeNotice lost={lost({ label: "When something goes wrong" })} onDismiss={vi.fn()} />);
    expect(document.body.textContent ?? "").toContain("When something goes wrong");
    expect(document.body.textContent ?? "").not.toContain("What it produces");
  });

  it("shows the typed text", () => {
    render(<LostChangeNotice lost={lost({ text: "a table of pairs, one on each row" })} onDismiss={vi.fn()} />);
    expect(screen.getByText("a table of pairs, one on each row")).toBeTruthy();
  });

  it("keeps the line breaks of the typed text: the element that holds it has whitespace-pre-line, and both lines are there", () => {
    const text = "first line of the change\nsecond line of the change";
    render(<LostChangeNotice lost={lost({ text })} onDismiss={vi.fn()} />);
    const holder = screen.getByText(/first line of the change/);
    expect(holder.textContent).toContain(text); // the line break is in the text
    expect(holder.textContent).toContain("second line of the change"); // both lines are in the one holder
    expect(holder.className).toContain("whitespace-pre-line"); // and it is shown as two lines, not collapsed into one
  });

  it("keeps a very long text (5,000 characters) whole in the page: nothing is cut or replaced by dots", () => {
    const alphabet = "abcdefghijklmnopqrstuvwxyz";
    const text = Array.from({ length: 5000 }, (_, i) => alphabet[(i * 7 + (i >> 5)) % 26]).join(""); // no repeat that lines up with a cut, no spaces to wrap at
    expect(text).toHaveLength(5000);
    render(<LostChangeNotice lost={lost({ text })} onDismiss={vi.fn()} />);
    expect(document.body.textContent ?? "").toContain(text);
    expect(screen.getByText(text).textContent).toHaveLength(5000);
  });

  it("shows the text as text, never as markup: the angle brackets are there and no element is made", () => {
    const text = "<b>x</b> and <img src=x alt=y> and <script>1</script>";
    const { container } = render(<LostChangeNotice lost={lost({ text })} onDismiss={vi.fn()} />);
    expect(container.querySelector("b")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("script")).toBeNull();
    expect(screen.getByText(text).textContent).toBe(text); // the angle brackets are shown literally
  });

  it("shows a label as text too", () => {
    const { container } = render(<LostChangeNotice lost={lost({ label: "<i>Goal</i>" })} onDismiss={vi.fn()} />);
    expect(container.querySelector("i")).toBeNull();
    expect(document.body.textContent ?? "").toContain("<i>Goal</i>");
  });

  it("has one Dismiss button, and pressing it calls onDismiss exactly once", () => {
    const onDismiss = vi.fn();
    render(<LostChangeNotice lost={lost()} onDismiss={onDismiss} />);
    expect(onDismiss).not.toHaveBeenCalled(); // showing the notice dismisses nothing
    fireEvent.click(screen.getByRole("button", { name: "Dismiss" })); // getByRole throws if there are two buttons of that name
    expect(onDismiss).toHaveBeenCalledTimes(1);
  });

  it("is dismissed by the Dismiss button only: pressing Escape, or clicking the text, does not call onDismiss", () => {
    const onDismiss = vi.fn();
    render(<LostChangeNotice lost={lost({ text: "something I typed" })} onDismiss={onDismiss} />);
    fireEvent.keyDown(screen.getByText("something I typed"), { key: "Escape", code: "Escape" });
    fireEvent.keyDown(document.body, { key: "Escape", code: "Escape" });
    fireEvent.click(screen.getByText("something I typed"));
    expect(onDismiss).not.toHaveBeenCalled();
  });

  it("is announced to screen readers (it is an Alert: role alert or status)", () => {
    render(<LostChangeNotice lost={lost()} onDismiss={vi.fn()} />);
    expect(screen.queryByRole("alert") ?? screen.queryByRole("status")).not.toBeNull();
  });
});
