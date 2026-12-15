/**
 * The relay's rules for the Anthropic Messages requests of a Claude Agent session, as pure functions over parsed JSON:
 * which requests are agent steps, the identity each agent step must carry, the replayed history substituted into it,
 * and the usage a response reports. A request with tools is an agent step; one without, such as a session title, is
 * auxiliary.
 */
import { isDeepStrictEqual } from "node:util";
import { z } from "zod";
import type { MessagesPrice, NativeMessage, Replay } from "./models.ts";

/** What one session's relay token allows, and the history its agent steps start from. */
export type MessagesGrant = {
  /** The API model ID every agent step must request and every response must report. */
  servedModel: string;
  /** The `output_config.effort` every agent step must send: the OpenCode variant. */
  effort: string;
  /** The Claude Code version in every agent step's `user-agent`, `claude-cli/<version> …`. */
  claudeCodeVersion: string;
  /** Models an auxiliary request may name, each priced. */
  auxiliaryModels: ReadonlyArray<string>;
  /** The session's prompt, which the history replaces in every agent step. */
  replay?: { trigger: string; history: ReadonlyArray<NativeMessage> };
};

const JsonValue = z.json();
export type Json = z.infer<typeof JsonValue>;

/** Parses JSON text; throws when it is not JSON. */
export const parseJson = (text: string): Json => JsonValue.parse(JSON.parse(text));
/** A parsed request body. */
export type Body = { [key: string]: Json };
type Message = { role?: Json; content?: Json };

export const isAgentStep = (body: Body) => Array.isArray(body.tools) && body.tools.length > 0;

const textOf = (block: Json): string | null =>
  typeof block === "object" && block !== null && !Array.isArray(block) && block.type === "text" && typeof block.text === "string" ? block.text : null;

/**
 * The blocks Claude Code put before the prompt in a user message that ends with it, such as a `<system-reminder>`
 * holding the workspace's git status; null when the message is not the prompt with only such reminders before it.
 */
function remindersBefore(message: Message | undefined, prompt: string): Array<Json> | null {
  const content = message?.content;
  if (message?.role !== "user") {
    return null;
  }
  if (typeof content === "string") {
    return content === prompt ? [] : null;
  }
  if (!Array.isArray(content) || content.length === 0 || textOf(content.at(-1) ?? null) !== prompt) {
    return null;
  }
  const reminders = content.slice(0, -1);
  return reminders.every((block) => textOf(block)?.startsWith("<system-reminder>")) ? reminders : null;
}

/** Whether a message holds the prompt as a whole text block or as its whole content. */
const holds = (message: Message | undefined, prompt: string) =>
  message?.content === prompt || (Array.isArray(message?.content) && message.content.some((block) => textOf(block) === prompt));

/**
 * A message as compared across steps: without `cache_control`, which Claude Code moves to the newest blocks of each
 * request, and with text content as a list of text blocks, since Claude Code sends a `system` message as blocks in the
 * step that adds it and as a string in later steps.
 */
function comparable(value: Json): Json {
  if (Array.isArray(value)) {
    return value.map(comparable);
  }
  if (typeof value === "object" && value !== null) {
    return Object.fromEntries(
      Object.entries(value).flatMap(([key, item]) =>
        key === "cache_control" ? [] : [[key, key === "content" && typeof item === "string" ? [{ type: "text", text: item }] : comparable(item)]],
      ),
    );
  }
  return value;
}

/** The per-turn effort of each message that sets one, in its `output_config`, as Claude Code does on a system message. */
function turnEfforts(messages: ReadonlyArray<Json>): Array<Json> {
  return messages.flatMap((message) => {
    const config = typeof message === "object" && message !== null && !Array.isArray(message) ? message.output_config : undefined;
    return typeof config === "object" && config !== null && !Array.isArray(config) && "effort" in config ? [config.effort ?? null] : [];
  });
}

/** A step to forward: the body to send, the messages as Claude Code sent them, and the thinking configuration it requested. */
export type AgentStep =
  | { kind: "forward"; body: Body; messages: Array<Json>; requested: { thinking: Json; effort: string } }
  | { kind: "refuse"; reason: string };

/**
 * Checks one agent step and, for a replay, substitutes the history for its first message. `previous` is the session's
 * last forwarded agent step's messages as Claude Code sent them; each step must extend them, so a step that dropped,
 * rewrote or summarized earlier messages, as compaction does, is refused. Claude Code's environment block, the
 * `system` message that follows the prompt in a fresh request, stays after the first message of the history, and the
 * reminders it puts before the prompt stay before that message's content, as in a fresh request; the history gets no
 * other `system` messages or reminders.
 */
