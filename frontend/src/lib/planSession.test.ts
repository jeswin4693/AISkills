import { describe, expect, it } from "vitest";
import {
  answerProblem, answersRequest, approvalSentence, blockedSentence, draftProblem, draftsOf, eventLine, isDirty, MAX_ANSWER, carriedMark, movedOn, originSentence, originTag, replanBlocked, replanRequest, replanSent, statusSentence, stopsOf, summaryLine,
  type Drafts,
} from "./planSession";
import { buildPlanRequest, EMPTY_FORM } from "./plan";
import type { PlanApproval, PlanSessionView, PlanSummary, TaskPlan } from "./types";

const plan = {} as TaskPlan; // the logic here reads only the session's own lists

function view(over: Partial<PlanSessionView> = {}): PlanSessionView {
  return {
    id: "a".repeat(32), status: "open", created_at: "2026-11-27T10:00:00+00:00", updated_at: "2026-11-27T10:00:00+00:00", rev: 3, plan,
    questions: [
      { index: 0, question: "What should the JSON look like?", why: "w", blocking: true, source: "model", answer: null, carried: false },
      { index: 1, question: "Which file holds the command?", why: "w", blocking: true, source: "code", answer: null, carried: false },
      { index: 2, question: "Should the old output stay the default?", why: "w", blocking: false, source: "model", answer: null, carried: false },
    ],
    assumptions: [
      { index: 0, text: "The option is off by default.", why: "w", decision: null, carried: false },
      { index: 1, text: "The output goes to the terminal.", why: "w", decision: null, carried: false },
    ],
    missing: [], unanswered: [], can_approve: false, approval: null, events: [], origin: null, ...over,
  };
}

const empty: Drafts = { questions: {}, assumptions: {} };

describe("draftsOf", () => {
  it("starts from what the server holds: an answer as written and a decision, and nothing for what is blank", () => {
    const v = view();
    v.questions[0].answer = "A list of names.";
    v.assumptions[1].decision = "reject";
    expect(draftsOf(v)).toEqual({ questions: { 0: "A list of names.", 1: "", 2: "" }, assumptions: { 0: "", 1: "reject" } });
  });
});

describe("answerProblem", () => {
  it("accepts a blank box (it removes the answer) and an answer with a letter or a digit in any alphabet", () => {
    for (const ok of ["", "   ", "names", "42", "é", "日本語", "x?"]) expect(answerProblem(ok), ok).toBeNull();
  });

  it("refuses an answer with no word in it", () => {
    for (const bad of ["???", "...", "-", "  ?  ", "!!! ... ???"]) expect(answerProblem(bad), bad).toContain("words");
  });

  it("allows exactly 2,000 characters after trimming and refuses one more, naming the limit", () => {
    expect(answerProblem("a".repeat(MAX_ANSWER))).toBeNull();
    expect(answerProblem(`  ${"a".repeat(MAX_ANSWER)}  `)).toBeNull();
    expect(answerProblem("a".repeat(MAX_ANSWER + 1))).toContain("2,000");
  });

  it("counts a character as one however it is written, as the server does (a letter outside the basic plane is not two)", () => {
    const letter = String.fromCodePoint(0x1d49c); // a letter that takes two UTF-16 units
    expect(answerProblem(letter.repeat(MAX_ANSWER))).toBeNull();
    expect(answerProblem(`${letter.repeat(MAX_ANSWER)}a`)).toContain("2,000");
  });

  it("does not take a symbol such as an emoji for a word, as the server does not", () => {
    expect(answerProblem(String.fromCodePoint(0x1f600))).toBe("Write the answer in words.");
  });
});

// The characters the server drops from an answer (`conductor/approval.py`, `_UNSAFE`), made from numbers so none is ever typed into this file. Slice BB task 3 (slice AN review, Minor).
const ESC = String.fromCharCode(0x1b);
const NUL = String.fromCharCode(0);
const RLO = String.fromCharCode(0x202e);
const ISOLATE = String.fromCharCode(0x2067);
const KEPT_INVISIBLES = [String.fromCharCode(0x200e), String.fromCharCode(0x200f), String.fromCharCode(0xfeff), String.fromCharCode(0x85)]; // marks the server keeps: so does this page

