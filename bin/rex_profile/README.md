# rex-profile

Sets up, opens and removes Rex profiles, each a Rex server of its own. What a profile is and how to use it is in `rex/README.md`.

```sh
just rex-profile                             # install into ~/.local/bin
just --justfile bin/rex_profile/justfile test
just --justfile bin/rex_profile/justfile check
```

It is installed editable: `cli.py` passes the repository's `rex/init.lua` to every profile server from its own path, so a copied install would point servers at the wrong config.

- `profiles.py` does the work: it checks a profile's socket, starts its server with Rex's own `server start`, opens the app and removes the profile's directory, under one lock in `~/.local/state/rex-profile/.lock`.
- `cli.py` is the typer command line; it reads the home directory, `rex` on `PATH` and the environment once, before each command.

The tests run setup, open and remove against a fake `rex` (`tests/fake_rex.py`) that listens on real Unix sockets and writes Rex's runtime record, so they cover the socket checks, the lock and the commands passed to `rex` and the app. They don't start a real Rex server or open the app.
