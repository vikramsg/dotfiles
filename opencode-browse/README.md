# Browse

Run `just opencode-browse` on macOS or Linux to install `~/.local/bin/browse` without configuring MCP. Agents use the CLI directly via the `browse` skill.

On macOS, run `just lch` first if LCH isn't set up. `just opencode-browse` also installs the persistent `lch-opencode-browse-tunnel` service. It uses non-interactive SSH to forward Mac `127.0.0.1:19989` to `vm-us` `127.0.0.1:19989`, leaving port `19988` free for the Mac's local relay. On Linux, [`zsh/.zshenv`](../zsh/.zshenv) defaults `OPENCODE_BROWSER_PORT` to `19989` so both ends match.

## One-time setup per Mac

Choose the profile for the machine running the agent. Both profiles open on the Mac.

| Macflow shortcut | Chrome profile | Run `browse pair` on | Relay address |
| --- | --- | --- | --- |
| `Cmd+Shift+1` | `chrome-browse-vm` | `vm-us` | `http://127.0.0.1:19989` |
| `Cmd+Shift+2` | `chrome-browse` | Mac | `http://127.0.0.1:19988` |

1. Open the profile with its Macflow shortcut, or launch Chrome with `--user-data-dir="$HOME/Library/Application Support/Macflow/<profile>"`, replacing `<profile>` with the name above.
2. Install the [browse extension from the Chrome Web Store](https://chromewebstore.google.com/detail/mfnicocicmmlkpjnaffgihfjhdgjkdjg).
3. Run `browse pair` on the machine listed above. In Chrome, open **Extensions → browse → Options → Pair with a code**. Set **Relay address** to the address for the profile, enter the code, and click **Connect**.

The extension and pairing persist in the Chrome profile directory across restarts.

## Useful checks

- `browse status`: check the relay and browser connection.
- `browse pair --list`: list paired browsers.
- `browse pair --revoke <browser>`: revoke a browser's pairing.
