"""Read and validate the eb-kit configuration.

The configuration is the single source of paths for every script of the kit.
It is read from ``eb-kit.ini`` (defaults, tracked in git) and an optional local
file with the real cluster paths.
"""

from __future__ import annotations

import configparser
import os
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BASE_NAME = "eb-kit.ini"
LOCAL_NAME = "eb-kit.local.ini"
CONFIG_ENV_VAR = "EB_KIT_CONFIG"

ENV_SECTION = "env"
SCHEMA: Mapping[str, tuple[str, ...]] = {
    "kb": ("kb_dir", "inbox_dir"),
    "modules": ("standard_modulepath", "dev_prefix"),
    "easybuild": ("sourcepath", "buildpath", "logdir", "extra_robot_paths"),
}
# Free section: every key is the long name of an EasyBuild option.
OPTIONS_SECTION = "easybuild-options"
OPTION_NAME = re.compile(r"[a-z][a-z0-9]*(-[a-z0-9]+)*")
# Options that decide where EasyBuild writes; the kit derives them itself.
OWN_OPTIONS = frozenset(
    {
        "prefix",
        "installpath",
        "installpath-software",
        "installpath-modules",
        "repositorypath",
        "sourcepath",
        "buildpath",
        "tmp-logdir",
        "failed-install-logs-path",
        "robot-paths",
    }
)
MAY_BE_EMPTY = frozenset({"standard_modulepath", "extra_robot_paths"})
DEV_SUBDIRS = ("software", "modules", "modules/all", "ebfiles_repo")
ENV_KEYS: tuple[str, ...] = (
    "EASYBUILD_INSTALLPATH",
    "EASYBUILD_INSTALLPATH_SOFTWARE",
    "EASYBUILD_INSTALLPATH_MODULES",
    "EASYBUILD_REPOSITORYPATH",
    "EASYBUILD_SOURCEPATH",
    "EASYBUILD_BUILDPATH",
    "EASYBUILD_TMP_LOGDIR",
    "EASYBUILD_FAILED_INSTALL_LOGS_PATH",
    "EASYBUILD_ROBOT_PATHS",
    "MODULEPATH",
)


class ConfigError(Exception):
    """The configuration is missing or invalid."""


@dataclass(frozen=True)
class KitConfig:
    """Resolved paths of the kit."""

    repo_root: Path
    config_files: tuple[Path, ...]
    kb_dir: Path
    inbox_dir: Path
    standard_modulepath: tuple[Path, ...]
    dev_prefix: Path
    sourcepath: tuple[Path, ...]
    buildpath: Path
    logdir: Path
    extra_robot_paths: tuple[Path, ...]
    easybuild_options: Mapping[str, str] = field(default_factory=dict)

    @property
    def dev_modulepath(self) -> Path:
        """Directory where EasyBuild writes the modules of the dev prefix."""
        return self.dev_prefix / "modules" / "all"


