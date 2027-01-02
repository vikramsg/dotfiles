# Browse

Run `just opencode-browse` on macOS or Linux to install `~/.local/bin/browse` without configuring MCP. Agents use the CLI directly via the `browse` skill.

On macOS, run `just lch` first if LCH isn't set up. `just opencode-browse` also installs the persistent `lch-opencode-browse-tunnel` service. It uses non-interactive SSH to forward Mac `127.0.0.1:19989` to `vm-us` `127.0.0.1:19988`, leaving port `19988` free for the Mac's local relay.

## One-time setup per Mac

1. Open the `chrome-browse` profile with Macflow (`Cmd+Shift+2`) or launch Chrome with `--user-data-dir="$HOME/Library/Application Support/Macflow/chrome-browse"`.
2. Install the [browse extension from the Chrome Web Store](https://chromewebstore.google.com/detail/mfnicocicmmlkpjnaffgihfjhdgjkdjg).
3. Run `browse pair` on the machine running the agent. In Chrome, open **Extensions → browse → Options → Pair with a code**. For `vm-us`, set **Relay address** to `http://127.0.0.1:19989`. Enter the code and click **Connect**.

The extension and pairing persist in the Chrome profile directory across restarts.

## Useful checks

- `browse status`: check the relay and browser connection.
- `browse pair --list`: list paired browsers.
- `browse pair --revoke <browser>`: revoke a browser's pairing.
