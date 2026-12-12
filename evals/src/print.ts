import type { Writable } from "node:stream";

/**
 * Returns a function that writes one line to `stream`, for a reader such as `jq` or `head` on the other end of a pipe.
 *
 * Once the reader closes the pipe (EPIPE), later lines are dropped, so the caller still finishes its work. Any other
 * error `stream` emits is thrown, as it would be with no listener. The listener stays on `stream` for its lifetime.
 */
export function linePrinter(stream: Writable): (line: string) => void {
  let readerClosed = false;
  // Node reports a failed write as an 'error' event, which can arrive after the write returns.
  stream.on("error", (error: NodeJS.ErrnoException) => {
    if (error.code !== "EPIPE") {
      throw error;
    }
    readerClosed = true;
  });
  return (line) => {
    if (!readerClosed) {
      stream.write(`${line}\n`);
    }
  };
}
