# rex-profile

Manages Rex profiles, each with a Rex server of its own. See [Profiles](../../rex/README.md#profiles) for usage.

```sh
just rex-profile                             # install into ~/.local/bin
just --justfile bin/rex_profile/justfile test
just --justfile bin/rex_profile/justfile check
```

It is installed editable: `cli.py` passes the repository's `rex/init.lua` to every profile server from its own path, so a copied install would point servers at the wrong config.

- `profiles.py` checks profile sockets and uses Rex's own `server start` and `server stop` commands. Changes to servers and profile directories share one lock in `~/.local/state/rex-profile/.lock`.
- `cli.py` is the typer command line; it reads the home directory, `rex` on `PATH` and the environment once, before each command.

The tests use a fake `rex` (`tests/fake_rex.py`) that listens on real Unix sockets and writes Rex's runtime record. They cover the server lifecycle, socket checks, lock and app launch arguments without starting a real Rex server or opening the app.
