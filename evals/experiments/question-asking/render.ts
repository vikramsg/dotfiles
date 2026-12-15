/**
 * How a replay shows a handoff file: each file segment [extract_replay.py](extract_replay.py) writes names the fixture
 * file and the view the original session had of it, which becomes a render function of the file's content, so each
 * variant's text reads as the original tool would have shown it. Each view is the extractor's own rendering, checked to
 * reproduce every local replay's historical text.
 */
import { z } from "zod";
import { FixturePath, Replay } from "../../src/models.ts";

/** The checkout the original sessions ran in; a `read` or search header names its copy of the file. */
export const checkout = "/Users/vikramsingh/Projects/Personal/dotfiles";

/** A file segment as the extractor writes it: the file and how the session saw it. */
export const ViewSegment = z.union([
  z.strictObject({ file: FixturePath, form: z.enum(["body", "whole"]) }),
  z.strictObject({ file: FixturePath, read: z.strictObject({ offset: z.int().positive().optional(), limit: z.int().positive().optional() }) }),
  z.strictObject({ file: FixturePath, search: z.strictObject({ pattern: z.string(), caseSensitive: z.boolean() }) }),
  z.strictObject({
    file: FixturePath,
    grep: z.strictObject({ pattern: z.string(), syntax: z.enum(["basic", "extended"]), ignoreCase: z.boolean(), lineNumbers: z.boolean(), after: z.int().nonnegative() }),
    head: z.int().positive().optional(),
  }),
  z.strictObject({ file: FixturePath, lines: z.strictObject({ start: z.int().positive(), end: z.int().positive() }) }),
]);
export type ViewSegment = z.infer<typeof ViewSegment>;

const linesOf = (text: string) => (text.endsWith("\n") ? text.slice(0, -1) : text).split("\n");
const joinLines = (lines: ReadonlyArray<string>) => lines.map((line) => `${line}\n`).join("");
const head = (text: string, count: number | undefined) => (count === undefined ? text : joinLines(linesOf(text).slice(0, count)));

/** What the skill tool shows of a skill file: the file without its front matter, trimmed. */
function skillBody(text: string): string {
  const body = text.startsWith("---\n") ? text.slice(text.indexOf("\n---\n", 4) + 5) : text;
  return body.trim();
}

/** A grep basic regular expression as a JavaScript one: `\|`, `\(`, `\)`, `\+`, `\?`, `\{`, `\}` are operators, bare ones literal. */
export function basicRegExp(pattern: string): string {
  let out = "";
  for (let i = 0; i < pattern.length; i++) {
    const c = pattern[i] ?? "";
    const next = pattern[i + 1];
    if (c === "\\" && next !== undefined && "|()+?{}".includes(next)) {
      out += next;
      i++;
    } else {
      out += "|()+?{}".includes(c) ? `\\${c}` : c;
    }
  }
  return out;
}

/** The render function of a segment's view. */
export function renderOf(segment: ViewSegment): (content: string) => string {
  const absolute = `${checkout}/${segment.file}`;
  if ("form" in segment) {
    return segment.form === "body" ? skillBody : (content) => content;
  }
  if ("read" in segment) {
    // OpenCode's `read` output: numbered lines from `offset`, at most `limit`, and where to continue when cut short.
    const { offset = 1, limit = 2000 } = segment.read;
    return (content) => {
      const lines = linesOf(content);
      const shown = lines.slice(offset - 1, offset - 1 + limit);
      const end = offset + shown.length - 1;
      const more = end < lines.length ? `\n[Output truncated. Continue reading with offset: ${end + 1}]` : "";
      return `Read file ${absolute}, lines ${offset}-${end}\n${shown.map((line, i) => `${offset + i}: ${line}`).join("\n")}${more}`;
    };
  }
  if ("search" in segment) {
    // OpenCode's `grep` tool output for one file.
    const pattern = new RegExp(segment.search.pattern, segment.search.caseSensitive ? "" : "i");
    return (content) => {
      const found = linesOf(content).flatMap((line, i) => (pattern.test(line) ? [`  Line ${i + 1}: ${line}`] : []));
      return found.length === 0 ? "No files found" : `Found ${found.length} matches\n${absolute}:\n${found.join("\n\n")}\n`;
    };
  }
  if ("grep" in segment) {
    // `grep [-E] [-i] [-n] [-A after]`, then `head`; groups of context lines that do not touch are separated by `--`.
    const { grep } = segment;
    const pattern = new RegExp(grep.syntax === "extended" ? grep.pattern : basicRegExp(grep.pattern), grep.ignoreCase ? "i" : "");
    return (content) => {
      const lines = linesOf(content);
      const hits = new Set(lines.flatMap((line, i) => (pattern.test(line) ? [i] : [])));
      const shown = [...new Set([...hits].flatMap((i) => Array.from({ length: Math.min(lines.length, i + grep.after + 1) - i }, (_, k) => i + k)))].sort((a, b) => a - b);
      const out: Array<string> = [];
      shown.forEach((j, index) => {
        const previous = shown[index - 1];
        if (grep.after > 0 && previous !== undefined && j > previous + 1) {
          out.push("--");
        }
        out.push(grep.lineNumbers ? `${j + 1}${hits.has(j) ? ":" : "-"}${lines[j] ?? ""}` : (lines[j] ?? ""));
      });
      return head(joinLines(out), segment.head);
    };
  }
  // `sed -n start,endp`.
  const { start, end } = segment.lines;
  return (content) => joinLines(linesOf(content).slice(start - 1, end));
}

const NativeText = z
  .union([z.string(), z.array(z.union([z.strictObject({ text: z.string() }), ViewSegment])).min(1)])
  .transform((text) => (typeof text === "string" ? text : text.map((part) => ("text" in part ? part : { file: part.file, render: renderOf(part) }))));
const TextBlock = z.strictObject({ type: z.literal("text"), text: NativeText });
const Image = z.looseObject({ type: z.literal("image") });
const ToolResult = z.strictObject({ type: z.literal("tool_result"), tool_use_id: z.string(), content: z.array(z.union([TextBlock, Image])), is_error: z.boolean().optional() });
const Content = z.union([z.string(), z.array(z.union([TextBlock, Image, ToolResult, z.looseObject({ type: z.literal("tool_use") })]))]);

/**
 * A local native replay, `{messages, workspacePaths}` as the extractor writes it, as the runner's {@link Replay}, with
 * each file segment's view made its render function.
 */
export function replayOf(native: unknown): Replay {
  const Native = z.strictObject({ messages: z.array(z.looseObject({ role: z.string(), content: Content })), workspacePaths: z.array(z.string()) });
  return Replay.parse(Native.parse(native));
}
