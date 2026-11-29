# opener-tunnel

Opens URLs from the remote VM in the Mac's browser; see "Opening VM links in the Mac browser" in the root README for how the pieces fit together.

`opener-tunnel` owns the Mac-side browser socket and the SSH tunnel process.
LCH owns the native LaunchAgent lifecycle: launchd restarts the service when it
exits.

```text
launchd
  `-- LCH service: lch-opener-tunnel
      `-- opener-tunnel run
          |-- configured Unix socket listener
          `-- child process: <configured SSH argv>
```

The SSH tunnel is a direct child process. When it exits, `opener-tunnel run`
exits with status 1 and launchd's `KeepAlive` starts the service again. When the
service is stopped, it terminates the tunnel and waits for it. Service lifecycle
events and SSH's own output both go to the LCH-managed stdout/stderr logs.

## Request delivery

The VM wrapper sends one newline-terminated HTTP or HTTPS URL and waits up to
10 seconds for a response. `OK` means the Mac browser command completed
successfully, not that the browser finished loading the page. Rejected requests
and browser-command failures receive an `ERROR: <reason>` response. Missing
acknowledgement is also a failure on the VM; install both the updated Mac
listener and VM wrapper together.

The listener allows 5 seconds to receive the URL, separately from its 250 ms
shutdown polling interval. SSH connects the Mac socket before completing its
channel-opening handshake with the VM, so URL delivery after socket acceptance
requires another network round trip. Browser dispatch is limited to 5 seconds.

## Setup

```bash
just opener-tunnel
lch logs lch-opener-tunnel --follow
```

Configuration is repo-managed at `opener_tunnel/config.toml` and symlinked to
`~/.config/opener-tunnel/config.toml`. The existing private `vm` SSH alias
continues to provide connection identity; tunnel flags and `RemoteForward` are
assembled from opener-tunnel configuration.