describe("what the server removes from an answer, which the page removes too", () => {
  it("does not count a removed character toward the 2,000, or call an answer too long for them", () => {
    expect(answerProblem(`${"a".repeat(MAX_ANSWER)}${ESC}${NUL}${RLO}${ISOLATE}`)).toBeNull();
    expect(answerProblem(`${"a".repeat(MAX_ANSWER)}${RLO}b`)).toContain("2,000"); // one real character over is still over
  });

  it("is not dirty for an answer pasted with a removed character: the server saves it without one", () => {
    const v = view();
    v.questions[0].answer = "names";
    expect(isDirty(v, { ...draftsOf(v), questions: { ...draftsOf(v).questions, 0: `na${ESC}me${RLO}s` } })).toBe(false);
  });

  it("sends the answer without them, as the server will keep it, and treats a box of only removed characters as blank", () => {
    const req = answersRequest(view(), { questions: { 0: `${ESC}[31mnames${RLO}`, 1: `${NUL}${ESC}  ${RLO}` }, assumptions: {} });
    expect(req.questions).toEqual({ "0": "[31mnames" }); // the text stays; a box with nothing left is not sent
    expect(stopsOf(view(), { questions: { 0: `${NUL}${RLO}`, 1: "x" }, assumptions: { 0: "approve", 1: "approve" } })).toEqual([`Answer: What should the JSON look like?`]);
  });

  it("removes exactly the characters the server removes, checked one code point at a time up to U+3000 against a second, differently written rule", () => {
    // The oracle is written as comparisons, not as the page's ranges, so a wrong boundary or a range that is applied too widely cannot agree with itself.
    const removedByServer = (c: number): boolean => c <= 8 || c === 0x0b || c === 0x0c || (c >= 0x0e && c <= 0x1f) || c === 0x7f || (c >= 0x202a && c <= 0x202e) || (c >= 0x2066 && c <= 0x2069);
    const wrong: string[] = [];
    for (let code = 0; code < 0x3000; code++) {
      const ch = String.fromCharCode(code);
      const sent = answersRequest(view(), { questions: { 0: `a${ch}b` }, assumptions: {} }).questions["0"];
      const expected = removedByServer(code) ? "ab" : code === 0x0d ? "a\nb" : `a${ch}b`; // a lone carriage return becomes a line feed, as the server does
      if (sent !== expected) wrong.push(`U+${code.toString(16).padStart(4, "0")}`);
    }
    expect(wrong).toEqual([]);
  });

  it("keeps a tab, a line feed and the marks the server keeps", () => {
    const v = view();
    v.questions[0].answer = "a\tb\nc";
    expect(isDirty(v, { ...draftsOf(v), questions: { ...draftsOf(v).questions, 0: "a\tb\nc" } })).toBe(false);
    for (const mark of KEPT_INVISIBLES) {
      const text = `a${mark}b`;
      expect(answersRequest(view(), { questions: { 0: text }, assumptions: {} }).questions["0"], `U+${mark.charCodeAt(0).toString(16)}`).toBe(text);
    }
  });
});

describe("draftProblem", () => {
  it("names the question number of the first answer that cannot be kept", () => {
    expect(draftProblem(view(), { questions: { 0: "fine", 1: "???" }, assumptions: {} })).toBe("Question 2: write the answer in words.");
    expect(draftProblem(view(), { questions: { 2: "a".repeat(2001) }, assumptions: {} })).toContain("Question 3");
    expect(draftProblem(view(), { questions: { 0: "fine" }, assumptions: {} })).toBeNull();
  });
});