def load_config(repo_root: Path, environ: Mapping[str, str]) -> KitConfig:
    """Read the configuration of the kit rooted at ``repo_root``.

    Raises ``ConfigError`` when a file is missing or malformed, a section or
    key is unknown, a referenced environment variable is not set, or the dev
    prefix overlaps a standard module path.
    """
    files = _config_files(repo_root, environ)
    parser = _new_parser()
    for path in files:
        _read_file(parser, path)
    # An empty variable counts as unset: "${env:SCRATCH}/dev" must not become "/dev".
    parser.read_dict(
        {ENV_SECTION: {k: v.replace("$", "$$") for k, v in environ.items() if v}}
    )

    def paths_of(section: str, key: str) -> tuple[Path, ...]:
        try:
            return _to_paths(_value(parser, section, key), repo_root)
        except ValueError as exc:
            raise ConfigError(f"key '{key}' in [{section}]: {exc}") from exc

    def path_of(section: str, key: str) -> Path:
        paths = paths_of(section, key)
        if len(paths) != 1:
            raise ConfigError(f"key '{key}' in [{section}] takes exactly one path")
        return paths[0]

    dev_prefix = path_of("modules", "dev_prefix")
    standard = paths_of("modules", "standard_modulepath") or tuple(
        path
        for path in _to_paths(environ.get("MODULEPATH", ""), repo_root)
        if dev_prefix not in path.parents
    )
    sourcepath = paths_of("easybuild", "sourcepath")
    if not sourcepath:
        raise ConfigError("key 'sourcepath' in [easybuild] must not be empty")
    buildpath = path_of("easybuild", "buildpath")
    logdir = path_of("easybuild", "logdir")
    written = {
        "dev_prefix": (dev_prefix, *(dev_prefix / sub for sub in DEV_SUBDIRS)),
        # EasyBuild downloads only into the first entry; the rest are read.
        "sourcepath": sourcepath[:1],
        "buildpath": (buildpath,),
        "logdir": (logdir,),
    }
    for key, paths in written.items():
        _check_separate(key, paths, standard)
    return KitConfig(
        repo_root=repo_root,
        config_files=files,
        kb_dir=path_of("kb", "kb_dir"),
        inbox_dir=path_of("kb", "inbox_dir"),
        standard_modulepath=standard,
        dev_prefix=dev_prefix,
        sourcepath=sourcepath,
        buildpath=buildpath,
        logdir=logdir,
        extra_robot_paths=paths_of("easybuild", "extra_robot_paths"),
        easybuild_options=_options(parser),
    )


def build_env(config: KitConfig) -> dict[str, str]:
    """Return the variables that point EasyBuild and Lmod at the dev prefix.

    The dev module path goes last, so a standard module wins over a dev module
    of the same name. The install subpaths and the easyconfig archive are set
    explicitly, so values inherited from the site cannot redirect writes out of
    the dev prefix. An empty trailing entry in ``EASYBUILD_ROBOT_PATHS``
    keeps the default robot search path of EasyBuild. The options of the
    ``[easybuild-options]`` section follow as ``EASYBUILD_<NAME>`` variables.
    """
    robot = "".join(f"{path}:" for path in config.extra_robot_paths)
    modulepath = (*config.standard_modulepath, config.dev_modulepath)
    values = {
        "EASYBUILD_INSTALLPATH": str(config.dev_prefix),
        "EASYBUILD_INSTALLPATH_SOFTWARE": str(config.dev_prefix / "software"),
        "EASYBUILD_INSTALLPATH_MODULES": str(config.dev_prefix / "modules"),
        "EASYBUILD_REPOSITORYPATH": str(config.dev_prefix / "ebfiles_repo"),
        "EASYBUILD_SOURCEPATH": ":".join(map(str, config.sourcepath)),
        "EASYBUILD_BUILDPATH": str(config.buildpath),
        "EASYBUILD_TMP_LOGDIR": str(config.logdir),
        "EASYBUILD_FAILED_INSTALL_LOGS_PATH": str(config.logdir / "failed"),
        "EASYBUILD_ROBOT_PATHS": robot,
        "MODULEPATH": ":".join(map(str, modulepath)),
    }
    env = {key: values[key] for key in ENV_KEYS if values[key]}
    for name, value in config.easybuild_options.items():
        env[f"EASYBUILD_{name.upper().replace('-', '_')}"] = value
    return env


def _config_files(repo_root: Path, environ: Mapping[str, str]) -> tuple[Path, ...]:
    base = repo_root / BASE_NAME
    if not base.is_file():
        raise ConfigError(f"config file not found: {base}")
    named = environ.get(CONFIG_ENV_VAR)
    if named:
        local = Path(os.path.expanduser(named))
        if not local.is_file():
            raise ConfigError(
                f"config file named by {CONFIG_ENV_VAR} not found: {local}"
            )
        return (base, local)
    local = repo_root / LOCAL_NAME
    return (base, local) if local.is_file() else (base,)


def _new_parser() -> configparser.ConfigParser:
    parser = configparser.ConfigParser(
        interpolation=configparser.ExtendedInterpolation()
    )
    parser.optionxform = str  # type: ignore[assignment,method-assign]
    return parser


