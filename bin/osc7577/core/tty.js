/** Reports the newest command, optionally waiting for a renderer to finish its frame. */
export class Reporter {
  constructor(resume, write, now, beforeWrite) {
    this.resume = resume;
    this.writeReport = write;
    this.now = now;
    this.beforeWrite = beforeWrite;
    this.wanted = null;
    this.sent = undefined;
    this.pending = null;
    this.lifecycle = "running";
  }

  show(command) {
    this.wanted = command;
    if (this.lifecycle !== "running") return Promise.resolve();
    if (!this.beforeWrite) {
      try {
        if ((command?.key() ?? null) !== this.sent) this.write(command);
      } catch {
        // Reporting is a hint; a lost tty must not end the application.
      }
      return Promise.resolve();
    }
    if (!this.pending) {
      this.pending = this.flush().then((completed) => {
        this.pending = null;
        // A show() microtask may run after flush finishes but before this settlement callback.
        if (completed && this.lifecycle === "running" && (this.wanted?.key() ?? null) !== this.sent) {
          return this.show(this.wanted);
        }
      });
    }
    return this.pending;
  }

  refresh() {
    this.sent = undefined;
    return this.show(this.wanted);
  }

  async flush() {
    try {
      while (this.lifecycle === "running" && (this.wanted?.key() ?? null) !== this.sent) {
        await this.beforeWrite();
        if (this.lifecycle !== "running") break;
        // Read after idle: a route change or plugin reload can supersede the queued command.
        if ((this.wanted?.key() ?? null) !== this.sent) this.write(this.wanted);
      }
      return true;
    } catch {
      // The terminal or renderer is gone. A later refresh may try again.
      return false;
    }
  }

  write(command) {
    const seconds = this.now();
    this.writeReport(command ? this.resume.set(command, seconds) : this.resume.clear(seconds));
    this.sent = command?.key() ?? null;
  }

  preserve() {
    this.lifecycle = "signaled";
  }

  detach() {
    return this.show(null);
  }

  /** Exit handlers cannot wait for a renderer; clear synchronously on a clean quit. */
  quit() {
    if (this.lifecycle !== "running") return;
    try {
      if (this.sent !== null) this.write(null);
    } finally {
      this.lifecycle = "closed";
    }
  }

  /** Attach common process handlers; the caller removes them when releasing its tty. */
  arm(owner) {
    const handlers = [];
    for (const signal of ["SIGHUP", "SIGTERM"]) {
      const mark = () => {
        this.preserve();
        if (owner.listenerCount(signal) === 1) {
          owner.removeListener(signal, mark);
          owner.kill(owner.pid, signal);
        }
      };
      owner.prependListener(signal, mark);
      handlers.push([signal, mark]);
    }
    const continued = () => this.refresh();
    const exited = (code) => {
      if (code !== 0) return this.preserve();
      try {
        this.quit();
      } catch {
        // The tty may have closed before the process.
      }
    };
    owner.on("SIGCONT", continued);
    owner.on("exit", exited);
    handlers.push(["SIGCONT", continued], ["exit", exited]);
    return () => {
      for (const [event, handler] of handlers) owner.removeListener(event, handler);
    };
  }
}