describe("stopsOf", () => {
  it("lists what would stop an approval from the boxes as they are now, in the plan's order", () => {
    expect(stopsOf(view(), empty)).toEqual([
      "Answer: What should the JSON look like?", "Answer: Which file holds the command?",
      "Decide: The option is off by default.", "Decide: The output goes to the terminal.",
    ]);
  });

  it("stops listing a blocking question once its box has a word, and an assumption once it has a decision, saved or not", () => {
    expect(stopsOf(view(), { questions: { 0: "names" }, assumptions: { 1: "reject" } })).toEqual(["Answer: Which file holds the command?", "Decide: The option is off by default."]);
  });

  it("treats a box with only spaces as empty, and never lists a question that is not blocking", () => {
    expect(stopsOf(view(), { questions: { 0: "   ", 1: "cli.py" }, assumptions: { 0: "approve", 1: "approve" } })).toEqual(["Answer: What should the JSON look like?"]);
    expect(stopsOf(view(), { questions: { 0: "a", 1: "b" }, assumptions: { 0: "approve", 1: "approve" } })).toEqual([]);
  });

  it("treats a blank decision as undecided", () => {
    expect(stopsOf(view(), { questions: { 0: "a", 1: "b" }, assumptions: { 0: "", 1: "approve" } })).toEqual(["Decide: The option is off by default."]);
  });
});

describe("blockedSentence", () => {
  it("says how many blocking questions and assumptions are missing, in the singular and the plural, as the server does", () => {
    expect(blockedSentence(stopsOf(view(), empty))).toBe("Not ready to approve: 2 blocking questions have no answer, and 2 assumptions have no decision.");
    expect(blockedSentence(["Answer: x", "Decide: y"])).toBe("Not ready to approve: 1 blocking question has no answer, and 1 assumption has no decision.");
    expect(blockedSentence(["Decide: y"])).toBe("Not ready to approve: 1 assumption has no decision.");
    expect(blockedSentence(["Answer: x", "Answer: z"])).toBe("Not ready to approve: 2 blocking questions have no answer.");
  });
});

describe("isDirty", () => {
  it("is false for what the server holds and true for any change in an answer or a decision", () => {
    const v = view();
    v.questions[0].answer = "names";
    v.assumptions[0].decision = "approve";
    const same = draftsOf(v);
    expect(isDirty(v, same)).toBe(false);
    expect(isDirty(v, { ...same, questions: { ...same.questions, 0: "names!" } })).toBe(true);
    expect(isDirty(v, { ...same, questions: { ...same.questions, 2: "new" } })).toBe(true);
    expect(isDirty(v, { ...same, assumptions: { ...same.assumptions, 0: "reject" } })).toBe(true);
    expect(isDirty(v, { ...same, assumptions: { ...same.assumptions, 1: "approve" } })).toBe(true);
    expect(isDirty(v, { ...same, assumptions: { ...same.assumptions, 0: "" } })).toBe(true);
  });

  it("does not count spaces around an answer, or a Windows line break the server turns into a plain one, as a change", () => {
    const v = view();
    v.questions[0].answer = "line one\nline two";
    expect(isDirty(v, { ...draftsOf(v), questions: { ...draftsOf(v).questions, 0: "  line one\r\nline two  " } })).toBe(false);
  });
});

describe("answersRequest", () => {
  it("names the state the person saw, sends every answer and decision with its position, and leaves out what is blank", () => {
    const req = answersRequest(view({ rev: 7 }), { questions: { 0: "  names  ", 1: "   ", 2: "yes" }, assumptions: { 0: "approve", 1: "" } });
    expect(req).toEqual({ rev: 7, questions: { "0": "names", "2": "yes" }, assumptions: { "0": "approve" } });
  });

  it("sends an empty set when everything is blank, which removes whatever was saved", () => {
    expect(answersRequest(view(), empty)).toEqual({ rev: 3, questions: {}, assumptions: {} });
  });
});

