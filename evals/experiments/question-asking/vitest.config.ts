import { defineConfig } from "vitest/config";

export default defineConfig({
  test: { include: ["experiments/question-asking/experiment.test.ts"] },
});
