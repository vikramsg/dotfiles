import { describe, expect, test } from "vitest";
import { fillReplay } from "../src/messages.ts";
import { Replay } from "../src/models.ts";

describe("fillReplay", () => {
  const replay = Replay.parse({
    workspacePaths: ["/Users/me/repo", "/Users/me/repo/.worktrees/x"],
    messages: [
      { role: "user", content: [{ type: "text", text: "Use the skill in /Users/me/repo/.worktrees/x." }] },
      { role: "assistant", content: [{ type: "tool_use", id: "toolu_1", name: "read", input: { path: "/Users/me/repo/SKILL.md", limit: 2 } }] },
      {
        role: "user",
        content: [
          {
            type: "tool_result",
            tool_use_id: "toolu_1",
            content: [{ type: "text", text: [{ text: "<path>/Users/me/repo/SKILL.md</path>\n" }, { file: "SKILL.md", render: (content: string) => content.split("\n")[1] ?? "" }] }],
          },
        ],
      },
      { role: "system", content: "<total_tokens>1 tokens left</total_tokens>" },
    ],
  });

  test("renders each file segment from the trial's own files, puts the workspace in place of the original checkouts and keeps the rest as recorded", () => {
    const filled = fillReplay(replay, (path) => (path === "SKILL.md" ? "---\nAsk once.\n" : null), "/tmp/w");
    expect(filled).toEqual([
      { role: "user", content: [{ type: "text", text: "Use the skill in /tmp/w." }] },
      { role: "assistant", content: [{ type: "tool_use", id: "toolu_1", name: "read", input: { path: "/tmp/w/SKILL.md", limit: 2 } }] },
      { role: "user", content: [{ type: "tool_result", tool_use_id: "toolu_1", content: [{ type: "text", text: "<path>/tmp/w/SKILL.md</path>\nAsk once." }] }] },
      { role: "system", content: "<total_tokens>1 tokens left</total_tokens>" },
    ]);
  });

  test("fails when the trial's fixture lacks a named file", () => {
    expect(() => fillReplay(replay, () => null, "/tmp/w")).toThrow(/SKILL.md/);
  });
});
