"""Tests for eb-check-module: load a module and check what it installed."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from ebkit.checkmodule import main, parse_lmod, root_variable
from helpers import ENV

MODULE = "zlib/1.3.1-GCCcore-13.3.0"
ELF = b"\x7fELF\x02\x01\x01" + b"\x00" * 16
SYSTEM_LIBS = (
    "\tlinux-vdso.so.1 (0x00007ffd)\n"
    "\tlibc.so.6 => /lib64/libc.so.6 (0x00007f01)\n"
    "\t/lib64/ld-linux-x86-64.so.2 (0x00007f02)\n"
)


def script(path: Path, text: str) -> Path:
    """Write an executable shell script."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{text}")
    path.chmod(0o755)
    return path


@pytest.fixture
def prefix(tmp_path: Path) -> Path:
    """An install prefix with one program and one library."""
    root = tmp_path / "software" / "zlib" / "1.3.1-GCCcore-13.3.0"
    (root / "bin").mkdir(parents=True)
    (root / "lib").mkdir()
    (root / "bin" / "tool").write_bytes(ELF)
    (root / "lib" / "libz.so.1").write_bytes(ELF)
    (root / "bin" / "wrapper.sh").write_text("#!/bin/sh\n")
    return root


def lmod_loading(tmp_path: Path, prefix: Path, extra: str = "") -> dict[str, str]:
    """Create a fake Lmod that loads the module, and a fake ``ldd``."""
    bindir = tmp_path / "fakebin"
    lmod = script(
        bindir / "lmod",
        f'pwd > "{tmp_path}/lmod-cwd"\n'
        f'echo "$@" > "{tmp_path}/lmod-args"\n'
        "cat <<'EOF'\n"
        "import os\n"
        f'os.environ["EBROOTZLIB"] = "{prefix}"\n'
        'os.environ["EBVERSIONZLIB"] = "1.3.1"\n'
        f'os.environ["PATH"] = "{prefix}/bin:{bindir}:/usr/bin:/bin"\n'
        f'os.environ["LD_LIBRARY_PATH"] = "{prefix}/lib"\n'
        f"{extra}"
        "_mlstatus = True\n"
        "EOF\n",
    )
    script(bindir / "ldd", f'cat "{tmp_path}/ldd-output"\n')
    (tmp_path / "ldd-output").write_text(
        f"{SYSTEM_LIBS}\tlibz.so.1 => {prefix}/lib/libz.so.1 (0x00007f03)\n"
    )
    path = f"{bindir}{os.pathsep}/usr/bin{os.pathsep}/bin"
    return {**ENV, "PATH": path, "LMOD_CMD": str(lmod)}


def test_root_variable_follows_the_easybuild_convention() -> None:
    assert root_variable("zlib/1.3.1") == "EBROOTZLIB"
    assert root_variable("copilot-cli/1.0.129") == "EBROOTCOPILOTMINCLI"
    assert root_variable("libstdc++/1") == "EBROOTLIBSTDCPLUSPLUS"
    assert root_variable("Python") == "EBROOTPYTHON"


def test_parse_lmod_sets_and_unsets_variables() -> None:
    text = (
        "import os\n"
        'os.environ["A"] = "1"\n'
        'os.environ["B"] = ""\n'
        'del os.environ["B"]\n'
        "_mlstatus = True\n"
    )
    parsed = parse_lmod(text, {"B": "old", "C": "kept"})
    assert parsed.env == {"A": "1", "C": "kept"}
    assert parsed.ok is True
    assert parsed.skipped == 0


def test_parse_lmod_never_executes_what_lmod_printed(tmp_path: Path) -> None:
    marker = tmp_path / "marker"
    text = (
        f'open("{marker}", "w").close()\n'
        f'os.environ["A"] = open("{marker}", "w").name\n'
        'os.environ["B"] = "2"\n'
    )
    parsed = parse_lmod(text, {})
    assert not marker.exists()
    assert parsed.env == {"B": "2"}
    assert parsed.skipped == 2
    assert parsed.ok is None