describe("statusSentence", () => {
  it("says what is missing while it is, and that nothing is when nothing is", () => {
    expect(statusSentence(view(), empty)).toBe("Not ready to approve: 2 blocking questions have no answer, and 2 assumptions have no decision.");
    expect(statusSentence(view(), { questions: { 0: "a", 1: "b", 2: "c" }, assumptions: { 0: "approve", 1: "approve" } })).toBe("Ready to approve. Nothing blocking is missing.");
  });

  it("says a question that is not blocking was left open, once the rest is ready, counted from the boxes as they are now", () => {
    expect(statusSentence(view(), { questions: { 0: "a", 1: "b", 2: "c" }, assumptions: { 0: "approve", 1: "approve" } })).not.toContain("unanswered");
    expect(statusSentence(view(), { questions: { 0: "a", 1: "b" }, assumptions: { 0: "approve", 1: "approve" } })).toBe(
      "Ready to approve. Nothing blocking is missing. 1 question that does not block is left unanswered.",
    );
    expect(statusSentence(view(), { questions: { 0: "a", 1: "b", 2: "   " }, assumptions: { 0: "approve", 1: "approve" } })).toContain("left unanswered");
  });

  it("says 'are' for more than one question left open", () => {
    const v = view();
    v.questions.push({ index: 3, question: "Another?", why: "w", blocking: false, source: "model", answer: null, carried: false });
    expect(statusSentence(v, { questions: { 0: "a", 1: "b" }, assumptions: { 0: "approve", 1: "approve" } })).toContain("2 questions that do not block are left unanswered.");
  });

  it("describes an approved plan by its approval", () => {
    const a: PlanApproval = { approved_at: "2026-11-27T10:00:00+00:00", fingerprint: "ab".repeat(32), tier: 2, intact: true };
    expect(statusSentence(view({ status: "approved", approval: a }), empty)).toBe(approvalSentence(a));
  });
});

describe("approvalSentence", () => {
  const a: PlanApproval = { approved_at: "2026-11-27T10:00:00+00:00", fingerprint: "abcdef0123456789".repeat(4), tier: 3, intact: true };

  it("says the tier and the start of the fingerprint, and that the fingerprint is not a signature", () => {
    const s = approvalSentence(a);
    expect(s).toContain("Approved");
    expect(s).toContain("Tier 3");
    expect(s).toContain("abcdef012345");
    expect(s).not.toContain("abcdef0123456789abcdef0123456789");
  });

  it("warns, in words, when the kept record no longer matches the fingerprint", () => {
    expect(approvalSentence(a)).not.toContain("changed");
    expect(approvalSentence({ ...a, intact: false })).toContain("does not match");
  });
});

describe("eventLine", () => {
  it("words each kind of event", () => {
    const at = "2026-11-27T10:00:00+00:00";
    expect(eventLine({ at, what: "made" })).toContain("Plan made");
    expect(eventLine({ at, what: "answers saved" })).toContain("Answers saved");
    expect(eventLine({ at, what: "approved" })).toContain("Approved");
    expect(eventLine({ at, what: "reopened" })).toContain("Approval withdrawn");
  });
});

describe("summaryLine", () => {
  const s = (over: Partial<PlanSummary> = {}): PlanSummary => ({
    id: "a".repeat(32), status: "open", created_at: "2026-11-27T10:00:00+00:00", updated_at: "2026-11-27T10:00:00+00:00", approved_at: null, task: "t", repo: "shop", mode: "model",
    readable: true, tier: 2, tier_name: "Feature or refactor", questions: { total: 3, blocking: 2, answered: 1, blocking_answered: 1 }, assumptions: { total: 2, decided: 0 }, origin: null, ...over,
  });

  it("tells where a plan stands: the tier, the questions answered, the blocking ones, the assumptions decided", () => {
    expect(summaryLine(s())).toBe("Tier 2 · 1 of 3 questions answered (1 of 2 blocking) · 0 of 2 assumptions decided");
  });

  it("leaves out what the plan does not have", () => {
    expect(summaryLine(s({ questions: { total: 0, blocking: 0, answered: 0, blocking_answered: 0 }, assumptions: { total: 0, decided: 0 } }))).toBe("Tier 2 · no questions · no assumptions");
    expect(summaryLine(s({ questions: { total: 1, blocking: 0, answered: 0, blocking_answered: 0 } }))).toContain("0 of 1 question answered");
  });

  it("says a plan an older version made cannot be shown", () => {
    expect(summaryLine(s({ readable: false, tier: undefined, questions: undefined, assumptions: undefined }))).toBe("Made by an older version: it cannot be shown. Delete it.");
  });
});

