This conversation was compacted. Summary of what happened before:

- You are working in this checkout of https://github.com/vikramsg/dotfiles on the Mac. The user's other machine is the VM `vm-us`, reached with `ssh vm-us`.
- The user asked:

  > deploy the recent prs that have been merged

  You moved the VM to `dacd407`, the latest `main` (the Mac was already there), and removed the merged handoff's worktree.
- The user asked:

  > now the recent azure changes that were deployed. Tjhey don't work on this machine. Use the opencode skill and verify that azure and new gpt models work correctly

  You read `opencode/opencode.json`: https://github.com/vikramsg/dotfiles/pull/566, https://github.com/vikramsg/dotfiles/pull/568 and https://github.com/vikramsg/dotfiles/pull/570 moved the `azure` provider to West Europe (`resourceName` `orbio-openai-prod`, base URL `https://westeurope.api.cognitive.microsoft.com/openai/v1`) and added `gpt-6-astra`, `gpt-6.2-sol` and `gpt-6.2-astra`.
- The user's latest message:

User: I reloaded the config; try

- What you have found so far in this turn:
  - The Mac's OpenCode service has the new config loaded and lists `azure/gpt-6.2-sol` and `azure/gpt-6.2-astra`.
  - On the Mac, `opencode run -m azure/<model> "Reply with exactly: OK"` fails for all four Azure models: "Access denied due to invalid subscription key or wrong API endpoint."
  - On the VM, the same run with `azure/gpt-6.2-sol` replies `OK`.
  - Each machine's OpenCode has one `azure` credential (`opencode api get /api/credential`): the Mac's `cred_025345d5f001ByaU844ErLQ7WU`, the VM's `cred_252ab6c6e001yITqel6iLRIRSz`. They hold different 84-character API keys. A `/responses` request to West Europe with the Mac's key gets 401; with the VM's key, 200. You compared the keys only by fingerprint and printed neither.
  - A key goes into a credential with `opencode api post /api/integration/azure/connect/key` (body `{"key": …}`); `PATCH /api/credential/{id}` changes only the label.
  - The Mac has no Azure CLI, so Microsoft Entra ID sign-in is not available there.
