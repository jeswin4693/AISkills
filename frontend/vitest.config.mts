import { defineConfig } from "vitest/config";
import { fileURLToPath } from "node:url";

// Two kinds of unit test, told apart by the file's ending (slice BB task 5):
//   *.test.ts   logic: a plain function, in plain Node. There is no document, on purpose.
//   *.test.tsx  components and hooks: drawn, clicked and read in a DOM (jsdom, with Testing Library).
export default defineConfig({
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  test: {
    projects: [
      { extends: true, test: { name: "logic", environment: "node", include: ["src/**/*.test.ts"] } },
      { extends: true, test: { name: "components", environment: "jsdom", include: ["src/**/*.test.tsx"], setupFiles: ["src/test/dom-setup.ts"] } },
    ],
  },
});
