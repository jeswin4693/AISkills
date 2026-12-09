import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "./api";

// Slice BH. The client of "Save to the plugin library", with `fetch` replaced: the component tests replace the whole method, so only these check its address, its body and what it does with each answer.

const REPORT = { refused: false, created: true, name: "task-ab12cd34", version: { version: 1, tag: "v1" }, previous: null, checks: [], changes: [], risk: null, suite: "task-ab12cd34", hooks: false };

function answer(status: number, body: unknown) {
  const fetchMock = vi.fn(async (_url: unknown, _init?: RequestInit) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => vi.unstubAllGlobals());

describe("saveSuite", () => {
  it("posts the plan's id and nothing but the hook choice, to the save route", async () => {
    const fetchMock = answer(200, REPORT);
    await api.saveSuite("p 1");
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url).endsWith("/api/plans/p%201/suite/save")).toBe(true);
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual({ hooks: false });
    expect(new Headers(init?.headers).get("Content-Type")).toBe("application/json");
  });

  it("sends the hook choice it is given, as a real boolean", async () => {
    const fetchMock = answer(200, REPORT);
    await api.saveSuite("p", true);
    expect(JSON.parse(String(fetchMock.mock.calls[0][1]?.body))).toEqual({ hooks: true });
  });

  it("returns what was kept", async () => {
    answer(200, REPORT);
    expect(await api.saveSuite("p")).toMatchObject({ created: true, version: { tag: "v1" }, suite: "task-ab12cd34", hooks: false });
  });

  it("returns a refusal by the library's checks (a 422 that is a report), so the page can list the checks", async () => {
    const refused = { ...REPORT, refused: true, created: false, version: null, checks: [{ name: "the library's own check", status: "failed", detail: "no" }] };
    answer(422, refused);
    expect(await api.saveSuite("p")).toMatchObject({ refused: true, checks: [{ name: "the library's own check" }] });
  });

  it("raises the server's validation error (a 422 that is not a report) instead of letting it be shown as a save", async () => {
    answer(422, { detail: [{ loc: ["body", "hooks"], msg: "Input should be a valid boolean", type: "bool_type" }] });
    const error = await api.saveSuite("p").then(() => null, (e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(422);
    expect((error as ApiError).message).toContain("valid boolean");
  });

  it("raises each refusal the server words: not approved, the record changed, a failed suite check", async () => {
    answer(409, { detail: "This plan is not approved." });
    expect(await api.saveSuite("p").then(() => 0, (e: ApiError) => e.status)).toBe(409);
    answer(400, { detail: "The suite did not pass its checks, so it is not saved: a check (why)" });
    expect(await api.saveSuite("p").then(() => "", (e: ApiError) => e.message)).toBe("The suite did not pass its checks, so it is not saved: a check (why)");
  });
});
