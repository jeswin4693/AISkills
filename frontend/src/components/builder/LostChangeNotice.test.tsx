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

// Slice CO, review fixes: the notice is mounted just after the box that had the keyboard focus was removed, so the focus is on the page body. It takes the focus itself
// (an outer wrapper that is a named group, tabIndex -1), its live region speaks only the title and the short sentence (never the typed text, up to 5,000 characters),
// and it says that the text is gone when the person leaves or reloads the page (the notice is page state, it is not stored).
describe("LostChangeNotice: the keyboard focus", () => {
  const group = () => screen.getByRole("group", { name: "Your change was not saved" }); // the accessible name of the wrapper is the title

  it("takes the keyboard focus when it appears: the wrapper (a group named by the title) is the active element", () => {
    render(<LostChangeNotice lost={lost()} onDismiss={vi.fn()} />);
    expect(document.activeElement).toBe(group());
  });

  it("moves the focus again when a NEW lost change replaces the first one, even if the person moved the focus elsewhere", () => {
    const { rerender } = render(
      <>
        <button type="button">Elsewhere</button>
        <LostChangeNotice lost={lost({ text: "first change" })} onDismiss={vi.fn()} />
      </>,
    );
    expect(document.activeElement).toBe(group());
    screen.getByRole("button", { name: "Elsewhere" }).focus();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Elsewhere" }));
    rerender(
      <>
        <button type="button">Elsewhere</button>
        <LostChangeNotice lost={lost({ text: "second change" })} onDismiss={vi.fn()} />
      </>,
    );
    expect(screen.getByText("second change")).toBeTruthy(); // the second one replaced the first without unmounting
    expect(document.activeElement).toBe(group());
  });

  it("does not take the focus back on a re-render that gives the same lost change (the person moved it on purpose)", () => {
    const same = lost();
    const { rerender } = render(
      <>
        <button type="button">Elsewhere</button>
        <LostChangeNotice lost={same} onDismiss={vi.fn()} />
      </>,
    );
    screen.getByRole("button", { name: "Elsewhere" }).focus();
    rerender(
      <>
        <button type="button">Elsewhere</button>
        <LostChangeNotice lost={same} onDismiss={vi.fn()} />
      </>,
    );
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Elsewhere" }));
  });
});

describe("LostChangeNotice: what the live region says", () => {
  it("holds the title and the short explanation only: the typed text is in the document but not in the live region", () => {
    const text = "a long thing I typed, line one\nline two of what I typed";
    render(<LostChangeNotice lost={lost({ label: "What it produces", text })} onDismiss={vi.fn()} />);
    const live = screen.getByRole("status");
    expect(live.textContent).toContain("Your change was not saved");
    expect(live.textContent).toContain("What it produces"); // the sentence names the item
    expect(live.textContent).not.toContain("a long thing I typed"); // the typed text is not read out by the live region
    expect(live.textContent).not.toContain("line two of what I typed");
    expect(live.contains(screen.getByRole("button", { name: "Dismiss" }))).toBe(false); // nor is the button
    expect(document.body.textContent ?? "").toContain("a long thing I typed"); // but it is in the document
    expect(screen.getByText(/a long thing I typed/).className).toContain("whitespace-pre-line");
  });

  it("keeps the order in the box: the title, the sentence, the typed text, then Dismiss", () => {
    render(<LostChangeNotice lost={lost({ text: "my typed words" })} onDismiss={vi.fn()} />);
    const before = (a: Node, b: Node) => Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
    const title = screen.getByText("Your change was not saved");
    const sentence = screen.getByText(/is kept here so you can copy it/);
    const typed = screen.getByText("my typed words");
    const dismiss = screen.getByRole("button", { name: "Dismiss" });
    expect(before(title, sentence)).toBe(true);
    expect(before(sentence, typed)).toBe(true);
    expect(before(typed, dismiss)).toBe(true);
    // all four are in the one box: the group
    const box = screen.getByRole("group", { name: "Your change was not saved" });
    for (const el of [title, sentence, typed, dismiss]) expect(box.contains(el)).toBe(true);
  });
});

describe("LostChangeNotice: it says that it goes away", () => {
  it("says the text is gone once the person leaves or reloads the page, and still says it is kept here to copy", () => {
    render(<LostChangeNotice lost={lost()} onDismiss={vi.fn()} />);
    expect(screen.getByText(/leave or reload this page/)).toBeTruthy();
    expect(screen.getByText(/kept here/)).toBeTruthy();
    expect(screen.getByText(/copy it/)).toBeTruthy();
  });
});
