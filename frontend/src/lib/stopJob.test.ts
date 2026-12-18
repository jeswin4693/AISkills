import { describe, expect, it } from "vitest";
import { STOPPED_BUILD_SENTENCE, STOPPED_RUN_SENTENCE, STOPPED_SCAN_SENTENCE } from "./stopJob";

describe("the words for a stopped build, run and scan (slice CK)", () => {
  // The server writes these (backend/skillforge/builder/job_stops.py) and the page uses them as they are when the server's own are missing: the two must be the same words.
  it("are exactly the server's sentences", () => {
    expect(STOPPED_BUILD_SENTENCE).toBe("You stopped this build before it finished. Nothing it made is kept.");
    expect(STOPPED_RUN_SENTENCE).toBe("You stopped this run before it finished. No ideas were kept.");
    expect(STOPPED_SCAN_SENTENCE).toBe("You stopped this scan before it finished. Nothing it found is shown, because part of a scan is not a scan.");
  });

  it("never say failed: stopping is the person's own act", () => {
    for (const words of [STOPPED_BUILD_SENTENCE, STOPPED_RUN_SENTENCE, STOPPED_SCAN_SENTENCE]) {
      expect(words.toLowerCase()).not.toMatch(/fail|did not finish/);
    }
  });
});
