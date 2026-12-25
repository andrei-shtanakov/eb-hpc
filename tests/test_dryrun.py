"""Tests for eb-dryrun: dependency status and extended dry run in one digest."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from ebkit.dryrun import main, parse_deps, parse_plan, render_text
from helpers import ENV, write_local

SAMPLES = Path(__file__).parent / "fixtures" / "dryrun"
NAME = "AlphaFold-2.3.2-foss-2023a-CUDA-12.1.1.eb"
ARCHIVE = (
    "/home/alice/.local/easybuild/sources/a/AlphaFold/extensions/PDBFixer-1.9.tar.gz"
)


def read(name: str) -> str:
    return (SAMPLES / name).read_text()


def test_deps_are_counted_and_missing_ones_listed() -> None:
    deps = parse_deps(read("deps.txt"), exit_code=0)
    assert deps.status == "ok"
    assert (deps.total, deps.installed) == (9, 8)
    assert [(d.module, d.easyconfig) for d in deps.missing] == [
        ("Biopython/1.83-gfbf-2023a", "Biopython-1.83-gfbf-2023a.eb")
    ]
    assert deps.error is None


def test_deps_marks_other_than_installed_are_kept() -> None:
    text = " * [F] $CFGS/z/zlib/zlib-1.3.eb (module: zlib/1.3)\n"
    deps = parse_deps(text, exit_code=0)
    assert [(d.mark, d.module) for d in deps.missing] == [("F", "zlib/1.3")]


def test_deps_error_is_reported() -> None:
    deps = parse_deps(read("not-found.txt"), exit_code=1)
    assert deps.status == "failed"
    assert deps.error is not None
    assert deps.error.startswith("One or more files not found: copilot-cli-1.0.129.eb")


def test_deps_without_a_list_are_unknown() -> None:
    assert parse_deps("nothing useful\n", exit_code=0).status == "unknown"
    assert parse_deps("", exit_code=3).status == "failed"


def test_plan_ok() -> None:
    plan = parse_plan(read("plan-ok.txt"), exit_code=0)
    assert plan.status == "ok"
    assert plan.easyblocks == ("PythonBundle", "Binary")
    # The temporary root of the dry run is not part of the real prefix.
    assert plan.install_prefix == (
        "/home/alice/.local/easybuild/software/AlphaFold/2.3.2-foss-2023a-CUDA-12.1.1"
    )
    assert plan.to_download == (
        "stereo_chemical_props-7102c6.txt",
        "PDBFixer-1.9.tar.gz",
    )
    assert plan.ignored == () and plan.error is None and plan.hint is None


def test_plan_with_ignored_errors_is_not_ok() -> None:
    plan = parse_plan(read("plan-ignored.txt"), exit_code=0)
    assert plan.status == "errors-ignored"
    assert len(plan.ignored) == 1
    assert plan.ignored[0].method == "fetch_step"
    assert plan.ignored[0].message.startswith(f"Failed to read {ARCHIVE}")
    assert plan.hint is not None and "--fetch" in plan.hint


def test_strict_plan_failure() -> None:
    plan = parse_plan(read("plan-strict-failed.txt"), exit_code=1)
    assert plan.status == "failed"
    assert plan.error is not None
    assert plan.error.startswith(f"Failed to read {ARCHIVE}")
    assert plan.hint is not None and "not downloaded" in plan.hint
    assert plan.full_logs == (
        "/tmp/eb-1pno3dul/easybuild-AlphaFold-2.3.2-20261225.013834.zldCM.log",
    )


def test_missing_file_is_no_hint_when_it_was_not_a_planned_download() -> None:
    text = (
        "== FAILED: Installation ended unsuccessfully: Failed to read /x/y: [Errno 2]"
    )
    plan = parse_plan(text + " (took 0 secs)\n", exit_code=1)
    assert plan.status == "failed" and plan.hint is None


def test_nonzero_exit_without_a_message_is_failed() -> None:
    plan = parse_plan(read("plan-ok.txt"), exit_code=1)
    assert plan.status == "failed"
    assert parse_plan("", exit_code=0).status == "unknown"


def test_text_escapes_untrusted_output() -> None:
    deps = parse_deps("ERROR: bad \x1b[31m thing\n", exit_code=1)
    out = render_text(NAME, deps, None, {})
    assert "\x1b" not in out and "\\x1b[31m" in out


def test_text_limits_long_lists() -> None:
    text = "".join(f" * [ ] $CFGS/m{i}.eb (module: m/{i})\n" for i in range(40))
    out = render_text(NAME, parse_deps(text, exit_code=0), None, {})
    assert "... 20 more" in out
    assert len(out.split("\n")) < 30


def fake_eb(
    directory: Path, plan: str = "plan-ok.txt", code: int = 0
) -> dict[str, str]:
    """Create a fake ``eb`` that replays the samples; return the environment."""
    bindir = directory / "bin"
    bindir.mkdir()
    script = bindir / "eb"
    script.write_text(
        "#!/bin/sh\n"
        f'echo "$@" >> {directory}/calls\n'
        f'echo "$EASYBUILD_SOURCEPATH" > {directory}/sourcepath\n'
        'case "$*" in\n'
        f"  *--extended-dry-run*) cat {SAMPLES / plan}; exit {code};;\n"
        f"  *) cat {SAMPLES / 'deps.txt'};;\n"
        "esac\n"
    )
    script.chmod(0o755)
    return {**ENV, "PATH": f"{bindir}{os.pathsep}/usr/bin{os.pathsep}/bin"}


@pytest.fixture
def kit(repo: Path, tmp_path: Path) -> Path:
    """A kit whose build and log directories are private temporary ones."""
    write_local(
        repo,
        f"[easybuild]\nlogdir = {tmp_path / 'logs'}\n"
        f"buildpath = {tmp_path / 'build'}\n",
    )
    return tmp_path


def test_main_runs_both_checks_under_the_kit_environment(
    repo: Path, kit: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = fake_eb(kit)
    assert main([NAME], env, repo) == 0
    out = capsys.readouterr().out
    calls = (kit / "calls").read_text().split("\n")
    assert calls[0] == f"{NAME} --dry-run --robot"
    assert calls[1] == f"{NAME} --extended-dry-run"
    assert (kit / "sourcepath").read_text().strip() != ""
    assert f"easyconfig: {NAME}" in out
    assert "dependencies: 8 in total, 7 installed, 1 to build" in out
    assert "target: AlphaFold/2.3.2-foss-2023a-CUDA-12.1.1, already installed" in out
    assert "Biopython/1.83-gfbf-2023a (Biopython-1.83-gfbf-2023a.eb)" in out
    assert "plan: ok" in out
    saved = kit / "logs" / "dryrun" / f"{NAME}.plan.txt"
    assert saved.read_text() == read("plan-ok.txt")
    assert str(saved) in out


def test_main_fails_on_ignored_errors(
    repo: Path, kit: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([NAME], fake_eb(kit, "plan-ignored.txt"), repo) == 1
    out = capsys.readouterr().out
    assert "plan: errors-ignored" in out
    assert "[fetch_step] Failed to read" in out
    assert "hint:" in out


def test_main_strict_passes_the_flag(repo: Path, kit: Path) -> None:
    env = fake_eb(kit, "plan-strict-failed.txt", code=1)
    assert main(["--strict", NAME], env, repo) == 1
    calls = (kit / "calls").read_text().split("\n")
    assert calls[1] == (
        f"{NAME} --extended-dry-run --disable-extended-dry-run-ignore-errors"
    )


def test_main_json(repo: Path, kit: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--json", NAME], fake_eb(kit), repo) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["easyconfig"] == NAME
    assert data["deps"]["total"] == 8
    assert data["deps"]["target"]["mark"] == "x"
    assert data["plan"]["status"] == "ok"
    assert data["outputs"]["deps"].endswith(f"{NAME}.deps.txt")


def test_main_skips_the_plan_when_the_easyconfig_is_not_found(
    repo: Path, kit: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = fake_eb(kit)
    (kit / "bin" / "eb").write_text(
        f"#!/bin/sh\necho x >> {kit}/calls\ncat {SAMPLES / 'not-found.txt'}\nexit 1\n"
    )
    assert main([NAME], env, repo) == 1
    out = capsys.readouterr().out
    assert "error: One or more files not found" in out
    assert "plan:" not in out
    assert (kit / "calls").read_text() == "x\n"


def test_main_gives_a_local_file_by_its_full_path(repo: Path, kit: Path) -> None:
    local = kit / "zlib-1.3.1.eb"
    local.write_text("name = 'zlib'\n")
    assert main([str(local)], fake_eb(kit), repo) == 0
    assert (kit / "calls").read_text().startswith(f"{local.resolve()} --dry-run")


@pytest.mark.parametrize(
    "target", ["-x.eb", "--robot=/tmp", "dir/missing.eb", "zlib.txt", "a b.eb", ""]
)
def test_main_refuses_what_is_not_an_easyconfig_name(
    repo: Path, kit: Path, capsys: pytest.CaptureFixture[str], target: str
) -> None:
    assert main(["--", target], fake_eb(kit), repo) == 2
    assert "eb-dryrun:" in capsys.readouterr().err
    assert not (kit / "calls").exists()


def test_main_without_eb(
    repo: Path, kit: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = {**ENV, "PATH": str(kit)}
    assert main([NAME], env, repo) == 2
    assert "'eb' command" in capsys.readouterr().err


def test_outputs_are_private_and_do_not_follow_links(repo: Path, kit: Path) -> None:
    outdir = kit / "logs" / "dryrun"
    outdir.mkdir(parents=True)
    victim = kit / "victim.txt"
    victim.write_text("keep")
    (outdir / f"{NAME}.plan.txt").symlink_to(victim)
    assert main([NAME], fake_eb(kit), repo) == 0
    assert victim.read_text() == "keep"
    saved = outdir / f"{NAME}.plan.txt"
    assert not saved.is_symlink()
    assert saved.read_text() == read("plan-ok.txt")
    assert saved.stat().st_mode & 0o077 == 0
    assert outdir.stat().st_mode & 0o077 == 0


def test_output_directory_must_be_a_real_directory(
    repo: Path, kit: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    elsewhere = kit / "elsewhere"
    elsewhere.mkdir()
    (kit / "logs").mkdir()
    (kit / "logs" / "dryrun").symlink_to(elsewhere)
    assert main([NAME], fake_eb(kit), repo) == 2
    assert "symbolic link" in capsys.readouterr().err
    assert not (kit / "calls").exists()
    assert list(elsewhere.iterdir()) == []


WRAPPER = (
    "/scratch/alice/eb-dev/tmp/eb-y2452_uv/tmpd2r6nhh8/rpath_wrappers/gcc_wrapper/gcc"
)
# Real message of EasyBuild 5.4.0 for a plain Binary easyconfig, user renamed.
SIDE_EFFECT = (
    "[prepare_step method]\n\n!!!\n!!! WARNING: ignoring error Failed to chmod/chown"
    f" several paths: ['{WRAPPER}'] (last error: [Errno 2] No such file or"
    f" directory: '{WRAPPER}')\n!!!\n\n"
)


def test_missing_rpath_wrapper_is_a_side_effect_of_the_dry_run() -> None:
    plan = parse_plan(SIDE_EFFECT + read("plan-ok.txt"), exit_code=0)
    assert plan.status == "ok"
    assert [(item.method, item.kind) for item in plan.ignored] == [
        ("prepare_step", "side-effect")
    ]
    out = render_text(NAME, parse_deps("", 0), plan, {})
    assert "ignored errors" not in out
    assert "side effects of the dry run, not errors (1):" in out
    assert "[prepare_step] RPATH wrapper scripts" in out


def test_side_effect_does_not_hide_other_ignored_errors() -> None:
    plan = parse_plan(SIDE_EFFECT + read("plan-ignored.txt"), exit_code=0)
    assert plan.status == "errors-ignored"
    assert [item.kind for item in plan.ignored] == ["side-effect", "error"]
    out = render_text(NAME, parse_deps("", 0), plan, {})
    assert "ignored errors (1):" in out


@pytest.mark.parametrize(
    "message",
    [
        "Failed to chmod/chown several paths: ['/etc/passwd']"
        " (last error: [Errno 2] x)",
        f"Failed to chmod/chown several paths: ['{WRAPPER}'] (last error: [Errno 13]"
        " Permission denied)",
    ],
)
def test_other_chmod_failures_stay_errors(message: str) -> None:
    text = f"[prepare_step method]\n!!! WARNING: ignoring error {message}\n"
    plan = parse_plan(text + read("plan-ok.txt"), exit_code=0)
    assert plan.status == "errors-ignored"


def test_target_is_told_from_its_dependencies() -> None:
    deps = parse_deps(read("deps.txt"), exit_code=0, target=NAME)
    assert (deps.total, deps.installed) == (8, 7)
    assert deps.target is not None and deps.target.mark == "x"
    assert [dep.module for dep in deps.missing] == ["Biopython/1.83-gfbf-2023a"]


def test_target_that_is_not_installed() -> None:
    text = " * [ ] $CFGS/c/copilot-cli-1.0.129.eb (module: copilot-cli/1.0.129)\n"
    deps = parse_deps(text, exit_code=0, target="copilot-cli-1.0.129.eb")
    assert (deps.total, deps.installed, deps.missing) == (0, 0, ())
    out = render_text("copilot-cli-1.0.129.eb", deps, None, {})
    assert "dependencies: none" in out
    assert "target: copilot-cli/1.0.129, not installed" in out


def ignored(*pairs: tuple[str, str]) -> str:
    """Build dry-run output with one ignored error per (method, message)."""
    return "".join(
        f"[{method} method]\n\n!!!\n!!! WARNING: ignoring error {message}\n!!!\n\n"
        for method, message in pairs
    )


# Messages of EasyBuild 5.4.0 seen on the cluster for recipes that build fine.
LIMITS = [
    ("configure_step", "'NoneType' object is not iterable"),
    ("cleanup_step", "str expected, not NoneType"),
    (
        "permissions_step",
        "100.00% of permissions/owner operations failed (more than 50.00%),"
        " something must be wrong...",
    ),
    (
        "sanity_check_step",
        "Biopython/1.83-gfbf-2023a module is not loaded, this should never happen...",
    ),
    (
        "fetch_step",
        "Failed to read checksums.json: [Errno 2] No such file or directory:"
        " 'checksums.json'",
    ),
]


@pytest.mark.parametrize(("method", "message"), LIMITS)
def test_limits_of_the_dry_run_make_the_plan_partial(method: str, message: str) -> None:
    plan = parse_plan(ignored((method, message)) + read("plan-ok.txt"), exit_code=0)
    assert plan.status == "partial"
    assert [(item.method, item.kind) for item in plan.ignored] == [(method, "limit")]
    out = render_text(NAME, parse_deps("", 0), plan, {})
    assert "steps the dry run could not check (1):" in out
    assert f"[{method}] " in out
    assert "ignored errors" not in out


def test_missing_dependency_explains_a_module_error() -> None:
    text = ignored(
        (
            "make_module_step",
            "Can't get value from a non-existing module Biopython/1.83-gfbf-2023a",
        )
    ) + read("plan-ok.txt")
    assert parse_plan(text, exit_code=0).status == "errors-ignored"
    plan = parse_plan(text, exit_code=0, missing=["Biopython/1.83-gfbf-2023a"])
    assert plan.status == "partial"
    out = render_text(NAME, parse_deps("", 0), plan, {})
    assert "dependency Biopython/1.83-gfbf-2023a is not installed yet" in out


def test_a_real_error_outweighs_limits() -> None:
    text = ignored(LIMITS[0], ("configure_step", "configure: error: no MPI found"))
    plan = parse_plan(text + read("plan-ok.txt"), exit_code=0)
    assert plan.status == "errors-ignored"
    out = render_text(NAME, parse_deps("", 0), plan, {})
    assert "ignored errors (1):" in out
    assert "steps the dry run could not check (1):" in out


@pytest.mark.parametrize(
    "message",
    [
        "Failed to read checksums.json: [Errno 13] Permission denied: 'checksums.json'",
        "Failed to read /src/checksums.json.tar: [Errno 2] No such file",
        "50.00% of sanity checks failed",
    ],
)
def test_similar_messages_stay_errors(message: str) -> None:
    plan = parse_plan(ignored(("fetch_step", message)), exit_code=0)
    assert plan.ignored[0].kind == "error"


def test_main_passes_on_a_partial_plan(
    repo: Path, kit: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    partial = SAMPLES / "plan-partial.txt"
    assert main([NAME], fake_eb(kit, partial.name), repo) == 0
    out = capsys.readouterr().out
    assert "plan: partial" in out
    # The missing Biopython comes from the dependency list of the same run.
    assert "dependency Biopython/1.83-gfbf-2023a is not installed yet" in out


LOADED = (
    "Module is already loaded (EBROOTCOPILOTMINCLI is set), "
    "installation cannot continue."
)


def test_loaded_module_is_explained_as_a_state_of_the_shell() -> None:
    text = ignored(("check_readiness_step", LOADED)) + read("plan-ok.txt")
    plan = parse_plan(text, exit_code=0)
    # A build from this shell would stop the same way, so it stays an error.
    assert plan.status == "errors-ignored"
    assert [(item.method, item.kind) for item in plan.ignored] == [
        ("check_readiness_step", "error")
    ]
    assert "not a fault of the easyconfig" in plan.ignored[0].note
    assert plan.hint is not None and "module unload" in plan.hint
    out = render_text(NAME, parse_deps("", 0), plan, {})
    assert "ignored errors (1):" in out
    assert "(the module of this software is loaded in this shell" in out
    assert "hint: " in out


def test_loaded_module_hint_needs_the_exact_message() -> None:
    text = ignored(("check_readiness_step", LOADED + " And more")) + read("plan-ok.txt")
    plan = parse_plan(text, exit_code=0)
    assert plan.ignored[0].note == "" and plan.hint is None
