import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// Testing Library removes what a test drew by itself only when the test runner offers global `afterEach`, and this project keeps vitest's globals off. So it is said here, once,
// for every component test (see vitest.config.mts, the "components" project).
afterEach(() => {
  cleanup();
});
