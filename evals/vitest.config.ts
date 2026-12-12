import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    projects: [
      { test: { name: "unit", include: ["tests/*.test.ts"] } },
      // Opt-in: runs the real sandbox and embedded OpenCode against a fake model. Run with `pnpm test:real`.
      { test: { name: "real", include: ["tests/real/*.test.ts"], testTimeout: 300_000 } },
    ],
  },
});