def _read_file(parser: configparser.ConfigParser, path: Path) -> None:
    """Merge one file into ``parser`` after checking it against the schema."""
    own = configparser.ConfigParser(interpolation=None)
    own.optionxform = str  # type: ignore[assignment,method-assign]
    try:
        text = path.read_text(encoding="utf-8")
        own.read_string(text)
        if own.defaults():
            raise ConfigError(f"{path}: section [DEFAULT] is not allowed")
        for section in own.sections():
            if section == OPTIONS_SECTION:
                for key in own.options(section):
                    _check_option_name(key, path)
                continue
            if section not in SCHEMA:
                raise ConfigError(f"{path}: unknown section [{section}]")
            for key in own.options(section):
                if key not in SCHEMA[section]:
                    hint = (
                        f"; an EasyBuild option? move it to [{OPTIONS_SECTION}]"
                        if OPTION_NAME.fullmatch(key)
                        else ""
                    )
                    raise ConfigError(
                        f"{path}: unknown key '{key}' in [{section}]{hint}"
                    )
        parser.read_string(text)
    except (configparser.Error, OSError, ValueError) as exc:
        raise ConfigError(f"{path}: {exc}") from exc


def _check_option_name(key: str, path: Path) -> None:
    where = f"{path}: key '{key}' in [{OPTIONS_SECTION}]"
    if not OPTION_NAME.fullmatch(key):
        raise ConfigError(
            f"{where} is not an EasyBuild option name"
            " (write it as in 'eb --help', without the leading dashes)"
        )
    if key in OWN_OPTIONS:
        raise ConfigError(
            f"{where} is set by the kit; use [modules] and [easybuild] instead"
        )


def _options(parser: configparser.ConfigParser) -> dict[str, str]:
    """Return the EasyBuild options of the free section, values checked."""
    if not parser.has_section(OPTIONS_SECTION):
        return {}
    options = {}
    for key in parser.options(OPTIONS_SECTION):
        value = _value(parser, OPTIONS_SECTION, key)
        if "\n" in value:
            raise ConfigError(
                f"key '{key}' in [{OPTIONS_SECTION}] must be a single line"
            )
        options[key] = value
    return options


def _value(parser: configparser.ConfigParser, section: str, key: str) -> str:
    where = f"key '{key}' in [{section}]"
    try:
        value = parser.get(section, key).strip()
    except configparser.InterpolationMissingOptionError as exc:
        prefix = f"{ENV_SECTION}:"
        if exc.reference.startswith(prefix):
            name = exc.reference[len(prefix) :]
            raise ConfigError(
                f"{where}: environment variable {name} is not set"
            ) from exc
        raise ConfigError(f"{where}: {exc}") from exc
    except configparser.Error as exc:
        raise ConfigError(f"{where}: {exc}") from exc
    if not value and key not in MAY_BE_EMPTY:
        raise ConfigError(f"{where} must not be empty")
    return value


def _to_path(value: str, repo_root: Path) -> Path:
    """Expand ``~`` and anchor a relative path at the repository root."""
    expanded = os.path.expanduser(value)
    if expanded.startswith("~"):
        raise ValueError(f"cannot expand '{value}': unknown user")
    return Path(os.path.normpath(repo_root / expanded))


def _to_paths(value: str, repo_root: Path) -> tuple[Path, ...]:
    """Split a colon-separated list, dropping empty and repeated entries."""
    paths = (_to_path(item, repo_root) for item in value.split(":") if item.strip())
    return tuple(dict.fromkeys(paths))


def _check_separate(key: str, paths: Iterable[Path], standard: Iterable[Path]) -> None:
    """Refuse a written location that overlaps a standard module path.

    Symbolic links are followed, so a link inside the dev prefix that leads
    into a standard path is caught as well.
    """
    entries = [(entry, entry.resolve()) for entry in standard]
    if not entries:
        return
    for path in paths:
        real = path.resolve()
        for entry, std in entries:
            if real == std or std in real.parents or real in std.parents:
                raise ConfigError(
                    f"{key}: {path} overlaps the standard module path {entry}"
                )
