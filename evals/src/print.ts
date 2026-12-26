import type { Writable } from "node:stream";

/**
 * Writes lines to `stream` for a reader such as `jq` or `head` on the other end of a pipe, without waiting for it.
 *
 * `print` queues a line and returns at once, so a slow reader never holds up the caller. Once a write fails, later lines
 * are dropped. `flushed` waits for the queued lines and then throws the failure, unless it was EPIPE: the reader closing
 * the pipe early is not an error. A listener stays on `stream` for its lifetime.
 */
export function linePrinter(stream: Writable): { print: (line: string) => void; write: (text: string) => void; flushed: () => Promise<void> } {
  let failure: NodeJS.ErrnoException | undefined;
  let written = Promise.resolve();
  // Node reports a failed write both to the write's callback and as an 'error' event, which ends the process when
  // nothing listens; the event can come before or after the callback.
  stream.on("error", (error) => {
    failure ??= error;
  });
  const write = (text: string) => {
    if (!failure) {
      written = new Promise((resolve) => {
        stream.write(text, (error) => {
          failure ??= error ?? undefined;
          resolve();
        });
      });
    }
  };
  return {
    print: (line) => write(`${line}\n`),
    write,
    flushed: async () => {
      // A stream completes writes in order, so the last one settling means all have.
      await written;
      if (failure && failure.code !== "EPIPE") {
        throw failure;
      }
    },
  };
}