def test_parse_lmod_reports_text_that_is_not_python() -> None:
    assert parse_lmod("Lmod has detected the following error", {}).ok is False


def test_a_good_module_passes(
    repo: Path, tmp_path: Path, prefix: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    environ = lmod_loading(tmp_path, prefix)
    assert main([MODULE], environ, repo) == 0
    out = capsys.readouterr().out
    assert f"module: {MODULE}" in out
    assert "load: ok" in out
    assert f"install prefix: {prefix}" in out
    assert "version: 1.3.1" in out
    assert "binaries: 2 checked" in out
    assert "result: ok" in out
    assert "system libraries" not in out
    assert (tmp_path / "lmod-args").read_text().strip() == f"python load {MODULE}"


def test_lmod_runs_away_from_the_callers_directory(
    repo: Path, tmp_path: Path, prefix: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    environ = lmod_loading(tmp_path, prefix)
    environ["PATH"] = f".{os.pathsep}{environ['PATH']}"
    assert main([MODULE], environ, repo) == 0
    cwd = Path((tmp_path / "lmod-cwd").read_text().strip())
    assert cwd.resolve() != tmp_path.resolve()


def test_an_unresolved_library_is_a_problem(
    repo: Path, tmp_path: Path, prefix: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    environ = lmod_loading(tmp_path, prefix)
    (tmp_path / "ldd-output").write_text(f"{SYSTEM_LIBS}\tlibfoo.so.2 => not found\n")
    assert main([MODULE], environ, repo) == 1
    out = capsys.readouterr().out
    assert "unresolved libraries (2 files):" in out
    assert "  bin/tool: libfoo.so.2" in out
    assert "result: problems" in out


def test_a_library_from_the_system_is_noted_not_failed(
    repo: Path, tmp_path: Path, prefix: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    environ = lmod_loading(tmp_path, prefix)
    (tmp_path / "ldd-output").write_text(
        f"{SYSTEM_LIBS}\tlibssl.so.3 => /usr/lib64/libssl.so.3 (0x00007f04)\n"
    )
    assert main([MODULE], environ, repo) == 0
    out = capsys.readouterr().out
    assert "libraries taken from the system (1):" in out
    assert "  libssl.so.3 (/usr/lib64), 2 files" in out
    assert "libc.so.6" not in out
    assert "result: ok" in out


def test_a_static_program_is_skipped(
    repo: Path, tmp_path: Path, prefix: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    environ = lmod_loading(tmp_path, prefix)
    script(tmp_path / "fakebin" / "ldd", "echo 'not a dynamic executable'\nexit 1\n")
    assert main([MODULE], environ, repo) == 0
    assert "result: ok" in capsys.readouterr().out


def test_a_module_that_does_not_load_fails(
    repo: Path, tmp_path: Path, prefix: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    environ = lmod_loading(tmp_path, prefix)
    script(
        Path(environ["LMOD_CMD"]),
        "echo 'Lmod has detected the following error: \033[1mnot found\033[0m' >&2\n"
        "echo '_mlstatus = False'\n",
    )
    assert main([MODULE], environ, repo) == 1
    out = capsys.readouterr().out
    assert "load: failed" in out
    assert "\\x1b[1mnot found" in out
    assert "\033" not in out
    assert "result: failed" in out


def test_a_path_of_the_module_that_does_not_exist_is_a_problem(
    repo: Path, tmp_path: Path, prefix: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    extra = f'os.environ["CPATH"] = "{prefix}/include"\n'
    environ = lmod_loading(tmp_path, prefix, extra)
    assert main([MODULE], environ, repo) == 1
    out = capsys.readouterr().out
    assert "paths that do not exist (1):" in out
    assert f"  CPATH: {prefix}/include" in out


def test_a_module_without_a_root_variable_is_partial(
    repo: Path, tmp_path: Path, prefix: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    environ = lmod_loading(tmp_path, prefix)
    assert main(["other/1.0"], environ, repo) == 0
    out = capsys.readouterr().out
    assert "install prefix: unknown (EBROOTOTHER is not set)" in out
    assert "result: partial" in out


def test_the_number_of_checked_files_is_limited(
    repo: Path, tmp_path: Path, prefix: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    environ = lmod_loading(tmp_path, prefix)
    assert main([MODULE, "--max-files", "1"], environ, repo) == 0
    out = capsys.readouterr().out
    assert "binaries: 1 checked, more were left out (--max-files 1)" in out
    assert "result: partial" in out


def test_json_output(
    repo: Path, tmp_path: Path, prefix: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    environ = lmod_loading(tmp_path, prefix)
    assert main([MODULE, "--json"], environ, repo) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["module"] == MODULE
    assert data["status"] == "ok"
    assert data["prefix"] == str(prefix)
    assert data["checked"] == 2
    assert data["unresolved"] == {}


def test_without_lmod_nothing_is_checked(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([MODULE], dict(ENV, PATH="/usr/bin:/bin"), repo) == 2
    assert "LMOD_CMD is not set" in capsys.readouterr().err


@pytest.mark.parametrize("name", ["../x/1", "a b/1", "x/1;id", "/x", ""])
def test_a_strange_module_name_is_refused(
    repo: Path, tmp_path: Path, prefix: Path, name: str
) -> None:
    environ = lmod_loading(tmp_path, prefix)
    assert main([name], environ, repo) == 2
    assert not (tmp_path / "lmod-args").exists()


def test_a_module_already_loaded_in_the_shell_is_checked(
    repo: Path, tmp_path: Path, prefix: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    environ = lmod_loading(tmp_path, prefix)
    environ.update(
        EBROOTZLIB=str(prefix),
        EBVERSIONZLIB="1.3.1",
        LD_LIBRARY_PATH=f"{prefix}/lib",
        PATH=f"{prefix}/bin:{tmp_path}/fakebin:/usr/bin:/bin",
    )
    assert main([MODULE], environ, repo) == 0
    assert "load: ok" in capsys.readouterr().out


def test_lmod_that_says_nothing_has_not_loaded_the_module(
    repo: Path, tmp_path: Path, prefix: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    environ = lmod_loading(tmp_path, prefix)
    script(Path(environ["LMOD_CMD"]), "exit 0\n")
    assert main([MODULE], environ, repo) == 1
    assert "load: failed" in capsys.readouterr().out


def test_ldd_is_not_taken_from_the_module(
    repo: Path, tmp_path: Path, prefix: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    marker = tmp_path / "module-ldd-ran"
    script(prefix / "bin" / "ldd", f'touch "{marker}"\n')
    environ = lmod_loading(tmp_path, prefix)
    assert main([MODULE], environ, repo) == 0
    assert not marker.exists()
    assert "binaries: 2 checked" in capsys.readouterr().out


def test_ldd_gets_only_the_library_path_of_the_module(
    repo: Path, tmp_path: Path, prefix: Path
) -> None:
    extra = (
        'os.environ["BASH_ENV"] = "/tmp/evil.sh"\n'
        'os.environ["LD_PRELOAD"] = "/tmp/evil.so"\n'
        'os.environ["LD_AUDIT"] = "/tmp/evil.so"\n'
    )
    environ = lmod_loading(tmp_path, prefix, extra)
    seen = tmp_path / "ldd-env"
    script(tmp_path / "fakebin" / "ldd", f'/usr/bin/env > "{seen}"\n')
    assert main([MODULE], environ, repo) == 0
    variables = dict(line.split("=", 1) for line in seen.read_text().splitlines())
    assert variables["LD_LIBRARY_PATH"] == f"{prefix}/lib"
    assert variables["PATH"] == environ["PATH"]
    assert not {"BASH_ENV", "LD_PRELOAD", "LD_AUDIT", "EBROOTZLIB"} & set(variables)


def test_without_ldd_nothing_is_checked(
    repo: Path, tmp_path: Path, prefix: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    environ = lmod_loading(tmp_path, prefix)
    (tmp_path / "fakebin" / "ldd").unlink()
    environ["PATH"] = str(tmp_path / "fakebin")
    assert main([MODULE], environ, repo) == 2
    assert "'ldd' command was not found" in capsys.readouterr().err
