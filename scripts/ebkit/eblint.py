"""Static check of easyconfig files, without EasyBuild.

An easyconfig is Python code. It is parsed here and never executed, so a
file from an untrusted source can be checked safely. Values that are not
plain literals cannot be known without running the file; checks that need
them are skipped.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from ebkit.config import REPO_ROOT, ConfigError, build_env, load_config
from ebkit.robot import EASYCONFIG_NAME, INCOMPLETE, resolve, search_path
from ebkit.text import clip, escape

EXIT_FINDINGS = 1
EXIT_ERROR = 2
MAX_FILE_SIZE = 1 << 20
MAX_STYLE_LINES = 60
MAX_CODE_FINDINGS = 5
SUFFIX = ".eb"
ERROR = "error"
WARNING = "warning"

MANDATORY = ("name", "version", "homepage", "description", "toolchain")
TEXT_PARAMETERS = ("name", "version", "homepage", "description")
# Deprecated in EasyBuild 5.0, to be removed in 6.0.
DEPRECATED = {
    "parallel": "use max_parallel",
    "modextrapaths_append": "use modextrapaths",
    "allow_append_abs_path": "use modextrapaths",
    "allow_prepend_abs_path": "use modextrapaths",
}
SYSTEM_TOOLCHAIN = {"name": "system", "version": "system"}
NO_TOOLCHAIN_NAMES = ("system", "dummy")
SANITY_KEYS = {"files", "dirs"}
TEMPLATE = re.compile(r"%\(\w+\)s")
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
SIMPLE_EASYBLOCK_LINE = re.compile(
    r"""^easyblock[ \t]*=[ \t]*(['"])[A-Za-z_][A-Za-z0-9_]*\1[ \t]*(#.*)?$""",
    re.MULTILINE,
)
MISSING_MODULE = re.compile(
    r"ImportError: None of the specified modules \(([A-Za-z0-9_., -]+)\) is available"
)
COMPONENT_EASYBLOCK = re.compile(
    r"""(['"])easyblock\1[ \t]*:[ \t]*(['"])[A-Za-z_][A-Za-z0-9_]*\2"""
)
SEARCH_PATHS = ("PATH", "PYTHONPATH")
HEX = re.compile(r"[0-9a-fA-F]+")
OLDER_CHECKSUM_LENGTHS = (8, 32, 40, 128)
CODE_NODES = (
    ast.Import,
    ast.ImportFrom,
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.ClassDef,
    ast.While,
    ast.With,
    ast.Try,
)
UNSAFE_NAMES = frozenset(
    {
        "exec",
        "eval",
        "open",
        "compile",
        "__import__",
        "__builtins__",
        "getattr",
        "setattr",
        "delattr",
        "globals",
        "locals",
        "vars",
        "input",
        "breakpoint",
    }
)
SAFE_CALLS = frozenset(
    {"str", "int", "float", "bool", "len", "range", "sorted", "reversed", "min"}
    | {"max", "sum", "list", "tuple", "dict", "set", "zip", "enumerate", "any", "all"}
)
SAFE_METHODS = frozenset(
    {"join", "format", "lower", "upper", "title", "capitalize", "zfill", "split"}
    | {"rsplit", "replace", "strip", "lstrip", "rstrip", "startswith", "endswith"}
    | {"get", "items", "keys", "values", "copy", "append", "extend", "update"}
)
PLAIN_METHODS = SAFE_METHODS - {"format"}
NOT_PLAIN = (
    "not passed to eb --check-style: only files of plain assignments are, "
    "because EasyBuild executes the file"
)
STRAY_EASYBLOCK = (
    "not passed to eb --check-style: the word 'easyblock' occurs outside "
    "'easyblock = <class name>' and a dictionary key with a plain class name; "
    "EasyBuild searches the raw text for it"
)
NO_STYLE_MODULE = "EasyBuild cannot import the Python module"
PARSE_ERRORS = (SyntaxError, ValueError, RecursionError, MemoryError)
LITERAL_ERRORS = (*PARSE_ERRORS, TypeError)


class _Computed:
    """Marks a value that cannot be known without running the file."""


COMPUTED = _Computed()


@dataclass(frozen=True)
class Finding:
    """One problem found in an easyconfig file."""

    path: str
    line: int
    severity: str
    code: str
    message: str


@dataclass(frozen=True)
class Issue:
    """A finding before the file it belongs to is attached."""

    line: int
    severity: str
    code: str
    message: str


@dataclass(frozen=True)
class StyleReport:
    """Result of ``eb --check-style``: exit code and escaped output tail.

    ``unavailable`` names the Python modules EasyBuild could not import, in
    which case the style was not checked at all.
    """

    exit_code: int
    output: list[str]
    unavailable: str = ""


@dataclass(frozen=True)
class Parameters:
    """Top-level assignments of an easyconfig file."""

    values: Mapping[str, object]
    lines: Mapping[str, int]
    path: Path

    def literal(self, name: str) -> object:
        """Return the value of ``name``; None if absent or computed."""
        value = self.values.get(name)
        return None if value is COMPUTED else value

    def text(self, name: str) -> str | None:
        """Return the value of ``name`` if it is a string."""
        value = self.values.get(name)
        return value if isinstance(value, str) else None

    def line(self, name: str) -> int:
        """Return the line where ``name`` is assigned, or 1."""
        return self.lines.get(name, 1)


def main(
    argv: Sequence[str],
    environ: Mapping[str, str],
    repo_root: Path = REPO_ROOT,
) -> int:
    """Run eb-lint with ``argv`` and return its exit code."""
    args = _build_parser().parse_args(argv)
    findings: list[Finding] = []
    try:
        resolved, missing = _resolve_names(args.paths, environ, repo_root)
    except ConfigError as exc:
        print(escape(f"eb-lint: {exc}"), file=sys.stderr)
        return EXIT_ERROR
    findings.extend(Finding(name, 1, ERROR, "read", why) for name, why in missing)
    absent = {name for name, _ in missing}
    paths = [resolved.get(raw, raw) for raw in args.paths if raw not in absent]
    files = list(_expand(paths, findings))
    plain: dict[Path, str] = {}
    for path in files:
        found, text = _lint(path)
        findings.extend(found)
        if text is None:
            continue
        reason = skip_reason(text)
        if reason is None:
            plain[path] = text
        elif args.check_style:
            shown = _one_line(str(path))
            findings.append(Finding(shown, 1, WARNING, "style-skipped", reason))
    style = None
    if args.check_style and plain:
        try:
            style = check_style(plain, environ, repo_root)
        except (ConfigError, OSError) as exc:
            print(escape(f"eb-lint: {exc}"), file=sys.stderr)
            return EXIT_ERROR
    errors = sum(f.severity == ERROR for f in findings)
    warnings = len(findings) - errors
    if args.json:
        data = {
            "files": len(files),
            "errors": errors,
            "warnings": warnings,
            "findings": [asdict(f) for f in findings],
            "check_style": asdict(style) if style else None,
            "resolved": resolved,
        }
        print(json.dumps(data, indent=2))
    else:
        for name, path in resolved.items():
            print(escape(f"{name}: {path}"))
        _print_text(findings, len(files), errors, warnings, style)
    if style and style.unavailable:
        return EXIT_ERROR
    failed = errors or (args.strict and warnings) or (style and style.exit_code)
    return EXIT_FINDINGS if failed else 0


def lint_file(path: Path) -> list[Finding]:
    """Check one easyconfig file and return what is wrong with it."""
    return _lint(path)[0]


def _lint(path: Path) -> tuple[list[Finding], str | None]:
    """Return the findings of a file and its text, if it parsed."""
    shown = _one_line(str(path))
    try:
        if path.stat().st_size > MAX_FILE_SIZE:
            raise OSError(f"larger than {MAX_FILE_SIZE} bytes")
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        reason = exc.strerror if isinstance(exc, OSError) and exc.strerror else exc
        message = _one_line(f"cannot read: {reason}")
        return [Finding(shown, 1, ERROR, "read", message)], None
    issues = sorted(lint_text(text, path), key=lambda issue: issue.line)
    findings = [
        Finding(shown, i.line, i.severity, i.code, clip(_one_line(i.message)))
        for i in issues
    ]
    parsed = not any(issue.code == "syntax" for issue in issues)
    return findings, text if parsed else None


def is_plain(text: str) -> bool:
    """Tell whether an easyconfig holds nothing but plain assignments.

    Everything is refused unless listed here: assignments of constants,
    containers, names, ``+`` and ``%`` expressions and calls of a few
    builtins and methods without keyword arguments. Only such a file is
    handed to EasyBuild, which executes an easyconfig to parse it.

    EasyBuild finds ``easyblock`` by searching the raw text for a line that
    starts with the word. So the word may occur only in unindented lines
    that assign a plain class name and as a quoted dictionary key with a
    plain class name, as the components of a bundle have it, and nowhere
    else, not even in a string or a comment.
    """
    return skip_reason(text) is None


def skip_reason(text: str) -> str | None:
    """Say why an easyconfig is not plain, or return None when it is."""
    rest = COMPONENT_EASYBLOCK.sub("", SIMPLE_EASYBLOCK_LINE.sub("", text))
    if "easyblock" in rest:
        return STRAY_EASYBLOCK
    try:
        tree = ast.parse(text)
        plain = all(_plain_statement(node) for node in tree.body)
    except PARSE_ERRORS:
        plain = False
    return None if plain else NOT_PLAIN


def _plain_statement(node: ast.stmt) -> bool:
    if isinstance(node, ast.Expr):
        return isinstance(node.value, ast.Constant)
    if not isinstance(node, ast.Assign) or len(node.targets) != 1:
        return False
    target = node.targets[0]
    if not isinstance(target, ast.Name) or not _plain_name(target.id):
        return False
    if target.id == "easyblock":
        return _simple_easyblock(node.value)
    return target.id not in SAFE_CALLS and _plain_value(node.value)


def _simple_easyblock(node: ast.expr) -> bool:
    """Accept only a literal class name: a dotted one selects a module to import."""
    value = node.value if isinstance(node, ast.Constant) else None
    return isinstance(value, str) and bool(IDENTIFIER.fullmatch(value))


def _plain_name(name: str) -> bool:
    return name not in UNSAFE_NAMES and not name.startswith("__")


def _plain_value(node: ast.expr) -> bool:
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.Name):
        return _plain_name(node.id)
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return all(_plain_value(item) for item in node.elts)
    if isinstance(node, ast.Dict):
        items = [*node.keys, *node.values]
        plain = all(item is not None and _plain_value(item) for item in items)
        return plain and all(map(_plain_item, node.keys, node.values))
    if isinstance(node, ast.BinOp):
        operands = _plain_value(node.left) and _plain_value(node.right)
        return isinstance(node.op, (ast.Add, ast.Mod)) and operands
    if isinstance(node, ast.Call):
        return _plain_call(node)
    return False