describe("a plan that moved on without this window", () => {
  it("is a conflict (409) with nothing listed as missing: the page then offers to reload it", () => {
    expect(movedOn(409, [])).toBe(true);
  });

  it("is not a refusal to approve (409 with items missing), nor any other kind of error", () => {
    expect(movedOn(409, ["Answer: What should the JSON look like?"])).toBe(false);
    expect(movedOn(400, [])).toBe(false);
    expect(movedOn(404, [])).toBe(false);
    expect(movedOn(500, [])).toBe(false);
    expect(movedOn(undefined, [])).toBe(false); // an error that is not from the server (the network)
  });
});

describe("planning again with my answers", () => {
  const withRepo = { ...EMPTY_FORM, repo: "/home/me/shop-map" };
  const answered = (v: PlanSessionView): Drafts => ({ ...draftsOf(v), questions: { ...draftsOf(v).questions, 0: "It returns an empty list." } });
  const planned = (repo: string) => view({ plan: { repo } as TaskPlan });

  it("is not possible until at least one answer is written", () => {
    const v = planned("");
    expect(replanBlocked(v, draftsOf(v), EMPTY_FORM)).toBe("Answer at least one question first: there is nothing to plan again from.");
    expect(replanBlocked(v, { ...draftsOf(v), questions: { 0: "   " } }, EMPTY_FORM)).not.toBeNull(); // spaces are not an answer
  });

  it("counts what is typed and not yet saved: the page saves it first", () => {
    const v = planned("");
    expect(replanBlocked(v, answered(v), EMPTY_FORM)).toBeNull();
  });

  it("counts an answer that is saved", () => {
    const v = view({ plan: { repo: "" } as TaskPlan, questions: [{ index: 0, question: "q", why: "w", blocking: true, source: "model", answer: "Saved.", carried: false }] });
    expect(replanBlocked(v, draftsOf(v), EMPTY_FORM)).toBeNull();
  });

  it("needs the folder or link again when the plan was measured against a repository: the folder is not kept", () => {
    const v = planned("shop-map");
    expect(replanBlocked(v, answered(v), EMPTY_FORM)).toBe('This plan was measured against "shop-map". Enter its folder or link in the form above (the folder is not kept).');
    expect(replanBlocked(v, answered(v), withRepo)).toBeNull();
  });

  it("does not need a repository for a plan that had none", () => {
    const v = planned("");
    expect(replanBlocked(v, answered(v), EMPTY_FORM)).toBeNull();
    expect(replanBlocked(v, answered(v), withRepo)).toBeNull(); // and it may be given one now, to measure the answers
  });

  it("is blocked by a problem the form's other boxes have, in the form's own words", () => {
    const v = planned("");
    expect(replanBlocked(v, answered(v), { ...EMPTY_FORM, budget: "lots" })).toMatch(/budget/i);
  });

  it("is blocked, in words, when no model is set up and the form would ask one (slice BB task 5)", () => {
    const v = planned("");
    expect(replanBlocked(v, answered(v), EMPTY_FORM, true)).toBe(
      "No AI model is set up, and planning again asks one. Set one up in Settings, or tick “Don't use a model” in the form above.",
    );
  });

  it("is not blocked for a missing model when the form says no model is used, or when nothing is known to be missing", () => {
    const v = planned("");
    expect(replanBlocked(v, answered(v), { ...EMPTY_FORM, noAi: true }, true)).toBeNull();
    expect(replanBlocked(v, answered(v), EMPTY_FORM, false)).toBeNull();
    expect(replanBlocked(v, answered(v), EMPTY_FORM)).toBeNull(); // the status could not be read: the server decides
  });

  it("says what is missing from the answers first, because that is the one the person can fix on this page", () => {
    const v = planned("");
    expect(replanBlocked(v, empty, EMPTY_FORM, true)).toBe("Answer at least one question first: there is nothing to plan again from.");
  });

  it("is blocked by an answer that cannot be kept, which would otherwise be sent", () => {
    const v = planned("");
    expect(replanBlocked(v, { ...draftsOf(v), questions: { 0: "???" } }, EMPTY_FORM)).toMatch(/words/);
  });

  it("sends the form's repository and options and never a task: the request is the plan's own", () => {
    const form = { ...EMPTY_FORM, task: "A different request, typed in the form.", repo: " /home/me/shop-map ", noAi: true, kind: "bugfix", tier: "2", budget: "5000", sensitive: "src/auth/**" };
    const sent = replanRequest(form);
    expect(sent).toEqual({ repo: "/home/me/shop-map", no_ai: true, kind: "bugfix", tier: 2, budget: 5000, sensitive: ["src/auth/**"] });
    expect("task" in sent).toBe(false);
    expect(sent).toEqual((({ task, ...rest }) => (void task, rest))(buildPlanRequest(form))); // exactly what making a plan sends, without the task
  });
});

