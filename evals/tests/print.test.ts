import { Writable } from "node:stream";
import { describe, expect, test, vi } from "vitest";
import { linePrinter } from "../src/print.ts";

/** A pipe whose writes fail with `code` after `fail(code)`, as a real pipe's do once its reader has gone. */
function fakePipe() {
  const received: Array<string> = [];
  let failWith: string | undefined;
  const stream = new Writable({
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
    const print = linePrinter(pipe.stream);
    await print('{"a":1}');
    await print('{"b":2}');
    expect(pipe.received.join("")).toBe('{"a":1}\n{"b":2}\n');
  });

  test("stops writing without failing once the reader closes the pipe", async () => {
    const pipe = fakePipe();
    const print = linePrinter(pipe.stream);
    const write = vi.spyOn(pipe.stream, "write");
    pipe.fail("EPIPE");
    await print("first");
    await print("second");
    expect(write).toHaveBeenCalledTimes(1);
  });

  test("rejects a write error other than EPIPE", async () => {
    const pipe = fakePipe();
    const print = linePrinter(pipe.stream);
    pipe.fail("EIO");
    await expect(print("first")).rejects.toMatchObject({ code: "EIO" });
    await expect(print("second")).rejects.toMatchObject({ code: "EIO" });
  });
});