def _plain_item(key: ast.expr | None, value: ast.expr) -> bool:
    """Accept an ``easyblock`` key only with a literal class name."""
    named = isinstance(key, ast.Constant) and key.value == "easyblock"
    return not named or _simple_easyblock(value)


def _plain_call(node: ast.Call) -> bool:
    func = node.func
    if isinstance(func, ast.Name):
        known = func.id in SAFE_CALLS
    elif isinstance(func, ast.Attribute):
        known = func.attr in PLAIN_METHODS and _plain_value(func.value)
    else:
        known = False
    return known and not node.keywords and all(map(_plain_value, node.args))


def lint_text(text: str, path: Path) -> Iterator[Issue]:
    """Yield the problems of an easyconfig given as text.

    ``path`` supplies the file name to compare with the parameters and the
    directory where patch files are expected.
    """
    try:
        tree = ast.parse(text)
    except PARSE_ERRORS as exc:
        line = getattr(exc, "lineno", None) or 1
        reason = getattr(exc, "msg", None) or type(exc).__name__
        yield Issue(line, ERROR, "syntax", f"not valid Python: {reason}")
        return
    params, duplicates = _parameters(tree, path)
    yield from duplicates
    for check in CHECKS:
        yield from check(params)
    yield from _check_code(tree)