export function checkAgentStep(body: Body, userAgent: string | undefined, grant: MessagesGrant, previous: ReadonlyArray<Json> | undefined): AgentStep {
  if (body.model !== grant.servedModel) {
    return { kind: "refuse", reason: `an agent step requested ${String(body.model)}, not ${grant.servedModel}` };
  }
  const config = body.output_config;
  const effort = typeof config === "object" && config !== null && !Array.isArray(config) ? config.effort : undefined;
  if (effort !== grant.effort) {
    return { kind: "refuse", reason: `an agent step sent effort ${String(effort)}, not ${grant.effort}` };
  }
  const version = userAgent?.match(/^claude-cli\/(\S+)/)?.[1];
  if (version !== grant.claudeCodeVersion) {
    return { kind: "refuse", reason: `an agent step came from Claude Code ${version ?? "(unknown)"}, not ${grant.claudeCodeVersion}` };
  }
  const messages = Array.isArray(body.messages) ? body.messages : [];
  const requested = { thinking: body.thinking ?? null, effort };
  const wrongEffort = (sent: ReadonlyArray<Json>): AgentStep | null => {
    // A per-turn effort applies until the next one, so only the last one set holds for the step's answer.
    const last = turnEfforts(sent).at(-1);
    return last === undefined || last === grant.effort ? null : { kind: "refuse", reason: `an agent step's per-turn effort is ${String(last)}, not ${grant.effort}` };
  };
  if (!grant.replay) {
    const refused = wrongEffort(messages);
    if (refused) {
      return refused;
    }
    return { kind: "forward", body, messages, requested };
  }
  const { trigger, history } = grant.replay;
  const asMessage = (item: Json | undefined): Message | undefined => (typeof item === "object" && item !== null && !Array.isArray(item) ? item : undefined);
  const reminders = remindersBefore(asMessage(messages[0]), trigger);
  if (reminders === null) {
    return { kind: "refuse", reason: "the replay prefix is missing: the agent step does not start with the session's prompt" };
  }
  if (messages.filter((item) => holds(asMessage(item), trigger)).length !== 1) {
    return { kind: "refuse", reason: "the replay prefix is duplicated: the session's prompt occurs more than once" };
  }
  if (previous && !isDeepStrictEqual(comparable(messages.slice(0, previous.length)), comparable([...previous]))) {
    return { kind: "refuse", reason: "the replay prefix is truncated: the agent step does not extend the previous step's conversation" };
  }
  const [opening, ...rest] = history;
  if (opening?.role !== "user") {
    return { kind: "refuse", reason: "the replay does not start with a user message" };
  }
  const second = messages[1];
  const environment = second !== undefined && asMessage(second)?.role === "system" ? [second] : [];
  const replayed: Array<Json> = [
    { role: "user", content: [...reminders, ...opening.content] },
    ...environment,
    ...rest,
    ...messages.slice(1 + environment.length),
  ];
  // Checked on the request as sent, since the replay's own system messages can set a per-turn effort too.
  return wrongEffort(replayed) ?? { kind: "forward", body: { ...body, messages: replayed }, messages, requested };
}

export type Usage = { model: string; input: number; output: number; cacheWrite: number; cacheRead: number };

const count = (value: Json | undefined) => (typeof value === "number" ? value : 0);

/**
 * The served model, usage and number of thinking blocks of one Messages response, streamed or not; null when it reports
 * no model, such as an error.
 */
