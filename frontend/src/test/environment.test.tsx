import { useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

// The guard for the component-test setup (slice BB task 5): a `.test.tsx` file runs in a DOM, so a component or a hook can be drawn, clicked and read.
// Tests in one file run in the order they are written; the second test relies on that to prove the setup file cleans up after each test.

function Counter() {
  const [n, setN] = useState(0);
  return <button onClick={() => setN(n + 1)}>clicked {n}</button>;
}

describe("a component test", () => {
  it("draws a component in a DOM and reacts to a click", () => {
    render(<Counter />);
    fireEvent.click(screen.getByRole("button"));
    expect(screen.getByRole("button").textContent).toBe("clicked 1");
  });

  it("starts on an empty page: the setup file removes what the test before it drew", () => {
    expect(document.body.innerHTML).toBe("");
  });
});
