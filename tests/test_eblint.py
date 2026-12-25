"""Tests for the static check of easyconfig files."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from ebkit.eblint import Finding, lint_file, main
from helpers import ENV

SHA256 = "9a93b2b7dfdac77ceba5a558a580e74667dd6fede4585b91eefb60f03b72df23"
GOOD = f"""\
easyblock = 'ConfigureMake'

name = 'zlib'
version = '1.3.1'

homepage = 'https://www.zlib.net/'
description = "Compression library"

toolchain = {{'name': 'GCCcore', 'version': '13.3.0'}}

source_urls = ['https://zlib.net/fossils/']
sources = [SOURCELOWER_TAR_GZ]
checksums = ['{SHA256}']

sanity_check_paths = {{
    'files': ['lib/libz.a'],
    'dirs': [],
}}

moduleclass = 'lib'
"""
GOOD_NAME = "zlib-1.3.1-GCCcore-13.3.0.eb"


def write_eb(directory: Path, text: str = GOOD, name: str = GOOD_NAME) -> Path:
    """Write an easyconfig file and return its path."""
    path = directory / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def codes(findings: list[Finding], severity: str = "") -> list[str]:
    """Return the codes of the findings, optionally of one severity."""
    return [f.code for f in findings if not severity or f.severity == severity]


def test_clean_file_has_no_findings(tmp_path: Path) -> None:
    assert lint_file(write_eb(tmp_path)) == []


def test_main_reports_a_clean_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main([str(write_eb(tmp_path))], ENV, tmp_path)
    assert code == 0
    assert capsys.readouterr().out.strip() == "1 file, 0 errors, 0 warnings"


def test_syntax_error_is_reported_with_its_line(tmp_path: Path) -> None:
    path = write_eb(tmp_path, GOOD.replace("version = '1.3.1'", "version = '1.3.1"))
    (finding,) = lint_file(path)
    assert (finding.code, finding.severity, finding.line) == ("syntax", "error", 4)


@pytest.mark.parametrize(
    "field", ["name", "version", "homepage", "description", "toolchain"]
)
def test_missing_mandatory_parameter(tmp_path: Path, field: str) -> None:
    lines = [line for line in GOOD.splitlines() if not line.startswith(f"{field} =")]
    findings = lint_file(write_eb(tmp_path, "\n".join(lines) + "\n"))
    required = [f for f in findings if f.code == "required"]
    assert len(required) == 1
    assert field in required[0].message
    assert required[0].severity == "error"


def test_name_must_be_a_string(tmp_path: Path) -> None:
    path = write_eb(tmp_path, GOOD.replace("name = 'zlib'", "name = 5"))
    assert "type" in codes(lint_file(path), "error")


def test_toolchain_needs_name_and_version(tmp_path: Path) -> None:
    text = GOOD.replace("{'name': 'GCCcore', 'version': '13.3.0'}", "{'name': 'GCC'}")
    assert "type" in codes(lint_file(write_eb(tmp_path, text)), "error")


def test_dummy_toolchain_is_an_error(tmp_path: Path) -> None:
    text = GOOD.replace(
        "{'name': 'GCCcore', 'version': '13.3.0'}",
        "{'name': 'dummy', 'version': 'dummy'}",
    )
    findings = lint_file(write_eb(tmp_path, text, "zlib-1.3.1.eb"))
    assert codes(findings, "error") == ["toolchain"]


@pytest.mark.parametrize(
    "toolchain", ["SYSTEM", "{'name': 'system', 'version': 'system'}"]
)
def test_system_toolchain_has_no_part_in_the_file_name(
    tmp_path: Path, toolchain: str
) -> None:
    text = GOOD.replace("{'name': 'GCCcore', 'version': '13.3.0'}", toolchain)
    assert lint_file(write_eb(tmp_path, text, "zlib-1.3.1.eb")) == []
    assert codes(lint_file(write_eb(tmp_path, text))) == ["filename"]


def test_file_name_must_match_the_parameters(tmp_path: Path) -> None:
    (finding,) = lint_file(write_eb(tmp_path, name="zlib-1.3.0-GCCcore-13.3.0.eb"))
    assert (finding.code, finding.severity) == ("filename", "error")
    assert GOOD_NAME in finding.message


def test_file_name_includes_prefix_and_suffix(tmp_path: Path) -> None:
    text = GOOD + "versionprefix = 'v'\nversionsuffix = '-static'\n"
    good = write_eb(tmp_path, text, "zlib-v1.3.1-GCCcore-13.3.0-static.eb")
    assert lint_file(good) == []
    assert codes(lint_file(write_eb(tmp_path, text))) == ["filename"]


def test_template_in_the_suffix_matches_any_text(tmp_path: Path) -> None:
    text = GOOD + "versionsuffix = '-Python-%(pyver)s'\n"
    good = write_eb(tmp_path, text, "zlib-1.3.1-GCCcore-13.3.0-Python-3.12.3.eb")
    assert lint_file(good) == []
    assert codes(lint_file(write_eb(tmp_path, text))) == ["filename"]


def test_computed_values_are_not_checked(tmp_path: Path) -> None:
    text = GOOD.replace(
        "version = '1.3.1'", "local_v = '1.3'\nversion = local_v + '.1'"
    )
    assert lint_file(write_eb(tmp_path, text, "anything.eb")) == []


@pytest.mark.parametrize(
    "paths",
    [
        "{'files': ['bin/x'], 'dirs': [], 'libs': []}",
        "{'files': ['bin/x']}",
        "{'files': [], 'dirs': []}",
        "['bin/x']",
    ],
)
def test_sanity_check_paths_format(tmp_path: Path, paths: str) -> None:
    text = GOOD.replace("{\n    'files': ['lib/libz.a'],\n    'dirs': [],\n}", paths)
    assert codes(lint_file(write_eb(tmp_path, text))) == ["sanity-paths"]


@pytest.mark.parametrize(
    "line",
    [
        "parallel = 4",
        "modextrapaths_append = {'PATH': 'x'}",
        "allow_append_abs_path = True",
        "allow_prepend_abs_path = True",
    ],
)
def test_deprecated_parameter_is_a_warning(tmp_path: Path, line: str) -> None:
    (finding,) = lint_file(write_eb(tmp_path, GOOD + line + "\n"))
    assert (finding.code, finding.severity) == ("deprecated", "warning")
    assert finding.line == len(GOOD.splitlines()) + 1


def test_warnings_fail_only_in_strict_mode(tmp_path: Path) -> None:
    path = str(write_eb(tmp_path, GOOD + "parallel = 4\n"))
    assert main([path], ENV, tmp_path) == 0
    assert main([path, "--strict"], ENV, tmp_path) == 1


def test_errors_fail(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = write_eb(tmp_path, name="zlib-1.3.0-GCCcore-13.3.0.eb")
    assert main([str(path)], ENV, tmp_path) == 1
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith(f"{path}:3: error [filename] ")
    assert out[-1] == "1 file, 1 error, 0 warnings"


def test_sources_without_checksums(tmp_path: Path) -> None:
    lines = [line for line in GOOD.splitlines() if not line.startswith("checksums")]
    (finding,) = lint_file(write_eb(tmp_path, "\n".join(lines) + "\n"))
    assert (finding.code, finding.severity) == ("checksums", "warning")


def test_checksum_count_differs_from_sources_and_patches(tmp_path: Path) -> None:
    (tmp_path / "zlib-fix.patch").write_text("")
    text = GOOD + "patches = ['zlib-fix.patch']\n"
    (finding,) = lint_file(write_eb(tmp_path, text))
    assert finding.code == "checksums"
    assert "1" in finding.message and "2" in finding.message


@pytest.mark.parametrize(
    "checksum",
    [
        "'0123456789abcdef0123456789abcdef'",
        "('md5', '0123456789abcdef0123456789abcdef')",
        "{'zlib-1.3.1.tar.gz': '0123456789abcdef0123456789abcdef01234567'}",
    ],
)
def test_older_checksum_type_is_a_warning(tmp_path: Path, checksum: str) -> None:
    good = f"'{SHA256}'"
    (finding,) = lint_file(write_eb(tmp_path, GOOD.replace(good, checksum)))
    assert (finding.code, finding.severity) == ("checksums", "warning")
    assert "SHA256" in finding.message


def test_older_checksum_type_of_an_extension(tmp_path: Path) -> None:
    text = GOOD + (
        "local_v = '2.3.2'\n"
        "exts_list = [\n"
        "    ('numpy', local_v, {'checksums': ['0123456789abcdef0123456789abcdef']}),\n"
        f"    ('six', '1.17.0', {{'checksums': ['{SHA256}']}}),\n"
        "    'pip',\n"
        "]\n"
    )
    (finding,) = lint_file(write_eb(tmp_path, text))
    assert (finding.code, finding.severity) == ("checksums", "warning")
    assert finding.line == len(GOOD.splitlines()) + 2
    assert "exts_list" in finding.message


def test_parameter_assigned_twice(tmp_path: Path) -> None:
    text = GOOD + "moduleclass = 'lib'\nlocal_x = 1\nlocal_x = 2\n"
    (finding,) = lint_file(write_eb(tmp_path, text))
    assert (finding.code, finding.severity) == ("duplicate", "warning")
    assert "moduleclass" in finding.message


@pytest.mark.parametrize(
    "line",
    [
        "sources = ['zlib-1.3.1.tar.gz']",
        "sources = [{'filename': 'z.tar.gz', 'download_filename': 'v1.3.1.tgz'}]",
        "source_urls = ['https://example.org/zlib/1.3.1/']",
    ],
)
def test_version_written_out_in_sources(tmp_path: Path, line: str) -> None:
    key = line.split(" =")[0]
    lines = [ln if not ln.startswith(f"{key} =") else line for ln in GOOD.splitlines()]
    (finding,) = lint_file(write_eb(tmp_path, "\n".join(lines) + "\n"))
    assert (finding.code, finding.severity) == ("hardcoded-version", "warning")


def test_longer_version_is_not_the_written_out_version(tmp_path: Path) -> None:
    text = GOOD.replace(
        "['https://zlib.net/fossils/']", "['https://example.org/11.3.1/2.1.3.10/']"
    )
    assert lint_file(write_eb(tmp_path, text)) == []


def test_missing_moduleclass_is_a_warning(tmp_path: Path) -> None:
    text = GOOD.replace("moduleclass = 'lib'\n", "")
    (finding,) = lint_file(write_eb(tmp_path, text))
    assert (finding.code, finding.severity) == ("moduleclass", "warning")


@pytest.mark.parametrize(
    "line",
    [
        "import os",
        "from os import path",
        "local_x = open('/etc/hostname').read()",
        "local_x = __import__('os')",
        "def local_f():\n    pass",
    ],
)
def test_code_that_runs_on_parsing_is_a_warning(tmp_path: Path, line: str) -> None:
    findings = lint_file(write_eb(tmp_path, GOOD + line + "\n"))
    assert {(f.code, f.severity) for f in findings} == {("code", "warning")}


def test_the_file_is_never_executed(tmp_path: Path) -> None:
    marker = tmp_path / "marker"
    text = GOOD + f"local_f = open({str(marker)!r}, 'w')\n"
    lint_file(write_eb(tmp_path, text))
    assert not marker.exists()


def test_patch_must_be_next_to_the_easyconfig(tmp_path: Path) -> None:
    text = GOOD.replace(
        f"checksums = ['{SHA256}']",
        "patches = ['%(name)s-%(version)s_fix.patch', ('other.patch', 1)]\n"
        f"checksums = ['{SHA256}', '{SHA256}', '{SHA256}']",
    )
    path = write_eb(tmp_path, text)
    (tmp_path / "zlib-1.3.1_fix.patch").write_text("")
    (finding,) = lint_file(path)
    assert (finding.code, finding.severity) == ("patch-missing", "warning")
    assert "other.patch" in finding.message


def test_patch_with_a_directory_part_is_not_looked_up(tmp_path: Path) -> None:
    text = GOOD.replace("checksums = [", "patches = ['../../etc/x.patch']\nlocal_c = [")
    assert codes(lint_file(write_eb(tmp_path, text))) == ["checksums"]


def test_directory_argument_is_searched_for_easyconfigs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_eb(tmp_path / "z" / "zlib")
    write_eb(tmp_path / "z" / "zlib", name="zlib-1.3.0-GCCcore-13.3.0.eb")
    (tmp_path / "z" / "notes.txt").write_text("not an easyconfig")
    assert main([str(tmp_path)], ENV, tmp_path) == 1
    assert capsys.readouterr().out.splitlines()[-1] == "2 files, 1 error, 0 warnings"


def test_missing_file_is_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([str(tmp_path / "none.eb")], ENV, tmp_path) == 1
    assert "error [read]" in capsys.readouterr().out


def test_directory_without_easyconfigs_is_an_error(tmp_path: Path) -> None:
    assert main([str(tmp_path)], ENV, tmp_path) == 1


def test_oversized_file_is_not_parsed(tmp_path: Path) -> None:
    path = write_eb(tmp_path, GOOD + "# " + "x" * (1 << 20) + "\n")
    assert codes(lint_file(path)) == ["read"]


def test_deeply_nested_value_does_not_crash(tmp_path: Path) -> None:
    text = GOOD + "local_x = " + "[" * 5000 + "]" * 5000 + "\n"
    findings = lint_file(write_eb(tmp_path, text))
    assert codes(findings, "error") in ([], ["syntax"])


def test_json_output(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = write_eb(tmp_path, GOOD + "parallel = 4\n")
    assert main([str(path), "--json"], ENV, tmp_path) == 0
    data = json.loads(capsys.readouterr().out)
    assert (data["files"], data["errors"], data["warnings"]) == (1, 0, 1)
    assert data["findings"][0]["code"] == "deprecated"
    assert data["findings"][0]["path"] == str(path)
    assert data["check_style"] is None


def test_control_characters_from_the_file_are_escaped(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    text = GOOD.replace("name = 'zlib'", "name = 'z\\x1b[31mlib'")
    main([str(write_eb(tmp_path, text))], ENV, tmp_path)
    out = capsys.readouterr().out
    assert "\x1b" not in out
    assert "\\x1b" in out


def fake_eb(directory: Path, exit_code: int) -> dict[str, str]:
    """Create a fake ``eb`` that records its call; return the environment."""
    bindir = directory / "bin"
    bindir.mkdir()
    script = bindir / "eb"
    script.write_text(
        "#!/bin/sh\n"
        f'echo "$@" > {directory}/args\n'
        f'echo "$EASYBUILD_ROBOT_PATHS" > {directory}/robot\n'
        f'cat "$3" > {directory}/seen\n'
        f"pwd > {directory}/cwd\n"
        f'echo "$PATH" > {directory}/path\n'
        'printf "style \\033[31mreport\\n"\n'
        'echo "$3:1:1: W291 trailing whitespace"\n'
        f"exit {exit_code}\n"
    )
    script.chmod(0o755)
    return {**ENV, "PATH": f"{bindir}{os.pathsep}/usr/bin{os.pathsep}/bin"}


def test_check_style_runs_eb_with_the_kit_environment(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_eb(repo / "ec")
    environ = fake_eb(repo, 0)
    assert main([str(path), "--check-style"], environ, repo) == 0
    *options, passed = (repo / "args").read_text().split()
    assert options == ["--check-style", "--ignore-osdeps"]
    assert Path(passed).name == path.name
    assert (repo / "seen").read_text() == GOOD
    assert str(repo / "easyconfigs") in (repo / "robot").read_text()
    out = capsys.readouterr().out
    assert "style \\x1b[31mreport" in out
    assert "\x1b" not in out


def test_check_style_failure_fails_the_run(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_eb(repo / "ec")
    assert main([str(path), "--check-style", "--json"], fake_eb(repo, 1), repo) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["check_style"]["exit_code"] == 1
    assert data["check_style"]["output"] == [
        "style \\x1b[31mreport",
        f"{path}:1:1: W291 trailing whitespace",
    ]


def test_check_style_skips_files_that_do_not_parse(repo: Path) -> None:
    write_eb(repo / "ec", "name = (\n", "broken.eb")
    assert main([str(repo / "ec"), "--check-style"], fake_eb(repo, 0), repo) == 1
    assert not (repo / "args").exists()


def test_check_style_without_eb_is_a_usage_error(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_eb(repo / "ec")
    environ = {**ENV, "PATH": str(repo / "empty")}
    assert main([str(path), "--check-style"], environ, repo) == 2
    assert "eb-lint: " in capsys.readouterr().err


@pytest.mark.parametrize(
    "line",
    [
        "local_f = getattr",
        "local_x = [].__class__",
        "local_x = (lambda: 1)()",
        "local_x = some_function('x')",
        "local_x = globals()",
        "local_x = version.encode('utf-8')",
    ],
)
def test_indirect_ways_to_run_code_are_a_warning(tmp_path: Path, line: str) -> None:
    findings = lint_file(write_eb(tmp_path, GOOD + line + "\n"))
    assert set(codes(findings)) == {"code"}


@pytest.mark.parametrize(
    "line",
    [
        "local_x = '-'.join(['a', 'b'])",
        "local_x = str(1) + 'a'.lower()",
        "local_x = 'v%s' % version",
        "local_x = [v for v in ['1', '2'] if len(v) == 1]",
    ],
)
def test_common_expressions_are_not_code_findings(tmp_path: Path, line: str) -> None:
    assert lint_file(write_eb(tmp_path, GOOD + line + "\n")) == []


def test_line_break_from_the_file_cannot_forge_a_finding(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    text = GOOD.replace("name = 'zlib'", "name = 'z\\nx.eb:1: error [fake] lib'")
    main([str(write_eb(tmp_path, text))], ENV, tmp_path)
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 2
    assert "\\n" in out[0]


def test_check_style_gets_a_private_copy_of_the_checked_text(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_eb(repo / "ec", name="-r.eb")
    monkeypatch.chdir(repo / "ec")
    main([".", "--check-style"], fake_eb(repo, 0), repo)
    passed = Path((repo / "args").read_text().split()[2])
    assert passed.is_absolute()
    assert passed.name == "-r.eb"
    assert repo not in passed.parents
    assert not passed.exists()


def test_check_style_does_not_get_files_with_code_findings(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_eb(repo / "ec")
    write_eb(repo / "ec", GOOD + "import os\n", "zlib-1.3.1-GCCcore-13.3.0.eb.d/x.eb")
    assert main([str(repo / "ec"), "--check-style"], fake_eb(repo, 0), repo) == 1
    args = (repo / "args").read_text().split()
    assert [Path(arg).name for arg in args[2:]] == [GOOD_NAME]
    assert "warning [style-skipped]" in capsys.readouterr().out


@pytest.mark.parametrize(
    "line",
    [
        "local_x = sorted(['a'], key=print)",
        "str = print",
        "local_x = [v for v in ['1']]",
        "local_x = '{0.real}'.format(1)",
        "local_x = version.upper",
        "local_x = sources[0]",
        "if version:\n    local_x = 1",
        "local_x = f'{version}'",
        "easyblock = 'evil.module.Block'",
        "easyblock = local_name",
        'local_d = """\neasyblock = \'evil.module.Block\'\n"""',
        '"""\n  easyblock: evil.module.Block\n"""',
        'local_d = """\n\x0ceasyblock = \'evil.module.Block\'\n"""',
        'local_d = """\n\x0beasyblock\x0b= \'evil.module.Block\'\n"""',
        'local_d = """\n\u00a0easyblock\u00a0= \'evil.module.Block\'\n"""',
        'local_d = """\neasyblock\n= \'evil.module.Block\'\n"""',
    ],
)
def test_check_style_gets_only_files_of_plain_assignments(
    repo: Path, line: str
) -> None:
    path = write_eb(repo / "ec", GOOD + line + "\n")
    main([str(path), "--check-style"], fake_eb(repo, 0), repo)
    assert not (repo / "args").exists()