describe("where a plan came from", () => {
  const origin = { from: "a".repeat(32), from_kept: true, answers_used: 2, carried_questions: 2, carried_assumptions: 1 };

  it("says what it was made from and what was carried over", () => {
    expect(originSentence(origin)).toBe(
      "Made again from the answers to an earlier plan: 2 answers were used. 2 answers and 1 decision were carried over where this plan asked or assumed the same thing word for word.",
    );
  });

  it("says plainly when nothing was carried over", () => {
    expect(originSentence({ ...origin, answers_used: 1, carried_questions: 0, carried_assumptions: 0 })).toBe(
      "Made again from the answers to an earlier plan: 1 answer was used. Nothing was carried over: this plan asks and assumes different things, so each is answered or decided again.",
    );
  });

  it("tags a plan in the list, and says when the earlier plan is gone", () => {
    expect(originTag({ from: "x", from_kept: true })).toBe("Made again from an earlier plan");
    expect(originTag({ from: "x", from_kept: false })).toBe("Made again from an earlier plan (no longer kept)");
    expect(originTag(null)).toBeNull();
  });

  it("names the event in the history", () => {
    expect(eventLine({ at: "2026-11-30T10:00:00+00:00", what: "made again" })).toMatch(/Plan made again from the answers to an earlier plan$/);
  });
});

describe("what leaves this computer when a plan is made again", () => {
  const withModel = { ...EMPTY_FORM, repo: "/home/me/shop-map" };

  it("says the answers go too, with the questions they answer, before anything is sent", () => {
    const text = replanSent(withModel);
    expect(text).toContain("Sent to the model: your request, your answers and the earlier questions they answer");
    expect(text).toContain("(not the contents)"); // and still never a file's contents
  });

  it("says the answers go even when no repository is named", () => {
    expect(replanSent(EMPTY_FORM)).toBe("Sent to the model: your request, your answers and the earlier questions they answer.");
  });

  it("says nothing is sent when no model is used", () => {
    expect(replanSent({ ...withModel, noAi: true })).toBe("Nothing is sent to a model. Only what the code can measure is planned.");
  });
});

describe("the history of a plan made again says what was carried over", () => {
  it("adds the note to the line", () => {
    expect(eventLine({ at: "2026-11-30T10:00:00+00:00", what: "made again", note: "1 answer and 1 decision were carried over from the earlier plan" })).toMatch(
      /Plan made again from the answers to an earlier plan: 1 answer and 1 decision were carried over from the earlier plan$/,
    );
  });

  it("leaves a line with no note as it was", () => {
    expect(eventLine({ at: "2026-11-30T10:00:00+00:00", what: "approved" })).toMatch(/· Approved$/);
  });
});

describe("the mark on an answer or decision that was carried over from the earlier plan", () => {
  it("shows while the box still holds what was carried", () => {
    expect(carriedMark(true, "It returns 0.", "It returns 0.")).toBe(true);
    expect(carriedMark(true, "approve", "approve")).toBe(true);
  });

  it("goes as soon as the person types something else, before it is saved: the words are theirs now", () => {
    expect(carriedMark(true, "It returns 0, always.", "It returns 0.")).toBe(false);
    expect(carriedMark(true, "reject", "approve")).toBe(false);
    expect(carriedMark(true, "", "It returns 0.")).toBe(false); // an emptied box is not the carried answer either
  });

  it("ignores spaces around the answer and a Windows line break, which the server does not keep", () => {
    expect(carriedMark(true, "  Line one\r\nline two  ", "Line one\nline two")).toBe(true);
  });

  it("never shows for something that was not carried", () => {
    expect(carriedMark(false, "It returns 0.", "It returns 0.")).toBe(false);
    expect(carriedMark(true, "x", null)).toBe(false);
  });
});
