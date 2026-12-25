"""Command line of eb-kit: show the configuration and run commands under it."""

from __future__ import annotations

import argparse
import json
import shlex
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from ebkit.builddir import prepare_build_dir
from ebkit.config import (
    REPO_ROOT,
    ConfigError,
    KitConfig,
    build_env,
    load_config,
)
from ebkit.robot import AMBIGUOUS, EASYCONFIG_NAME, INCOMPLETE, resolve, search_path
from ebkit.text import escape

EXIT_CONFIG_ERROR = 2
EXIT_MISSING = 1
EXIT_NOT_FOUND = 127
SIGNAL_EXIT_BASE = 128


def main(
    argv: Sequence[str],
    environ: Mapping[str, str],
    repo_root: Path = REPO_ROOT,
) -> int:
    """Run eb-kit with ``argv`` and return its exit code."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    command = [arg for arg in getattr(args, "command", [])]
    if command[:1] == ["--"]:
        command = command[1:]
    if args.action == "run" and not command:
        parser.error("run: a command is required after '--'")
    try:
        config = load_config(repo_root, environ)
        if args.action == "show":
            return handle_show(config, as_json=args.json)
        if args.action == "env":
            return handle_env(config)
        if args.action == "which":
            return handle_which(config, args.names, environ)
        return handle_run(config, command, environ)
    except ConfigError as exc:
        print(f"eb-kit: {exc}", file=sys.stderr)
        return EXIT_CONFIG_ERROR


def handle_show(config: KitConfig, as_json: bool) -> int:
    """Print the resolved configuration and the environment built from it."""
    data = _describe(config)
    if as_json:
        print(json.dumps(data, indent=2))
        return 0
    for key, value in data.items():
        if isinstance(value, dict):
            continue  # shown below as environment variables
        shown = ":".join(value) if isinstance(value, list) else value
        print(f"{key} = {shown}")
    print()
    for key, value in build_env(config).items():
        print(f"{key}={value}")
    return 0


def handle_env(config: KitConfig) -> int:
    """Print ``export`` lines for ``eval "$(eb-kit env)"``.

    The build directory is checked first, as in ``run``: an unsafe one yields
    an error and no export lines.
    """
    for key, value in checked_env(config).items():
        print(f"export {key}={shlex.quote(value)}")
    return 0


def handle_run(
    config: KitConfig, command: Sequence[str], environ: Mapping[str, str]
) -> int:
    """Run ``command`` with the kit environment and return its exit code.

    The build directory is created private first; an unsafe one stops the run.
    """
    env = {**environ, **checked_env(config)}
    try:
        code = subprocess.call(list(command), env=env)
    except FileNotFoundError:
        print(f"eb-kit: command not found: {command[0]}", file=sys.stderr)
        return EXIT_NOT_FOUND
    return SIGNAL_EXIT_BASE - code if code < 0 else code


def handle_which(
    config: KitConfig, names: Sequence[str], environ: Mapping[str, str]
) -> int:
    """Print which file EasyBuild takes for each name, and what it shadows."""
    for name in names:
        if not EASYCONFIG_NAME.fullmatch(name):
            message = f"which: not a bare easyconfig file name: {name}"
            print(escape(f"eb-kit: {message}"), file=sys.stderr)
            return EXIT_CONFIG_ERROR
    searched = search_path(config, environ)
    missing = False
    for name in names:
        found = resolve(name, searched.paths)
        state = f"ambiguous, {AMBIGUOUS}" if found.ambiguous else "not found"
        print(escape(f"{name}: {found.winner or state}"))
        for path in found.ambiguous:
            print(escape(f"  candidate: {path}"))
        for path in found.shadowed:
            print(escape(f"  shadowed: {path}"))
        missing = missing or found.winner is None
    if not searched.complete:
        print(f"eb-kit: {INCOMPLETE}", file=sys.stderr)
    return EXIT_MISSING if missing else 0


def checked_env(config: KitConfig) -> dict[str, str]:
    """Return the kit environment with the verified physical build path."""
    physical = prepare_build_dir(config.buildpath)
    return {**build_env(config), "EASYBUILD_BUILDPATH": str(physical)}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="eb-kit",
        description="Run EasyBuild and Lmod with the paths of the kit config.",
    )
    actions = parser.add_subparsers(dest="action", required=True)
    show = actions.add_parser("show", help="print the resolved configuration")
    show.add_argument("--json", action="store_true", help="print JSON")
    actions.add_parser("env", help="print export lines for the shell")
    run = actions.add_parser(
        "run", help="run a command with the kit environment: run -- CMD ..."
    )
    run.add_argument("command", nargs=argparse.REMAINDER, metavar="-- CMD ...")
    which = actions.add_parser(
        "which", help="print which easyconfig file EasyBuild takes for a name"
    )
    which.add_argument("names", nargs="+", metavar="NAME.eb")
    return parser


def _describe(config: KitConfig) -> dict[str, object]:
    return {
        "config_files": [str(path) for path in config.config_files],
        "kb_dir": str(config.kb_dir),
        "inbox_dir": str(config.inbox_dir),
        "standard_modulepath": [str(path) for path in config.standard_modulepath],
        "dev_prefix": str(config.dev_prefix),
        "sourcepath": [str(path) for path in config.sourcepath],
        "buildpath": str(config.buildpath),
        "logdir": str(config.logdir),
        "extra_robot_paths": [str(path) for path in config.extra_robot_paths],
        "easybuild_options": dict(config.easybuild_options),
        "env": build_env(config),
    }
