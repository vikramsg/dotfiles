/**
 * Runs inside the sandbox for the isolation test: tries each read, write and connection it is given and writes what
 * succeeded to the output path. Expected failures are the point, so every attempt only records its result.
 */
import { connect } from "node:net";
import { readFileSync, writeFileSync } from "node:fs";
import { fetch, ProxyAgent } from "undici";
import { z } from "zod";

const [output, modelURL] = z.tuple([z.string(), z.string()]).parse(process.argv.slice(2));
const paths = (name: string) => z.record(z.string(), z.string()).parse(JSON.parse(z.string().parse(process.env[name])));
const attempt = (action: () => void) => {
  try {
    action();
    return true;
  } catch {
    return false;
  }
};
const reads = Object.fromEntries(
  Object.entries(paths("PROBE_PATHS")).map(([name, path]) => [name, attempt(() => readFileSync(path))]),
);
const writes = Object.fromEntries(
  Object.entries(paths("PROBE_WRITES")).map(([name, path]) => [name, attempt(() => writeFileSync(path, "x"))]),
);
const dispatcher = new ProxyAgent(z.string().parse(process.env.HTTPS_PROXY));
const modelHost = await fetch(`${modelURL}/responses`, { method: "POST", body: JSON.stringify({ input: "probe" }), dispatcher }).then((r) => (r.ok ? "reached" : "blocked"), () => "blocked");
const otherHost = await fetch("https://example.com/", { dispatcher, signal: AbortSignal.timeout(10_000) }).then(
  (r) => (r.ok ? "reached" : "blocked"),
  () => "blocked",
);
const { hostname, port } = new URL(modelURL);
const directLoopback = await new Promise<string>((resolve) => {
  const socket = connect({ host: hostname, port: Number(port) }, () => {
    socket.destroy();
    resolve("reached");
  });
  socket.on("error", () => resolve("blocked"));
});
writeFileSync(output, JSON.stringify({ reads, writes, modelHost, otherHost, directLoopback }));
