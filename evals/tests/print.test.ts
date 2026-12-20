import { Writable } from "node:stream";
import { setImmediate } from "node:timers/promises";
import { describe, expect, test } from "vitest";
import { linePrinter } from "../src/print.ts";

type WriteCallback = (error: Error | null | undefined) => void;

/**
 * A stream that counts every `write` call, including those a failed stream drops before they reach its sink. Node
 * passes no write to the sink once one has failed, so only the calls show whether the caller stopped writing.
 */
class CountingWritable extends Writable {
  attempts = 0;

  override write(chunk: unknown, encoding?: BufferEncoding | WriteCallback, callback?: WriteCallback): boolean {
    this.attempts += 1;
    return typeof encoding === "function" ? super.write(chunk, encoding) : super.write(chunk, encoding ?? "utf8", callback);
  }
}

/** A pipe whose writes fail with `code` after `fail(code)`, as a real pipe's do once its reader has gone. */
function fakePipe() {
  const received: Array<string> = [];
  let failWith: string | undefined;
  const stream = new CountingWritable({
    write(chunk: Buffer, _encoding, callback) {
      if (failWith) {
        callback(Object.assign(new Error(`write ${failWith}`), { code: failWith }));
        return;
      }
      received.push(chunk.toString());
      callback();
    },
  });
  return { stream, received, fail: (code: string) => (failWith = code) };
}

describe("linePrinter", () => {
  test("writes each line followed by a newline, in order", async () => {
    const pipe = fakePipe();
    const { print, flushed } = linePrinter(pipe.stream);
    print('{"a":1}');
    print('{"b":2}');
    await flushed();
    expect(pipe.received.join("")).toBe('{"a":1}\n{"b":2}\n');
  });

  test("stops writing without failing once the reader closes the pipe", async () => {
    const pipe = fakePipe();
    const { print, flushed } = linePrinter(pipe.stream);
    pipe.fail("EPIPE");
    print("first");
    await setImmediate();
    print("second");
    await flushed();
    expect(pipe.stream.attempts).toBe(1);
  });

  test("reports a write error other than EPIPE once the lines are flushed", async () => {
    const pipe = fakePipe();
    const { print, flushed } = linePrinter(pipe.stream);
    pipe.fail("EIO");
    print("first");
    await expect(flushed()).rejects.toMatchObject({ code: "EIO" });
  });
});
