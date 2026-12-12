import { Writable } from "node:stream";
import { setImmediate } from "node:timers/promises";
import { describe, expect, test } from "vitest";
import { linePrinter } from "../src/print.ts";

/** A pipe whose reader can leave: writes after `close()` fail with EPIPE, as a real pipe's do. */
function fakePipe() {
  const received: Array<string> = [];
  let open = true;
  const stream = new Writable({
    write(chunk: Buffer, _encoding, callback) {
      if (!open) {
        callback(Object.assign(new Error("write EPIPE"), { code: "EPIPE" }));
        return;
      }
      received.push(chunk.toString());
      callback();
    },
  });
  return { stream, received, close: () => (open = false) };
}

describe("linePrinter", () => {
  test("writes each line followed by a newline, in order", () => {
    const pipe = fakePipe();
    const print = linePrinter(pipe.stream);
    print('{"a":1}');
    print('{"b":2}');
    expect(pipe.received.join("")).toBe('{"a":1}\n{"b":2}\n');
  });

  test("drops later lines without failing once the reader closes the pipe", async () => {
    const pipe = fakePipe();
    const print = linePrinter(pipe.stream);
    print("first");
    pipe.close();
    print("second");
    // The EPIPE arrives as an 'error' event after the write returns; unhandled, it would fail this test.
    await setImmediate();
    print("third");
    await setImmediate();
    expect(pipe.received).toEqual(["first\n"]);
  });

  test("throws a stream error other than EPIPE", () => {
    const pipe = fakePipe();
    linePrinter(pipe.stream);
    const error = Object.assign(new Error("write EIO"), { code: "EIO" });
    expect(() => pipe.stream.emit("error", error)).toThrow(error);
  });
});
