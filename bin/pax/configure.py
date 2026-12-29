"""Turn off built-in Pax plugins and set a model's reasoning effort.

Pax keeps both only in its settings database, and its CLI cannot change them, so this
saves what `/plugins disable NAME` and `/effort VALUE` save, through Pax's own settings
store. Run it with the interpreter of the installed Pax (see the justfile), so it writes
the schema that Pax version reads. It has no uv script header: inline metadata would make
uv build a separate environment without Pax in it.
"""

import argparse
import sys
from typing import TYPE_CHECKING

from pydantic_ai_pax.config.builtins import DEFAULT_PLUGINS
from pydantic_ai_pax.config.settings_store import SettingsStore
from pydantic_ai_pax.models.model_settings import ModelSettingsForm

if TYPE_CHECKING:
    from pathlib import Path

    from pydantic_ai_pax.config import PluginSettings


class _Arguments(argparse.Namespace):
    disable: list[str]
    effort: list[str] | None


def _disable_plugins(store: SettingsStore, names: list[str], builtins: dict[str, PluginSettings]) -> None:
    saved = {plugin.id: plugin for plugin in store.plugins()}
    for name in names:
        # Keep settings someone saved for it; otherwise start from what Pax ships.
        current = saved.get(name, builtins[name])
        if not current.enabled:
            sys.stdout.write(f"{name}: already disabled\n")
            continue
        store.save_plugin(current.model_copy(update={"enabled": False}))
        sys.stdout.write(f"{name}: disabled\n")


def _set_effort(store: SettingsStore, model: str, effort: str) -> None:
    settings = store.model_settings(model)
    if settings.get("openai_reasoning_effort") == effort:
        sys.stdout.write(f"{model}: effort already {effort}\n")
        return
    # Keep the model's other saved settings.
    store.save_model_settings(model, {**settings, "openai_reasoning_effort": effort})
    sys.stdout.write(f"{model}: effort {effort}\n")


def main(argv: list[str], *, store_path: Path | None = None) -> int:
    """Validate the requested changes before opening the settings database."""
    parser = argparse.ArgumentParser(description="Turn off built-in Pax plugins and set a model's reasoning effort.")
    parser.add_argument("--disable", nargs="+", default=[], metavar="PLUGIN", help="built-in plugins to turn off")
    parser.add_argument("--effort", nargs=2, metavar=("MODEL", "EFFORT"), help="a model's reasoning effort")
    args = _Arguments()
    parser.parse_args(argv, namespace=args)

    builtins = {plugin.id: plugin for plugin in DEFAULT_PLUGINS}
    unknown = [name for name in args.disable if name not in builtins]
    if unknown:
        sys.stderr.write(f"Not built-in Pax plugins: {', '.join(unknown)}\n")
        return 1
    if args.effort is not None:
        try:
            ModelSettingsForm.model_validate({"openai_reasoning_effort": args.effort[1]})
        except ValueError:
            sys.stderr.write(f"Not a reasoning effort: {args.effort[1]}\n")
            return 1

    store = SettingsStore(store_path)
    _disable_plugins(store, args.disable, builtins)
    if args.effort is not None:
        model, effort = args.effort
        _set_effort(store, model, effort)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
