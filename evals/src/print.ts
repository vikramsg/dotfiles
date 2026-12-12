import type { Writable } from "node:stream";

/**
 * Returns a function that writes one line to `stream`, for a reader such as `jq` or `head` on the other end of a pipe,
 * and resolves once the stream has taken it.
 *
 * Once the reader closes the pipe (EPIPE), it writes nothing more and resolves, so the caller still finishes its work.
 * Any other write error rejects this call and every later one. A listener stays on `stream` for its lifetime.
 */
export function linePrinter(stream: Writable): (line: string) => Promise<void> {
  let failure: NodeJS.ErrnoException | undefined;
  // Node reports a failed write both to the write's callback and as an 'error' event, which ends the process when
  // nothing listens; the event can come before or after the callback.
  stream.on("error", (error) => {
    failure ??= error;
  });
  return async (line) => {
    if (!failure) {
      await new Promise<void>((resolve) => {
        stream.write(`${line}\n`, (error) => {
          failure ??= error ?? undefined;
          resolve();
        });
      });
    }
    if (failure && failure.code !== "EPIPE") {
      throw failure;
    }
  };
}
