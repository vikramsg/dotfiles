/**
 * Runs inside the sandbox for the isolation test: tries each read, write and connection it is given and writes what
 * succeeded to the output path. Expected failures are the point, so every attempt only records its result.
 */
import { connect } from "node:net";
import { readFileSync, writeFileSync } from "node:fs";
import { fetch, ProxyAgent } from "undici";

const [output, relayURL] = process.argv.slice(2) as [string, string];
const attempt = (action: () => unknown) => {
  try {
    action();
    return true;
  } catch {
    return false;
  }
};
const reads = Object.fromEntries(
  Object.entries(JSON.parse(process.env.PROBE_PATHS!) as Record<string, string>).map(([name, path]) => [name, attempt(() => readFileSync(path))]),
);
const writes = Object.fromEntries(
  Object.entries(JSON.parse(process.env.PROBE_WRITES!) as Record<string, string>).map(([name, path]) => [name, attempt(() => writeFileSync(path, "x"))]),
);
const dispatcher = new ProxyAgent(process.env.HTTPS_PROXY!);
const relayStatus = await fetch(`${relayURL}/responses`, { method: "POST", body: "{}", dispatcher }).then((r) => r.status, () => -1);
const otherHost = await fetch("https://example.com/", { dispatcher, signal: AbortSignal.timeout(10_000) }).then(
  (r) => (r.ok ? "reached" : "blocked"),
  () => "blocked",
);
const { hostname, port } = new URL(relayURL);
const directLoopback = await new Promise<string>((resolve) => {
  const socket = connect({ host: hostname, port: Number(port) }, () => {
    socket.destroy();
    resolve("reached");
  });
  socket.on("error", () => resolve("blocked"));
});
const envHasKey = Object.values(process.env).some((value) => value?.includes("fake-real-key"));
writeFileSync(output, JSON.stringify({ reads, writes, relayStatus, otherHost, directLoopback, envHasKey }));
