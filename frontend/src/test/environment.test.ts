import { describe, expect, it } from "vitest";

// The other half of the guard (slice BB task 5): the logic tests (`.test.ts`) stay in a plain Node environment. A DOM that leaked into them would let a pure function
// quietly depend on a page, and would make every one of the project's logic tests slower.

describe("a logic test", () => {
  it("runs with no document and no window", () => {
    expect(typeof document).toBe("undefined");
    expect(typeof window).toBe("undefined");
  });
});