export function responseUsage(contentType: string, text: string): { model: string; usage: Usage; thinkingBlocks: number } | null {
  const events: Array<Json> = [];
  if (contentType.includes("text/event-stream")) {
    for (const line of text.split("\n")) {
      if (line.startsWith("data:")) {
        try {
          events.push(parseJson(line.slice(5)));
        } catch {
          // A line that is not JSON carries no usage.
        }
      }
    }
  } else {
    try {
      events.push({ type: "message_start", message: parseJson(text) });
    } catch {
      return null;
    }
  }
  let model: string | undefined;
  let usage: { [key: string]: Json } = {};
  let thinkingBlocks = 0;
  const isThinking = (block: Json | undefined) =>
    typeof block === "object" && block !== null && !Array.isArray(block) && (block.type === "thinking" || block.type === "redacted_thinking");
  for (const event of events) {
    if (typeof event !== "object" || event === null || Array.isArray(event)) {
      continue;
    }
    const message = event.message;
    if (event.type === "message_start" && typeof message === "object" && message !== null && !Array.isArray(message)) {
      model = typeof message.model === "string" ? message.model : undefined;
      usage = typeof message.usage === "object" && message.usage !== null && !Array.isArray(message.usage) ? { ...message.usage } : {};
      // A response that was not streamed holds its blocks here.
      thinkingBlocks += Array.isArray(message.content) ? message.content.filter(isThinking).length : 0;
    }
    if (event.type === "content_block_start" && isThinking(event.content_block)) {
      thinkingBlocks += 1;
    }
    // A delta's usage holds cumulative counts, so later values replace earlier ones.
    if (event.type === "message_delta" && typeof event.usage === "object" && event.usage !== null && !Array.isArray(event.usage)) {
      usage = { ...usage, ...Object.fromEntries(Object.entries(event.usage).filter(([, value]) => value !== null)) };
    }
  }
  if (model === undefined) {
    return null;
  }
  return {
    model,
    thinkingBlocks,
    usage: {
      model,
      input: count(usage.input_tokens),
      output: count(usage.output_tokens),
      cacheWrite: count(usage.cache_creation_input_tokens),
      cacheRead: count(usage.cache_read_input_tokens),
    },
  };
}

/** The cost of a session's Messages usage, each response at its model's price. */
export function messagesCostUSD(usage: ReadonlyArray<Usage>, prices: Readonly<Record<string, MessagesPrice>>): number {
  return usage.reduce((sum, item) => {
    const price = prices[item.model];
    if (!price) {
      throw new Error(`no price for ${item.model}`);
    }
    return (
      sum +
      (item.input * price.inputUSDPerMillion + item.output * price.outputUSDPerMillion + item.cacheWrite * price.cacheWriteUSDPerMillion + item.cacheRead * price.cacheReadUSDPerMillion) / 1e6
    );
  }, 0);
}

type ReplayText = Extract<Replay["messages"][number]["content"][number], { type: "text" }>["text"];

/** Every string in a tool call's input passed through `map`. */
function mapStrings(value: Json, map: (text: string) => string): Json {
  if (typeof value === "string") {
    return map(value);
  }
  if (Array.isArray(value)) {
    return value.map((item) => mapStrings(item, map));
  }
  if (typeof value === "object" && value !== null) {
    return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, mapStrings(item, map)]));
  }
  return value;
}

/**
 * A replay's history for one trial in `workspace`: each file segment filled with that fixture file as the trial's
 * variant plans it, through the segment's `render`, and each of the replay's workspace paths replaced with `workspace`
 * in every text and tool call input. Throws when a named file is missing or a render fails.
 */
export function fillReplay(replay: Replay, read: (path: string) => string | null, workspace: string): Array<NativeMessage> {
  const paths = [...(replay.workspacePaths ?? [])].sort((a, b) => b.length - a.length);
  const relocate = (text: string) => paths.reduce((result, path) => result.replaceAll(path, workspace), text);
  const segment = (part: Exclude<ReplayText, string>[number]) => {
    if ("text" in part) {
      return part.text;
    }
    const content = read(part.file);
    if (content === null) {
      throw new Error(`the replay names ${part.file}, which the fixture does not have`);
    }
    return part.render ? part.render(content) : content;
  };
  const fill = (text: ReplayText) => relocate(typeof text === "string" ? text : text.map(segment).join(""));
  const textBlock = (block: { text: ReplayText }) => ({ type: "text" as const, text: fill(block.text) });
  return replay.messages.map((message): NativeMessage => {
    switch (message.role) {
      case "system":
        return {
          role: "system",
          content: typeof message.content === "string" ? fill(message.content) : message.content.map(textBlock),
          ...(message.output_config && { output_config: message.output_config }),
          ...(message.clear_at && { clear_at: message.clear_at }),
        };
      case "assistant":
        return {
          role: "assistant",
          content: message.content.map((block) => (block.type === "text" ? textBlock(block) : { ...block, input: Object.fromEntries(Object.entries(block.input).map(([key, value]) => [key, mapStrings(value, relocate)])) })),
        };
      case "user":
        return {
          role: "user",
          content: message.content.map((block) => {
            switch (block.type) {
              case "text":
                return textBlock(block);
              case "tool_result":
                return {
                  type: "tool_result",
                  tool_use_id: block.tool_use_id,
                  content: block.content.map((part) => (part.type === "text" ? textBlock(part) : part)),
                  ...(block.is_error !== undefined && { is_error: block.is_error }),
                };
              default:
                return block;
            }
          }),
        };
      default:
        return message satisfies never;
    }
  });
}
