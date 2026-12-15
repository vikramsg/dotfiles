/** Reports the newest command once per change. */
export class Reporter {
  constructor(resume, write, now) {
    this.resume = resume;
    this.writeReport = write;
    this.now = now;
    this.wanted = null;
    this.sent = undefined;
    this.lifecycle = "running";
  }

  show(command) {
    this.wanted = command;
    if (this.lifecycle !== "running") return;
    try {
      if ((command?.key() ?? null) !== this.sent) this.write(command);
    } catch {
      // Reporting is a hint; a lost tty must not end the application.
    }
  }

  refresh() {
    this.sent = undefined;
    this.show(this.wanted);
  }

  write(command) {
    const seconds = this.now();
    this.writeReport(command ? this.resume.set(command, seconds) : this.resume.clear(seconds));
    this.sent = command?.key() ?? null;
  }

  preserve() {
    this.lifecycle = "signaled";
  }

  /** Exit handlers run synchronously; clear on a clean quit. */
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
