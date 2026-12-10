import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { COPY_LABEL, PERMISSIONS_INTRO, PERMISSIONS_LIMITS, PERMISSIONS_TITLE, PERMISSIONS_WHERE } from "@/lib/permissions";
import type { SuitePermissions } from "@/lib/types";
import { PlanPermissions } from "./PlanPermissions";

// Slice BM. Nothing is replaced but the browser's clipboard: the component and every rule it uses are the real ones. The component draws what `lib/permissions.ts` says and never calls the server.

const DENY = ["Read(**/.env)", "Edit(**/.env)", "Read(**/.env.*)", "Edit(**/.env.*)", "Read(**/*.pem)", "Edit(**/*.pem)", "Read(**/*.key)", "Edit(**/*.key)"];
const TEXT = '{\n  "permissions": {\n    "allow": [\n      "Edit(/src/a.py)"\n    ],\n    "ask": [],\n    "deny": []\n  }\n}\n';

function perms(over: Partial<SuitePermissions> = {}): SuitePermissions {
  return { path: "skills/task-ab12cd34/files/suggested-permissions.json", text: TEXT, allow: ["Edit(/src/a.py)", "Edit(/src/b.py)"], ask: ["Edit(/src/auth.py)"], deny: DENY, dropped: [], ...over };
}

const original = Object.getOwnPropertyDescriptor(navigator, "clipboard");

function fakeClipboard(write: (text: string) => Promise<void> | void) {
  Object.defineProperty(navigator, "clipboard", { value: { writeText: write }, configurable: true });
}

afterEach(() => {
  if (original) Object.defineProperty(navigator, "clipboard", original);
  else Reflect.deleteProperty(navigator, "clipboard");
  vi.restoreAllMocks();
});

describe("what is drawn", () => {
  it("is a titled block that says first what it is and that the page changes nothing", () => {
    render(<PlanPermissions permissions={perms()} />);
    expect(screen.getByRole("heading", { name: PERMISSIONS_TITLE })).toBeTruthy();
    expect(screen.getByText(PERMISSIONS_INTRO)).toBeTruthy();
    expect(screen.getByText("2 files allowed without asking, 1 file asked about each time, and a general net of 8 rules for secrets.")).toBeTruthy();
  });

  it("lists each group's rules, one to a line, under the group's own title", () => {
    render(<PlanPermissions permissions={perms()} />);
    const allow = screen.getByRole("list", { name: "Allowed without asking" });
    expect(within(allow).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Edit(/src/a.py)", "Edit(/src/b.py)"]);
    expect(within(screen.getByRole("list", { name: "Allowed, but asked about each time" })).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Edit(/src/auth.py)"]);
    expect(within(screen.getByRole("list", { name: /^Refused, whatever the plan says/ })).getAllByRole("listitem").map((li) => li.textContent)).toEqual(DENY);
  });

  it("says so, in words, when a group is empty, and draws no empty list", () => {
    render(<PlanPermissions permissions={perms({ allow: [], ask: [] })} />);
    expect(screen.getByText("None: the plan allows no file, or each one is sensitive or blocked by the general net.")).toBeTruthy();
    expect(screen.getByText(/^None: none of the files the plan allows was marked sensitive/)).toBeTruthy();
    expect(screen.queryByRole("list", { name: "Allowed without asking" })).toBeNull();
    expect(screen.queryByRole("list", { name: "Allowed, but asked about each time" })).toBeNull();
  });

  it("names the files the general net left out, and only when there are some", () => {
    const { rerender } = render(<PlanPermissions permissions={perms()} />);
    expect(screen.queryByText(/left out of the rules above/)).toBeNull();
    rerender(<PlanPermissions permissions={perms({ dropped: [{ file: "deploy/.env.example", reason: "r" }] })} />);
    expect(screen.getByText(/1 file the plan allows is left out of the rules above because the general net blocks it, and a deny rule wins: deploy\/\.env\.example\./)).toBeTruthy();
  });

  it("draws the settings text exactly as the file holds it", () => {
    render(<PlanPermissions permissions={perms()} />);
    expect(screen.getByLabelText("Text of the suggested settings").textContent).toBe(TEXT);
  });

  it("says where to save it and what the rules do not do", () => {
    render(<PlanPermissions permissions={perms()} />);
    expect(screen.getByText(PERMISSIONS_WHERE)).toBeTruthy();
    for (const line of PERMISSIONS_LIMITS) expect(screen.getByText(line)).toBeTruthy();
  });

  it("draws everything the server sent as plain text: a rule that looks like markup stays text", () => {
    const hostile = 'Edit(/src/<img src=x onerror="alert(1)">.py)';
    const { container } = render(<PlanPermissions permissions={perms({ allow: [hostile], text: `<b>${TEXT}</b>`, dropped: [{ file: "<i>x</i>/.env", reason: "<u>r</u>" }] })} />);
    expect(container.querySelector("img, b, i, u")).toBeNull();
    expect(screen.getByText(hostile)).toBeTruthy();
    expect(screen.getByLabelText("Text of the suggested settings").textContent).toBe(`<b>${TEXT}</b>`);
  });
});

describe("copying", () => {
  it("puts exactly the file's text on the clipboard and says so", async () => {
    const write = vi.fn(async () => {});
    fakeClipboard(write);
    render(<PlanPermissions permissions={perms()} />);
    fireEvent.click(screen.getByRole("button", { name: COPY_LABEL }));
    await waitFor(() => expect(screen.getByText("Copied.")).toBeTruthy());
    expect(write).toHaveBeenCalledTimes(1);
    expect(write).toHaveBeenCalledWith(TEXT);
  });

  it("says nothing before anything was pressed", () => {
    fakeClipboard(vi.fn());
    render(<PlanPermissions permissions={perms()} />);
    expect(screen.queryByText("Copied.")).toBeNull();
    expect(screen.queryByText(/did not allow copying/)).toBeNull();
  });

  it("says in words when the browser refuses, and does not say it was copied", async () => {
    fakeClipboard(async () => {
      throw new Error("denied");
    });
    render(<PlanPermissions permissions={perms()} />);
    fireEvent.click(screen.getByRole("button", { name: COPY_LABEL }));
    await waitFor(() => expect(screen.getByText(/did not allow copying: select the text and copy it yourself/)).toBeTruthy());
    expect(screen.queryByText("Copied.")).toBeNull();
  });

  it("says the same when the browser has no clipboard at all", async () => {
    Reflect.deleteProperty(navigator, "clipboard");
    render(<PlanPermissions permissions={perms()} />);
    fireEvent.click(screen.getByRole("button", { name: COPY_LABEL }));
    await waitFor(() => expect(screen.getByText(/did not allow copying/)).toBeTruthy());
  });

  it("copies the text it was given now, not the text of an earlier render", async () => {
    const write = vi.fn(async () => {});
    fakeClipboard(write);
    const { rerender } = render(<PlanPermissions permissions={perms()} />);
    rerender(<PlanPermissions permissions={perms({ text: "{}\n" })} />);
    fireEvent.click(screen.getByRole("button", { name: COPY_LABEL }));
    await waitFor(() => expect(write).toHaveBeenCalledWith("{}\n"));
  });
});
