# Browse

Run `just opencode-browse` on macOS or Linux to install `~/.local/bin/browse` without configuring MCP. Agents use the CLI directly via the `browse` skill.

## One-time setup per Mac

1. Open the dedicated Chrome profile with Macflow (`Cmd+Shift+2`) or launch Chrome with `--user-data-dir="$HOME/Library/Application Support/Macflow/chrome-browse"`.
2. Install the [browse extension from the Chrome Web Store](https://chromewebstore.google.com/detail/mfnicocicmmlkpjnaffgihfjhdgjkdjg).
3. Run `browse pair` on the machine running the agent. In Chrome, open **Extensions → browse → Options → Pair with a code**, enter the code, and click **Connect**.

The extension and pairing persist in the Chrome profile directory across restarts.

## Remote VM (`vm-us`)

Before pairing with a relay on `vm-us`, keep it bound to `127.0.0.1:19988` (the default) and forward the port from the Mac:

```sh
ssh -N -L 127.0.0.1:19988:127.0.0.1:19988 vm-us
```

With Rex connected to `vm-us`, run `rex forward open --port 19988 --url-only 19988` on the Mac instead.

For a direct connection, use `browse set hostname 0.0.0.0` on `vm-us`, or `browse install --remote` if you also want MCP setup. Use these only over a private network such as Tailscale and never expose port `19988` on a public interface. In the extension options, set **Relay address** to the VM's private address and port, then enter the pairing code.

## Useful checks

- `browse status`: check the relay and browser connection.
- `browse pair --list`: list paired browsers.
- `browse pair --revoke <browser>`: revoke a browser's pairing.
