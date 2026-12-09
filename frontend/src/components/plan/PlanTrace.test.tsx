import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { NO_CHAIN, READS_ONLY, SCOPE } from "@/lib/taskTrace";
import { sampleTrace, sampleTraceRow } from "@/test/fixtures";
import { PlanTrace } from "./PlanTrace";

// Slice BF. Only the server's answer is replaced (`api.traceTask`); the component and every rule it uses are the real ones.

afterEach(() => {
  vi.restoreAllMocks();
});

const FOLDER = "Project folder that holds the task files";
const BUTTON = "Check the task files";

const box = () => screen.getByLabelText(FOLDER) as HTMLInputElement;
const button = () => screen.getByRole("button", { name: BUTTON }) as HTMLButtonElement;
/** The requirements, in the order drawn: only the list's own items, not the lists of gaps and tests inside each one. */
const requirements = (): HTMLElement[] => Array.from(screen.getByRole("list", { name: "Requirements" }).children) as HTMLElement[];
/** The live regions (`role="status"`) on the page that say anything. */
const spoken = (): string[] => screen.queryAllByRole("status").map((el) => el.textContent ?? "").filter((t) => t !== "");

async function checked(view = sampleTrace(), repoHint = "C:/proj") {
  const spy = vi.spyOn(api, "traceTask").mockResolvedValue(view);
  const utils = render(<PlanTrace planId="p" repoHint={repoHint} />);
  fireEvent.click(button());
  await screen.findByTestId("trace-headline");
  return { spy, ...utils };
}

describe("before a check", () => {
  it("is section 12, starts from the folder the plan form had, and says what it reads and what it does not do", () => {
    render(<PlanTrace planId="p" repoHint="C:/proj" />);
    expect(screen.getByRole("heading", { name: "12. Do the task files line up?" })).toBeTruthy();
    expect(box().value).toBe("C:/proj");
    expect(screen.getByText(READS_ONLY)).toBeTruthy();
    expect(screen.getByText(SCOPE)).toBeTruthy();
  });

  it("keeps the button off, and says why in a live region, until there is a folder that is not a link", () => {
    render(<PlanTrace planId="p" repoHint="" />);
    expect(button().disabled).toBe(true);
    expect(spoken()).toContain("Give the project folder the task files are in.");

    fireEvent.change(box(), { target: { value: "https://github.com/a/b" } });
    expect(button().disabled).toBe(true);
    expect(spoken().join(" ")).toMatch(/link has no task files/);

    fireEvent.change(box(), { target: { value: "C:/proj" } });
    expect(button().disabled).toBe(false);
    expect(spoken()).toEqual([]);
  });
});

describe("a plan whose tier has no requirements phase", () => {
  it("gets the heading and the reason, and no folder box and no button: its suite has no task files to read", () => {
    render(<PlanTrace planId="p" repoHint="C:/proj" chain={false} />);
    expect(screen.getByRole("heading", { name: "12. Do the task files line up?" })).toBeTruthy();
    expect(screen.getByText(NO_CHAIN)).toBeTruthy();
    expect(screen.queryByLabelText(FOLDER)).toBeNull();
    expect(screen.queryByRole("button", { name: BUTTON })).toBeNull();
  });

  it("is the default for a plan that has one: the box and the button are there", () => {
    render(<PlanTrace planId="p" repoHint="C:/proj" chain />);
    expect(box().value).toBe("C:/proj");
    expect(button()).toBeTruthy();
    expect(screen.queryByText(NO_CHAIN)).toBeNull();
  });
});