def test_check_style_accepts_common_expressions(repo: Path) -> None:
    text = GOOD + "local_x = '-'.join(['a', str(1)]) + 'v%s' % version\n"
    path = write_eb(repo / "ec", text)
    assert main([str(path), "--check-style"], fake_eb(repo, 0), repo) == 0
    assert (repo / "seen").read_text() == text


def test_check_style_does_not_start_eb_for_code_findings_only(repo: Path) -> None:
    path = write_eb(repo / "ec", GOOD + "import os\n")
    assert main([str(path), "--check-style"], fake_eb(repo, 0), repo) == 0
    assert not (repo / "args").exists()


def test_check_style_runs_eb_away_from_the_callers_directory(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = write_eb(repo / "ec")
    monkeypatch.chdir(repo / "ec")
    environ = fake_eb(repo, 0)
    environ["PATH"] = f".{os.pathsep}{os.pathsep}rel/bin{os.pathsep}{environ['PATH']}"
    assert main([str(path), "--check-style"], environ, repo) == 0
    cwd = Path((repo / "cwd").read_text().strip())
    assert repo.resolve() not in (cwd, *cwd.parents)
    entries = (repo / "path").read_text().strip().split(os.pathsep)
    assert entries and all(os.path.isabs(entry) for entry in entries)


COMPONENT = "components = [('x', '1', {'easyblock': %s})]\n"


@pytest.mark.parametrize("key", ["'easyblock': 'Binary'", '"easyblock" : "Binary"'])
def test_check_style_accepts_a_component_easyblock(repo: Path, key: str) -> None:
    text = GOOD + f"components = [('x', '1', {{{key}}})]\n"
    path = write_eb(repo / "ec", text)
    assert main([str(path), "--check-style"], fake_eb(repo, 0), repo) == 0
    assert (repo / "seen").read_text() == text


@pytest.mark.parametrize(
    "line",
    [
        COMPONENT % "'evil.module.Block'",
        COMPONENT % "local_name",
        COMPONENT % "\n'evil.module.Block'",
        "local_d = {'easyblock': 'Binary', 'x': '''\neasyblock: evil.Block\n'''}",
        "local_d = dict([('easyblock', 'evil.module.Block')])",
        "local_d = {\neasyblock: 'Binary'}",
    ],
)
def test_check_style_refuses_other_component_easyblocks(
    repo: Path, line: str, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_eb(repo / "ec", GOOD + line + "\n")
    main([str(path), "--check-style"], fake_eb(repo, 0), repo)
    assert not (repo / "args").exists()
    assert "the word 'easyblock' occurs outside" in capsys.readouterr().out


def test_style_skipped_for_code_keeps_its_own_reason(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_eb(repo / "ec", GOOD + "local_x = sources[0]\n")
    main([str(path), "--check-style"], fake_eb(repo, 0), repo)
    out = capsys.readouterr().out
    assert "only files of plain assignments" in out
    assert "the word 'easyblock'" not in out


def test_check_style_refuses_a_computed_component_easyblock(repo: Path) -> None:
    path = write_eb(repo / "ec", GOOD + COMPONENT % "'Bin' + 'ary'")
    main([str(path), "--check-style"], fake_eb(repo, 0), repo)
    assert not (repo / "args").exists()


NO_PYCODESTYLE = (
    "ERROR: ImportError: None of the specified modules (pycodestyle) is "
    "available, yet one of them is required!"
)


def eb_without(repo: Path, line: str) -> dict[str, str]:
    """Return the environment of a fake ``eb`` that fails with ``line``."""
    environ = fake_eb(repo, 1)
    (repo / "bin" / "eb").write_text(f"#!/bin/sh\necho '{line}'\nexit 1\n")
    return environ


def test_check_style_without_pycodestyle_is_not_a_style_failure(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_eb(repo / "ec")
    environ = eb_without(repo, NO_PYCODESTYLE)
    assert main([str(path), "--check-style"], environ, repo) == 2
    out = capsys.readouterr().out
    assert (
        "eb --check-style: not run, EasyBuild cannot import the Python module "
        "pycodestyle" in out
    )
    assert "exit code 1" not in out
    assert "1 file, 0 errors, 0 warnings; style not checked" in out


def test_check_style_without_pycodestyle_in_json(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_eb(repo / "ec")
    environ = eb_without(repo, NO_PYCODESTYLE)
    assert main([str(path), "--check-style", "--json"], environ, repo) == 2
    style = json.loads(capsys.readouterr().out)["check_style"]
    assert style["unavailable"] == "pycodestyle"
    assert style["exit_code"] == 1


def test_check_style_escapes_the_name_of_the_missing_module(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_eb(repo / "ec")
    line = NO_PYCODESTYLE.replace("pycodestyle", "a\033[31mb")
    assert main([str(path), "--check-style"], eb_without(repo, line), repo) == 1
    assert "not run" not in capsys.readouterr().out


def test_check_style_that_ran_is_not_unavailable(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_eb(repo / "ec")
    assert main([str(path), "--check-style", "--json"], fake_eb(repo, 1), repo) == 1
    assert json.loads(capsys.readouterr().out)["check_style"]["unavailable"] == ""