def check_style(
    texts: Mapping[Path, str], environ: Mapping[str, str], repo_root: Path
) -> StyleReport:
    """Run ``eb --check-style`` on easyconfig texts with the kit environment.

    EasyBuild executes an easyconfig to parse it, so it gets private copies of
    exactly the texts that were checked, not the files they came from. It runs
    in a fresh directory, without relative search path entries and without
    checking OS dependencies, so the caller's directory and the values in the
    files do not decide what is run. Returns
    the exit code and the escaped tail of the output, with the names of the
    original files. Raises OSError when ``eb`` cannot be started.
    """
    env = _child_env({**environ, **build_env(load_config(repo_root, environ))})
    with tempfile.TemporaryDirectory(prefix="eb-lint-") as directory:
        copies = _write_copies(texts, Path(directory))
        try:
            done = subprocess.run(
                ["eb", "--check-style", "--ignore-osdeps", *copies],
                env=env,
                cwd=directory,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
        except FileNotFoundError:
            message = "--check-style needs the 'eb' command, which was not found"
            raise OSError(message) from None
    output = done.stdout
    for copy, path in copies.items():
        output = output.replace(copy, str(path))
    lines = [clip(escape(line)) for line in output.splitlines() if line.strip()]
    missing = MISSING_MODULE.search(output) if done.returncode else None
    unavailable = missing.group(1) if missing else ""
    return StyleReport(done.returncode, lines[-MAX_STYLE_LINES:], unavailable)


def _child_env(env: Mapping[str, str]) -> dict[str, str]:
    """Return ``env`` without empty or relative entries in the search paths."""
    cleaned = dict(env)
    for name in SEARCH_PATHS:
        if name in cleaned:
            entries = cleaned[name].split(os.pathsep)
            cleaned[name] = os.pathsep.join(e for e in entries if os.path.isabs(e))
    return cleaned


def _write_copies(texts: Mapping[Path, str], directory: Path) -> dict[str, Path]:
    """Write each text under its file name in a directory of its own.

    Returns the original path of every copy.
    """
    copies = {}
    for number, (path, text) in enumerate(texts.items()):
        folder = directory / str(number)
        folder.mkdir()
        copy = folder / path.name
        copy.write_text(text, encoding="utf-8")
        copies[str(copy)] = path
    return copies


def _parameters(tree: ast.Module, path: Path) -> tuple[Parameters, list[Issue]]:
    values: dict[str, object] = {}
    lines: dict[str, int] = {}
    duplicates = []
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if not isinstance(target, ast.Name):
            continue
        name = target.id
        if name in values and not name.startswith(("local_", "_")):
            message = f"{name} is assigned again; first on line {lines[name]}"
            duplicates.append(Issue(node.lineno, WARNING, "duplicate", message))
        values[name] = _value(node.value)
        lines[name] = node.lineno
    return Parameters(values, lines, path), duplicates


def _value(node: ast.expr) -> object:
    if isinstance(node, ast.Name) and node.id == "SYSTEM":
        return dict(SYSTEM_TOOLCHAIN)
    try:
        return ast.literal_eval(node)
    except LITERAL_ERRORS:
        pass
    try:
        return _sequence(node)
    except RecursionError:
        return COMPUTED


def _sequence(node: ast.expr) -> object:
    """Return a list or tuple whose computed items are marked, else the mark.

    The length of ``sources = [SOURCE_TAR_GZ]`` is known this way.
    """
    if isinstance(node, ast.List):
        return [_value(item) for item in node.elts]
    if isinstance(node, ast.Tuple):
        return tuple(_value(item) for item in node.elts)
    return COMPUTED


def _check_mandatory(params: Parameters) -> Iterator[Issue]:
    for name in MANDATORY:
        if name not in params.values:
            message = f"mandatory parameter {name} is not set"
            yield Issue(1, ERROR, "required", message)
    for name in TEXT_PARAMETERS:
        value = params.literal(name)
        if value is not None and not isinstance(value, str):
            message = f"{name} must be a string"
            yield Issue(params.line(name), ERROR, "type", message)


def _check_toolchain(params: Parameters) -> Iterator[Issue]:
    value = params.literal("toolchain")
    if value is None:
        return
    line = params.line("toolchain")
    if _toolchain(params) is None:
        message = "toolchain must be SYSTEM or a dict with name and version"
        yield Issue(line, ERROR, "type", message)
    elif isinstance(value, dict) and value.get("name") == "dummy":
        message = "the dummy toolchain was removed in EasyBuild 5; use SYSTEM"
        yield Issue(line, ERROR, "toolchain", message)


def _toolchain(params: Parameters) -> tuple[str, str] | None:
    """Return the literal toolchain name and version, if well formed."""
    value = params.literal("toolchain")
    if not isinstance(value, dict):
        return None
    name, version = value.get("name"), value.get("version")
    if not isinstance(name, str) or not isinstance(version, str):
        return None
    return name, version


def _check_filename(params: Parameters) -> Iterator[Issue]:
    name, version = params.text("name"), params.text("version")
    toolchain = _toolchain(params)
    if name is None or version is None or toolchain is None:
        return
    parts = [name, "-", params.values.get("versionprefix", ""), version]
    if toolchain[0] not in NO_TOOLCHAIN_NAMES:
        parts += ["-", toolchain[0], "-", toolchain[1]]
    parts += [params.values.get("versionsuffix", ""), SUFFIX]
    pattern = "".join(_part_pattern(part) for part in parts)
    if re.fullmatch(pattern, params.path.name):
        return
    expected = "".join(part if isinstance(part, str) else "*" for part in parts)
    message = f"file name does not match the parameters; expected {expected}"
    yield Issue(params.line("name"), ERROR, "filename", message)


def _part_pattern(part: object) -> str:
    """Return a regex for one part of the file name; a template is any text."""
    if not isinstance(part, str):
        return ".*"
    return ".+".join(re.escape(piece) for piece in TEMPLATE.split(part))


def _check_sanity_paths(params: Parameters) -> Iterator[Issue]:
    value = params.literal("sanity_check_paths")
    if value is None:
        return
    line = params.line("sanity_check_paths")
    if not isinstance(value, dict) or set(value) != SANITY_KEYS:
        message = "sanity_check_paths must be a dict with exactly files and dirs"
        yield Issue(line, ERROR, "sanity-paths", message)
    elif not value["files"] and not value["dirs"]:
        message = "sanity_check_paths needs a non-empty files or dirs"
        yield Issue(line, ERROR, "sanity-paths", message)


def _check_deprecated(params: Parameters) -> Iterator[Issue]:
    for name, advice in DEPRECATED.items():
        if name in params.values:
            message = f"{name} is deprecated in EasyBuild 5; {advice}"
            yield Issue(params.line(name), WARNING, "deprecated", message)


def _check_checksums(params: Parameters) -> Iterator[Issue]:
    yield from _check_extension_checksums(params)
    sources = params.values.get("sources", [])
    patches = params.values.get("patches", [])
    if "checksums" not in params.values:
        if sources or patches:
            line = params.line("sources" if sources else "patches")
            message = "sources or patches are listed without checksums"
            yield Issue(line, WARNING, "checksums", message)
        return
    checksums = params.literal("checksums")
    line = params.line("checksums")
    older = _older_checksums(checksums)
    if older:
        message = f"{older} checksum(s) are not SHA256, the type EasyBuild 5 uses"
        yield Issue(line, WARNING, "checksums", message)
    if "data_sources" in params.values:
        return
    if not isinstance(sources, list) or not isinstance(patches, list):
        return
    if not isinstance(checksums, list):
        return
    files = len(sources) + len(patches)
    if files != len(checksums):
        message = f"{len(checksums)} checksum(s) for {files} sources and patches"
        yield Issue(line, WARNING, "checksums", message)


def _check_extension_checksums(params: Parameters) -> Iterator[Issue]:
    extensions = params.literal("exts_list")
    if not isinstance(extensions, list):
        return
    options = [
        item
        for extension in extensions
        if isinstance(extension, tuple)
        for item in extension
        if isinstance(item, dict)
    ]
    older = sum(_older_checksums(item.get("checksums")) for item in options)
    if older:
        message = (
            f"{older} checksum(s) in exts_list are not SHA256, "
            "the type EasyBuild 5 uses"
        )
        yield Issue(params.line("exts_list"), WARNING, "checksums", message)


def _older_checksums(value: object) -> int:
    """Count the checksums in ``value`` that have the length of an older type."""
    return sum(
        1
        for text in _strings(value)
        if HEX.fullmatch(text) and len(text) in OLDER_CHECKSUM_LENGTHS
    )


def _check_hardcoded_version(params: Parameters) -> Iterator[Issue]:
    version = params.text("version")
    if version is None or len(version) < 3:
        return
    written = re.compile(rf"(?<![\d.]){re.escape(version)}(?!\.?\d)")
    for name in ("sources", "source_urls"):
        if any(written.search(text) for text in _strings(params.literal(name))):
            message = f"{name} spells out the version; use %(version)s"
            yield Issue(params.line(name), WARNING, "hardcoded-version", message)


def _check_moduleclass(params: Parameters) -> Iterator[Issue]:
    if "moduleclass" not in params.values:
        message = "moduleclass is not set; the module lands in the base class"
        yield Issue(1, WARNING, "moduleclass", message)


def _check_patches(params: Parameters) -> Iterator[Issue]:
    patches = params.literal("patches")
    if not isinstance(patches, list):
        return
    known = {
        "name": params.text("name"),
        "version": params.text("version"),
        "namelower": (params.text("name") or "").lower() or None,
    }
    for entry in patches:
        name = _patch_name(entry, known)
        if name is None or (params.path.parent / name).is_file():
            continue
        message = f"patch file {name} is not next to the easyconfig"
        yield Issue(params.line("patches"), WARNING, "patch-missing", message)


def _patch_name(entry: object, known: Mapping[str, str | None]) -> str | None:
    """Return the resolved file name of a patch entry, if it can be known."""
    if isinstance(entry, (tuple, list)) and entry:
        entry = entry[0]
    elif isinstance(entry, dict):
        entry = entry.get("name")
    if not isinstance(entry, str):
        return None
    for key, value in known.items():
        if value is not None:
            entry = entry.replace(f"%({key})s", value)
    if TEMPLATE.search(entry) or Path(entry).name != entry or entry in ("", ".", ".."):
        return None
    return entry


def _check_code(tree: ast.Module) -> Iterator[Issue]:
    found = 0
    for node in ast.walk(tree):
        what = _code_kind(node)
        if what is None:
            continue
        found += 1
        if found > MAX_CODE_FINDINGS:
            return
        message = f"{what} runs when EasyBuild parses the file; review it"
        yield Issue(getattr(node, "lineno", 1), WARNING, "code", message)


def _code_kind(node: ast.AST) -> str | None:
    """Say what in ``node`` can run code beyond plain values, if anything."""
    if isinstance(node, CODE_NODES):
        return f"a {type(node).__name__} statement"
    if isinstance(node, ast.Name) and not _plain_name(node.id):
        return f"the name {node.id}"
    if isinstance(node, ast.Attribute) and node.attr.startswith("__"):
        return f"the attribute {node.attr}"
    if isinstance(node, ast.Call):
        return _call_kind(node.func)
    return None


def _call_kind(func: ast.expr) -> str | None:
    """Say what is called, unless it is a harmless builtin or method."""
    if isinstance(func, ast.Name):
        known = func.id in SAFE_CALLS or func.id in UNSAFE_NAMES
        return None if known else f"a call of {func.id}()"
    if isinstance(func, ast.Attribute):
        return None if func.attr in SAFE_METHODS else f"a call of .{func.attr}()"
    return "a call of a computed function"


CHECKS = (
    _check_mandatory,
    _check_toolchain,
    _check_filename,
    _check_sanity_paths,
    _check_deprecated,
    _check_checksums,
    _check_hardcoded_version,
    _check_moduleclass,
    _check_patches,
)


def _one_line(text: str) -> str:
    """Escape ``text`` so that it stays on one line of the report."""
    return escape(text).replace("\n", "\\n")


def _strings(value: object) -> Iterator[str]:
    """Yield every string inside nested lists, tuples and dict values."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


def _resolve_names(
    paths: Sequence[str],
    environ: Mapping[str, str],
    repo_root: Path,
) -> tuple[dict[str, str], list[tuple[str, str]]]:
    """Map each bare name that is not a file here to the file EasyBuild takes.

    Returns the map and, for the names found nowhere, the name and the reason.
    """
    names = [p for p in paths if EASYCONFIG_NAME.fullmatch(p) and not Path(p).exists()]
    if not names:
        return {}, []
    searched = search_path(load_config(repo_root, environ), environ)
    resolved: dict[str, str] = {}
    missing: list[tuple[str, str]] = []
    for name in names:
        found = resolve(name, searched.paths)
        if found:
            resolved[name] = str(found[0])
            continue
        message = "not found in the robot search path"
        if not searched.complete:
            message += f"; {INCOMPLETE}"
        missing.append((name, message))
    return resolved, missing


def _expand(paths: Iterable[str], findings: list[Finding]) -> Iterator[Path]:
    """Yield the easyconfig files named by ``paths``, searching directories."""
    for raw in paths:
        path = Path(raw)
        if not path.is_dir():
            yield path
            continue
        found = sorted(p for p in path.rglob(f"*{SUFFIX}") if p.is_file())
        if not found:
            message = "no easyconfig files in this directory"
            findings.append(Finding(_one_line(raw), 1, ERROR, "read", message))
        yield from found


def _print_text(
    findings: Sequence[Finding],
    files: int,
    errors: int,
    warnings: int,
    style: StyleReport | None,
) -> None:
    for f in findings:
        print(f"{f.path}:{f.line}: {f.severity} [{f.code}] {f.message}")
    unchecked = style is not None and bool(style.unavailable)
    if style is not None and unchecked:
        print(f"eb --check-style: not run, {NO_STYLE_MODULE} {style.unavailable}")
    elif style is not None:
        print(f"eb --check-style: exit code {style.exit_code}")
        for line in style.output:
            print(f"  {line}")
    print(
        f"{_count(files, 'file')}, {_count(errors, 'error')}, "
        f"{_count(warnings, 'warning')}{'; style not checked' if unchecked else ''}"
    )


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="eb-lint",
        description=(
            "Check easyconfig files without EasyBuild. "
            "The files are parsed, never executed."
        ),
    )
    parser.add_argument(
        "paths", nargs="+", metavar="PATH", help="easyconfig file or directory"
    )
    parser.add_argument("--json", action="store_true", help="print JSON")
    parser.add_argument(
        "--strict", action="store_true", help="fail on warnings as well"
    )
    parser.add_argument(
        "--check-style",
        action="store_true",
        help=(
            "also run 'eb --check-style' with the kit environment; "
            "EasyBuild executes the files, so only plain assignments are passed"
        ),
    )
    return parser