describe("asking", () => {
  it("sends the plan's id and the folder as typed, without the spaces round it", async () => {
    const spy = vi.spyOn(api, "traceTask").mockResolvedValue(sampleTrace());
    render(<PlanTrace planId="plan-7" repoHint="" />);
    fireEvent.change(box(), { target: { value: "  C:/proj  " } });
    fireEvent.click(button());
    await screen.findByTestId("trace-headline");
    expect(spy).toHaveBeenCalledTimes(1);
    expect(spy).toHaveBeenCalledWith("plan-7", "C:/proj");
  });

  it("asks one question at a time: a second click while the first is out sends nothing", async () => {
    let finish: (v: ReturnType<typeof sampleTrace>) => void = () => {};
    const spy = vi.spyOn(api, "traceTask").mockReturnValue(new Promise((resolve) => (finish = resolve)));
    render(<PlanTrace planId="p" repoHint="C:/proj" />);
    fireEvent.click(button());
    expect(button().disabled).toBe(true);
    expect(button().getAttribute("aria-busy")).toBe("true");
    fireEvent.click(button());
    expect(spy).toHaveBeenCalledTimes(1);
    finish(sampleTrace());
    await screen.findByTestId("trace-headline");
    expect(button().disabled).toBe(false);
  });
});

describe("the result", () => {
  it("says the chain is complete in the headline, shows each requirement, and always says what it does not check", async () => {
    await checked();
    expect(screen.getByTestId("trace-headline").textContent).toMatch(/^The chain is complete/);
    const items = requirements();
    expect(items.map((li) => li.textContent)).toEqual([expect.stringContaining("R1"), expect.stringContaining("R2")]);
    expect(items[0].textContent).toContain("1 criterion, 1 design file, tasks T1, 1 test (found 1, reported 1)");
    expect(screen.getByText("Tests reported: passed 2, failed 0, not run 0, no result 0.")).toBeTruthy();
    // The checker's own sentence on what it never checks, and ours: both are always on the page.
    expect(screen.getByText("Not checked: that a design meets its requirement.")).toBeTruthy();
    expect(screen.getAllByText(SCOPE).length).toBeGreaterThan(0);
    expect(screen.getByText(/It reads \.skillforge\/tasks\/task-0123abcd\/ in your project/)).toBeTruthy();
    expect(screen.getByText(/Folder checked:/).textContent).toContain("shop");
  });

  it("puts a requirement with a gap first and says what is missing", async () => {
    const view = sampleTrace({
      outcome: "gaps",
      rows: [sampleTraceRow("R1"), sampleTraceRow("R2", { traced: false, problems: ["no test is named"], tests: [] })],
    });
    await checked(view);
    expect(screen.getByTestId("trace-headline").textContent).toBe("The chain has gaps: 1 of 2 requirements has a gap.");
    const items = requirements();
    expect(items[0].textContent).toContain("R2");
    expect(items[0].textContent).toContain("Gap");
    expect(items[0].textContent).toContain("no test is named");
    expect(items[1].textContent).toContain("Traced");
    // The badge (the first span of an item) is not drawn the same way for a gap and for a traced requirement.
    expect(items[0].querySelector("span")!.className).not.toBe(items[1].querySelector("span")!.className);
  });

  it("puts the outcome's own word and colour on the badge beside the headline", async () => {
    const badge = () => screen.getByTestId("trace-headline").previousElementSibling as HTMLElement;
    vi.spyOn(api, "traceTask").mockResolvedValueOnce(sampleTrace()).mockResolvedValueOnce(sampleTrace({ outcome: "gaps", rows: [sampleTraceRow("R1", { traced: false, problems: ["x"] })] }));
    render(<PlanTrace planId="p" repoHint="C:/proj" />);
    fireEvent.click(button());
    await screen.findByTestId("trace-headline");
    const completeLook = { word: badge().textContent, look: badge().className };
    fireEvent.click(button());
    await waitFor(() => expect(badge().textContent).toBe("Gaps"));
    expect(completeLook.word).toBe("Complete");
    expect(badge().className).not.toBe(completeLook.look); // a gap is never drawn the way a complete chain is
  });

  it("shows what did not run, and never calls a chain with a check that did not run complete", async () => {
    await checked(sampleTrace({ outcome: "partial", notes: ["The named tests were not looked up: no repository was given."] }));
    expect(screen.getByTestId("trace-headline").textContent).toBe("No gap in the checks that ran, but 1 check did not run: see below.");
    expect(screen.getByTestId("trace-headline").textContent).not.toMatch(/complete/i);
    const list = screen.getByRole("list", { name: "What did not run" });
    expect(within(list).getByText("The named tests were not looked up: no repository was given.")).toBeTruthy();
  });

  it("says a part that was not given to the checker did not run, even when the checker's notes are empty", async () => {
    await checked(sampleTrace({ checked: { allowed_files: false, repository: true } }));
    expect(within(screen.getByRole("list", { name: "What did not run" })).getByText(/allowed files were not given/)).toBeTruthy();
  });

  it("lists the problems of the chain as a whole, and only when there are some", async () => {
    await checked(sampleTrace({ outcome: "gaps", rows: [sampleTraceRow("R1")], problems: ["a result line names no task: tests/x.py::t"] }));
    const list = screen.getByRole("list", { name: "Problems of the chain" });
    expect(within(list).getByText("a result line names no task: tests/x.py::t")).toBeTruthy();
  });

  it("has no list of the chain's problems when there are none", async () => {
    await checked();
    expect(screen.queryByRole("list", { name: "Problems of the chain" })).toBeNull();
  });

  it("has no list of what did not run when everything ran", async () => {
    await checked();
    expect(screen.queryByRole("list", { name: "What did not run" })).toBeNull();
  });

  it("draws a complete chain amber, and says why, when a test was reported failed or not run", async () => {
    const badge = () => screen.getByTestId("trace-headline").previousElementSibling as HTMLElement;
    vi.spyOn(api, "traceTask").mockResolvedValueOnce(sampleTrace()).mockResolvedValueOnce(sampleTrace({ attention: [{ ref: "tests/test_util.py::test_one", status: "failed" }], counts: { passed: 1, failed: 1, "not run": 0, unreported: 0 } }));
    render(<PlanTrace planId="p" repoHint="C:/proj" />);
    fireEvent.click(button());
    await screen.findByTestId("trace-headline");
    const green = badge().className;
    fireEvent.click(button());
    await waitFor(() => expect(screen.getByTestId("trace-headline").textContent).toContain("1 test was reported failed or not run: see below."));
    expect(badge().textContent).toBe("Complete"); // the outcome's own word is kept
    expect(badge().className).not.toBe(green); // but it is not drawn the way a chain with nothing reported is
    expect(badge().className).toContain("warn");
  });

  it("keeps a complete chain with nothing failed green, and adds no sentence", async () => {
    await checked();
    const badge = screen.getByTestId("trace-headline").previousElementSibling as HTMLElement;
    expect(badge.className).toContain("ok");
    expect(screen.getByTestId("trace-headline").textContent).not.toMatch(/reported failed/);
  });

  it("says how many tests of a requirement are not listed, under that requirement's own list", async () => {
    const tests = Array.from({ length: 50 }, (_, i) => ({ ref: `tests/t.py::case_${i}`, found: true, status: "passed" }));
    await checked(sampleTrace({ rows: [sampleTraceRow("R1", { tests, tests_left_out: 12 }), sampleTraceRow("R2")] }));
    const [first, second] = requirements();
    expect(within(first).getAllByRole("listitem").length).toBeGreaterThanOrEqual(50);
    expect(within(first).getByText("12 more tests of this requirement are not listed.")).toBeTruthy();
    expect(first.textContent).toContain("62 tests");
    expect(within(second).queryByText(/not listed/)).toBeNull();
    // Not even an empty paragraph is drawn for a requirement that left nothing out (it would add a gap under every row).
    expect(second.querySelector("p")).toBeNull();
    expect(first.querySelectorAll("p")).toHaveLength(1);
  });

  it("tells the person only the folder's name is shown back, not its path", async () => {
    render(<PlanTrace planId="p" repoHint="C:/proj" />);
    expect(screen.getByText(/it is not kept, and only its name is shown back/)).toBeTruthy();
    expect(screen.queryByText(/never shown back/)).toBeNull();
  });

  it("says nothing was started when no task files are there yet, without a list of requirements", async () => {
    await checked(sampleTrace({ outcome: "not_started", rows: [], counts: { passed: 0, failed: 0, "not run": 0, unreported: 0 } }));
    const text = screen.getByTestId("trace-headline").textContent ?? "";
    expect(text).toMatch(/^There is nothing to trace: no task files were found in that folder/);
    expect(text).toMatch(/not the folder/); // a wrong folder is a possible reason, so it is said
    expect(screen.queryByRole("list", { name: "Requirements" })).toBeNull();
  });

  it("lists the tests a result line reported failed or not run, and says how many are left out", async () => {
    const attention = Array.from({ length: 35 }, (_, i) => ({ ref: `tests/t.py::case_${i}`, status: i % 2 ? "failed" : "not run" }));
    await checked(sampleTrace({ attention }));
    const list = screen.getByRole("list", { name: "Reported failed or not run" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(30);
    expect(within(list).getByText("tests/t.py::case_0 (not run)")).toBeTruthy();
    expect(screen.getByText("5 more tests reported failed or not run are not shown.")).toBeTruthy();
  });

  it("says how many requirements are left out of a very long list, and shows the gaps among them", async () => {
    const rows = Array.from({ length: 205 }, (_, i) => sampleTraceRow(`R${i + 1}`, i >= 203 ? { traced: false, problems: ["no task"] } : {}));
    await checked(sampleTrace({ outcome: "gaps", rows }));
    const items = requirements();
    expect(items).toHaveLength(200);
    expect(items[0].textContent).toContain("R204");
    expect(items[1].textContent).toContain("R205");
    expect(screen.getByText("5 more requirements are not shown.")).toBeTruthy();
  });

  it("draws everything an agent wrote as plain text, never as markup", async () => {
    const hostile = "<img src=x onerror=alert(1)>";
    const row = sampleTraceRow("R1", { traced: false, problems: [hostile], tests: [{ ref: "<script>x</script>", found: null, status: hostile }] });
    const { container } = await checked(sampleTrace({ outcome: "gaps", rows: [row], problems: [hostile], notes: [hostile], project: "<b>shop</b>", suite: hostile, attention: [{ ref: hostile, status: "failed" }] }));
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("b")).toBeNull();
    expect(container.textContent).toContain(hostile);
    expect(container.textContent).toContain("<b>shop</b>");
    // The task folder's name is made of the plan's fingerprint, so an odd one is not put in a sentence at all.
    expect(container.textContent).toContain("(task folder)");
  });
});

describe("after a check", () => {
  it("says the result is for the folder checked before once the box holds another, and keeps the result", async () => {
    await checked();
    expect(spoken().join(" ")).not.toMatch(/checked before/);
    fireEvent.change(box(), { target: { value: "C:/other" } });
    expect(spoken().join(" ")).toMatch(/for the folder you checked before/);
    expect(screen.getByTestId("trace-headline")).toBeTruthy();
    fireEvent.change(box(), { target: { value: " C:/proj " } });
    expect(spoken().join(" ")).not.toMatch(/checked before/);
  });

  it("says the server's own words when it refuses, and shows no result from before", async () => {
    await checked();
    vi.spyOn(api, "traceTask").mockRejectedValue(new Error("This plan's tier has no requirements phase, so its suite has no task files to trace."));
    fireEvent.click(button());
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("The task files could not be checked");
    expect(alert.textContent).toContain("no requirements phase");
    expect(screen.queryByTestId("trace-headline")).toBeNull();
    // A new check clears the refusal.
    vi.spyOn(api, "traceTask").mockResolvedValue(sampleTrace());
    fireEvent.click(button());
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    await screen.findByTestId("trace-headline");
  });
});
