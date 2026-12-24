# Слой конфигурации eb-kit: план реализации

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Команда `eb-kit` читает пути из INI-конфига и запускает `eb` и
`module` так, что новые модули ставятся только в dev-префикс, а стандартные
модули видны как зависимости.

**Architecture:** Модуль `scripts/ebkit/config.py` читает два INI-файла, строго
проверяет их и возвращает неизменяемый `KitConfig`; из него же строится словарь
переменных окружения. `scripts/ebkit/cli.py` даёт три подкоманды (`show`, `env`,
`run`) поверх этих двух функций. `scripts/eb-kit` — точка входа в три строки.

**Tech Stack:** Python 3.9, только стандартная библиотека (`configparser`,
`argparse`, `subprocess`, `shlex`, `json`). Для разработки: uv, pytest, ruff,
pyrefly.

**Spec:** `docs/superpowers/specs/2026-12-24-eb-kit-config-design.md`

## Global Constraints

- Код в `scripts/` работает на Python 3.9: в каждом файле
  `from __future__ import annotations`, без `match`, без `tomllib`.
- В `scripts/` нет зависимостей вне стандартной библиотеки.
- Пакеты ставятся только через `uv add --dev`, инструменты запускаются через
  `uv run`. `uv pip` не используется.
- Подсказки типов везде, docstring у публичных функций, строка до 88 символов.
- После каждой задачи: `uv run ruff format .`, `uv run ruff check .`,
  `uv run pyrefly check`, `uv run pytest` — всё без ошибок.
- Ошибка конфигурации: исключение `ConfigError`, в CLI код возврата 2 и строка
  `eb-kit: <сообщение>` в stderr. Путей по умолчанию при ошибке нет.
- Если инструмент разработки не ставится на Python 3.9, остановиться и
  сообщить, а не поднимать `requires-python`.
- Коммиты делаются только если Андрей подтвердил это при передаче плана.

## Review Focus

1. `MODULEPATH` окружения уже содержит `<dev_prefix>/modules/all` (после
   `eval "$(eb-kit env)"`): запись не дублируется и не считается стандартным
   путём. Тест в задаче 1.
2. `dev_prefix` — родитель стандартного пути (тогда `<dev_prefix>/modules/all`
   может совпасть со стандартным): ошибка. Тест в задаче 1.
3. В окружении есть переменная со знаком `$` в значении (например `PS1`):
   конфиг загружается. Тест в задаче 1.
4. В пути есть пробел или кавычка: вывод `eb-kit env` безопасен для `eval`.
   Тест в задаче 3.
5. `EB_KIT_CONFIG` указывает на несуществующий файл: код 2, а не запуск со
   значениями по умолчанию. Тест в задаче 1.

---

## Файлы

| Файл | Назначение |
| --- | --- |
| `eb-kit.ini` | Значения по умолчанию, в git |
| `scripts/ebkit/__init__.py` | Пустой |
| `scripts/ebkit/config.py` | `KitConfig`, `load_config`, `build_env`, `ConfigError` |
| `scripts/ebkit/cli.py` | `main` и три подкоманды |
| `scripts/eb-kit` | Исполняемая точка входа |
| `tests/test_config.py`, `tests/test_env.py`, `tests/test_cli.py` | Тесты |
| `pyproject.toml`, `.python-version`, `.gitignore`, `README.md` | Правятся |
| `main.py` | Удаляется |

### Task 1: Проект под Python 3.9 и загрузка конфига

**Files:**
- Modify: `pyproject.toml`, `.python-version`, `.gitignore`
- Delete: `main.py`
- Create: `eb-kit.ini`, `scripts/ebkit/__init__.py`, `scripts/ebkit/config.py`
- Test: `tests/test_config.py`

**Interfaces:**
- Produces:

```python
REPO_ROOT: Path  # Path(__file__).resolve().parents[2]
BASE_NAME = "eb-kit.ini"
LOCAL_NAME = "eb-kit.local.ini"
CONFIG_ENV_VAR = "EB_KIT_CONFIG"


class ConfigError(Exception): ...


@dataclass(frozen=True)
class KitConfig:
    repo_root: Path
    config_files: tuple[Path, ...]  # реально прочитанные файлы
    kb_dir: Path
    inbox_dir: Path
    standard_modulepath: tuple[Path, ...]
    dev_prefix: Path
    sourcepath: Path
    buildpath: Path
    extra_robot_paths: tuple[Path, ...]

    @property
    def dev_modulepath(self) -> Path: ...  # dev_prefix / "modules" / "all"


def load_config(repo_root: Path, environ: Mapping[str, str]) -> KitConfig: ...
```

- [ ] **Step 1: Настроить проект**

`pyproject.toml`: `requires-python = ">=3.9"`, описание «Copilot CLI kit for
EasyBuild module development». Добавить:

```toml
[tool.pytest.ini_options]
pythonpath = ["scripts"]
testpaths = ["tests"]

[tool.ruff]
line-length = 88
target-version = "py39"

[tool.ruff.lint]
select = ["E", "F", "I", "UP", "B"]
```

`.python-version`: `3.9`. В `.gitignore` добавить `eb-kit.local.ini`. Удалить
`main.py`. Выполнить `uv add --dev pytest ruff pyrefly`, затем
`uv run pyrefly init`.

Проверка: `uv run python --version` печатает `Python 3.9.x`.

- [ ] **Step 2: Создать `eb-kit.ini`**

```ini
; Значения по умолчанию. Реальные пути кластера — в eb-kit.local.ini.
[kb]
kb_dir = kb
inbox_dir = inbox

[modules]
; Пусто = взять MODULEPATH из окружения.
standard_modulepath =
dev_prefix = ~/eb-dev

[easybuild]
sourcepath = ${modules:dev_prefix}/sources
buildpath = /tmp/${env:USER}/eb-build
extra_robot_paths = easyconfigs
```

- [ ] **Step 3: Написать падающие тесты в `tests/test_config.py`**

Фикстура `repo(tmp_path)` копирует настоящий `eb-kit.ini` в `tmp_path` и
возвращает его. Помощник `write_local(repo, text)` пишет `eb-kit.local.ini`.
Базовое окружение в тестах: `ENV = {"USER": "alice", "HOME": "/home/alice"}`;
`HOME` дополнительно выставляется через `monkeypatch.setenv`.

```python
def test_defaults(repo):
    cfg = load_config(repo, ENV)
    assert cfg.kb_dir == repo / "kb"
    assert cfg.inbox_dir == repo / "inbox"
    assert cfg.dev_prefix == Path("/home/alice/eb-dev")
    assert cfg.dev_modulepath == Path("/home/alice/eb-dev/modules/all")
    assert cfg.sourcepath == Path("/home/alice/eb-dev/sources")
    assert cfg.buildpath == Path("/tmp/alice/eb-build")
    assert cfg.extra_robot_paths == (repo / "easyconfigs",)
    assert cfg.standard_modulepath == ()
    assert cfg.config_files == (repo / "eb-kit.ini",)

def test_local_overrides_and_interpolation_follows(repo):
    write_local(repo, "[modules]\ndev_prefix = /scratch/alice/dev\n")
    cfg = load_config(repo, ENV)
    assert cfg.dev_prefix == Path("/scratch/alice/dev")
    assert cfg.sourcepath == Path("/scratch/alice/dev/sources")
    assert cfg.config_files == (repo / "eb-kit.ini", repo / "eb-kit.local.ini")

def test_config_env_var_replaces_local_file(repo, tmp_path): ...
    # EB_KIT_CONFIG=<другой файл>; eb-kit.local.ini рядом не читается

def test_standard_modulepath_from_config_list(repo):
    # standard_modulepath = /apps/modules/all:/apps/extra
    # -> (Path("/apps/modules/all"), Path("/apps/extra")), MODULEPATH игнорируется

def test_standard_modulepath_from_environ(repo):
    env = {**ENV, "MODULEPATH": "/apps/modules/all::/apps/extra:"}
    assert load_config(repo, env).standard_modulepath == (
        Path("/apps/modules/all"), Path("/apps/extra"))

def test_environ_modulepath_drops_dev_entry(repo):          # Review Focus 1
    env = {**ENV, "MODULEPATH": "/apps/modules/all:/home/alice/eb-dev/modules/all"}
    assert load_config(repo, env).standard_modulepath == (Path("/apps/modules/all"),)

def test_environ_value_with_dollar_is_harmless(repo):        # Review Focus 3
    load_config(repo, {**ENV, "PS1": "$ ", "X": "a${b"})

@pytest.mark.parametrize("local, fragment", [
    ("[modules]\ndev_prefx = /x\n", "dev_prefx"),            # неизвестный ключ
    ("[modulez]\ndev_prefix = /x\n", "modulez"),             # неизвестная секция
    ("[env]\nUSER = bob\n", "env"),                          # секция env запрещена
    ("[easybuild]\nbuildpath = ${env:NOPE}/b\n", "NOPE"),    # нет переменной
    ("[modules]\ndev_prefix =\n", "dev_prefix"),             # пустое обязательное
])
def test_bad_local_config(repo, local, fragment):
    write_local(repo, local)
    with pytest.raises(ConfigError, match=fragment):
        load_config(repo, ENV)

@pytest.mark.parametrize("dev", [
    "/apps/modules/all",          # совпадает
    "/apps/modules/all/mine",     # внутри
    "/apps",                      # родитель            (Review Focus 2)
])
def test_dev_prefix_must_be_separate(repo, dev):
    write_local(repo, "[modules]\nstandard_modulepath = /apps/modules/all\n"
                      f"dev_prefix = {dev}\n")
    with pytest.raises(ConfigError, match="dev_prefix"):
        load_config(repo, ENV)

def test_missing_base_file(tmp_path):
    with pytest.raises(ConfigError, match="eb-kit.ini"):
        load_config(tmp_path, ENV)

def test_missing_file_named_by_env_var(repo):                # Review Focus 5
    with pytest.raises(ConfigError, match="nope.ini"):
        load_config(repo, {**ENV, "EB_KIT_CONFIG": "/nope.ini"})
```

- [ ] **Step 4: Убедиться, что тесты падают**

Run: `uv run pytest tests/test_config.py -q`
Expected: ошибка импорта `ebkit.config`.

- [ ] **Step 5: Реализовать `scripts/ebkit/config.py`**

Решения, которые тесты не определяют полностью:

- Разрешённые секции и ключи заданы одной константой `SCHEMA`; все ключи
  обязательны после слияния, пустым может быть только `standard_modulepath`.
- Парсер: `ConfigParser(interpolation=ExtendedInterpolation())`,
  `optionxform = str`. Сначала читаются файлы и проверяются по `SCHEMA`, потом
  добавляется секция `env` из `environ` с заменой `$` на `$$` в значениях.
- Локальный файл: путь из `EB_KIT_CONFIG`, если переменная задана (файл обязан
  существовать); иначе `eb-kit.local.ini` в `repo_root`, если он есть.
- Каждый путь: `os.path.expanduser`, относительный — от `repo_root`, затем
  `Path.resolve(strict=False)`. Списки делятся по `:`, пустые элементы
  отбрасываются, повторы убираются с сохранением порядка.
- Ошибки `configparser` (`Error` и её наследники) и `ValueError` парсера
  превращаются в `ConfigError` с именем файла и ключа.
- Проверка разделения: ошибка, если `dev_prefix` равен стандартному пути, лежит
  внутри него или является его родителем.

- [ ] **Step 6: Прогнать проверки**

Run: `uv run ruff format . && uv run ruff check . && uv run pyrefly check && uv run pytest -q`
Expected: всё зелёное.

- [ ] **Step 7: Commit**

```bash
git add pyproject.toml uv.lock .python-version .gitignore eb-kit.ini scripts tests
git rm --cached main.py 2>/dev/null; git commit -m "feat: add eb-kit INI config loader"
```

### Task 2: Окружение для EasyBuild и Lmod

**Files:**
- Modify: `scripts/ebkit/config.py`
- Test: `tests/test_env.py`

**Interfaces:**
- Consumes: `KitConfig`, `load_config` из задачи 1.
- Produces:

```python
ENV_KEYS: tuple[str, ...] = (
    "EASYBUILD_INSTALLPATH",
    "EASYBUILD_SOURCEPATH",
    "EASYBUILD_BUILDPATH",
    "EASYBUILD_ROBOT_PATHS",
    "MODULEPATH",
)


def build_env(config: KitConfig) -> dict[str, str]: ...
```

- [ ] **Step 1: Сверить форму `EASYBUILD_ROBOT_PATHS`**

Открыть <https://docs.easybuild.io/using-easybuild/> (раздел про добавление
путей к robot search path) и подтвердить, что пустой элемент в конце списка
(`/path:`) сохраняет стандартные пути. Если в 5.4.2 это не так, остановиться и
сообщить.

- [ ] **Step 2: Написать падающие тесты в `tests/test_env.py`**

```python
def test_build_env_values(repo):
    write_local(
        repo,
        "[modules]\nstandard_modulepath = /apps/modules/all:/apps/x\n"
        "dev_prefix = /scratch/dev\n",
    )
    env = build_env(load_config(repo, ENV))
    assert env == {
        "EASYBUILD_INSTALLPATH": "/scratch/dev",
        "EASYBUILD_SOURCEPATH": "/scratch/dev/sources",
        "EASYBUILD_BUILDPATH": "/tmp/alice/eb-build",
        "EASYBUILD_ROBOT_PATHS": f"{repo}/easyconfigs:",
        "MODULEPATH": "/apps/modules/all:/apps/x:/scratch/dev/modules/all",
    }
    assert tuple(env) == ENV_KEYS  # порядок фиксирован


def test_no_standard_modulepath(repo):
    assert build_env(load_config(repo, ENV))["MODULEPATH"] == (
        "/home/alice/eb-dev/modules/all"
    )


def test_empty_extra_robot_paths_omits_variable(repo):
    write_local(repo, "[easybuild]\nextra_robot_paths =\n")
    assert "EASYBUILD_ROBOT_PATHS" not in build_env(load_config(repo, ENV))
```

Последний тест требует разрешить пустой `extra_robot_paths` в `SCHEMA`.

- [ ] **Step 3: Убедиться, что тесты падают**

Run: `uv run pytest tests/test_env.py -q`
Expected: `ImportError: cannot import name 'build_env'`.

- [ ] **Step 4: Реализовать `build_env` и `ENV_KEYS`**

- [ ] **Step 5: Прогнать проверки**

Run: `uv run ruff format . && uv run ruff check . && uv run pyrefly check && uv run pytest -q`
Expected: всё зелёное.

- [ ] **Step 6: Commit**

```bash
git add scripts/ebkit/config.py tests/test_env.py
git commit -m "feat: build EasyBuild and Lmod environment from config"
```

### Task 3: Команда `eb-kit`

**Files:**
- Create: `scripts/ebkit/cli.py`, `scripts/eb-kit` (права 755)
- Modify: `README.md`
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: `REPO_ROOT`, `ConfigError`, `load_config`, `build_env`, `ENV_KEYS`.
- Produces:

```python
def main(
    argv: Sequence[str],
    environ: Mapping[str, str],
    repo_root: Path = REPO_ROOT,
) -> int: ...
```

`scripts/eb-kit`:

```python
#!/usr/bin/env python3
import os
import sys

from ebkit.cli import main

sys.exit(main(sys.argv[1:], os.environ))
```

- [ ] **Step 1: Написать падающие тесты в `tests/test_cli.py`**

Вызовы `main([...], ENV, repo)` с `capsys`; для `run` — настоящий подпроцесс.

```python
def test_show_json(repo, capsys):
    assert main(["show", "--json"], ENV, repo) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["dev_prefix"] == "/home/alice/eb-dev"
    assert data["config_files"] == [str(repo / "eb-kit.ini")]
    assert data["standard_modulepath"] == []
    assert data["env"]["EASYBUILD_INSTALLPATH"] == "/home/alice/eb-dev"
    assert set(data) == {
        "config_files",
        "kb_dir",
        "inbox_dir",
        "standard_modulepath",
        "dev_prefix",
        "sourcepath",
        "buildpath",
        "extra_robot_paths",
        "env",
    }


def test_show_text_lists_every_env_key(repo, capsys):
    assert main(["show"], ENV, repo) == 0
    out = capsys.readouterr().out
    assert all(key in out for key in ENV_KEYS)


def test_env_is_safe_to_eval(repo):  # Review Focus 4
    write_local(repo, "[modules]\ndev_prefix = /scratch/my dev's\n")
    # вывод main(["env"]) выполнить в `sh -c '<вывод>; printf %s "$EASYBUILD_INSTALLPATH"'`
    # -> "/scratch/my dev's"; каждая строка вывода начинается с "export "


def test_run_sets_env_and_returns_exit_code(repo):
    code = main(
        [
            "run",
            "--",
            "sh",
            "-c",
            'test "$EASYBUILD_INSTALLPATH" = /home/alice/eb-dev && exit 7',
        ],
        {**ENV, "PATH": os.environ["PATH"]},
        repo,
    )
    assert code == 7


def test_run_overrides_preexisting_easybuild_var(repo):
    env = {**ENV, "PATH": os.environ["PATH"], "EASYBUILD_INSTALLPATH": "/prod"}
    assert (
        main(
            [
                "run",
                "--",
                "sh",
                "-c",
                'test "$EASYBUILD_INSTALLPATH" = /home/alice/eb-dev',
            ],
            env,
            repo,
        )
        == 0
    )


def test_run_keeps_other_environment(repo):
    env = {**ENV, "PATH": os.environ["PATH"], "KEEP_ME": "1"}
    assert main(["run", "--", "sh", "-c", 'test "$KEEP_ME" = 1'], env, repo) == 0


def test_run_unknown_command(repo, capsys):
    assert (
        main(
            ["run", "--", "no-such-command-xyz"],
            {**ENV, "PATH": os.environ["PATH"]},
            repo,
        )
        == 127
    )
    assert "no-such-command-xyz" in capsys.readouterr().err


def test_config_error_exits_2(repo, capsys):
    write_local(repo, "[modulez]\n")
    assert main(["run", "--", "true"], ENV, repo) == 2
    assert capsys.readouterr().err.startswith("eb-kit: ")


def test_run_without_command_is_usage_error(repo):
    with pytest.raises(SystemExit) as exc:
        main(["run"], ENV, repo)
    assert exc.value.code == 2


def test_entry_point_script():
    result = subprocess.run(
        [sys.executable, "scripts/eb-kit", "show", "--json"],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )
    assert result.returncode == 0 and "dev_prefix" in result.stdout
```

- [ ] **Step 2: Убедиться, что тесты падают**

Run: `uv run pytest tests/test_cli.py -q`
Expected: ошибка импорта `ebkit.cli`.

- [ ] **Step 3: Реализовать `scripts/ebkit/cli.py` и `scripts/eb-kit`**

- `argparse` с подкомандами `show [--json]`, `env`, `run` (остаток командной
  строки через `nargs=argparse.REMAINDER`, ведущий `--` отбрасывается).
- `env`: по строке `export ИМЯ=<shlex.quote(значение)>` в порядке `ENV_KEYS`.
- `run`: `subprocess.call(cmd, env={**environ, **build_env(cfg)})`.
  `FileNotFoundError` — сообщение в stderr и код 127; отрицательный код
  возврата (сигнал) превращается в `128 + номер сигнала`.
- `show` без `--json`: строки `ключ = значение`, затем блок переменных
  окружения.
- `chmod 755 scripts/eb-kit`.

- [ ] **Step 4: Прогнать проверки**

Run: `uv run ruff format . && uv run ruff check . && uv run pyrefly check && uv run pytest -q`
Expected: всё зелёное.

- [ ] **Step 5: Описать использование в `README.md`**

Коротко: назначение кита, как создать `eb-kit.local.ini` (пример с
`standard_modulepath` и `dev_prefix`), три команды, пример
`scripts/eb-kit run -- eb -x foo.eb` и
`scripts/eb-kit run -- bash -lc 'module avail'`, правило «dev-путь в конце
`MODULEPATH`».

- [ ] **Step 6: Проверить руками**

Run: `scripts/eb-kit show && scripts/eb-kit env && scripts/eb-kit run -- sh -c 'echo $MODULEPATH'`
Expected: в последней строке путь, оканчивающийся на `eb-dev/modules/all`.

- [ ] **Step 7: Commit**

```bash
git add scripts/ebkit/cli.py scripts/eb-kit tests/test_cli.py README.md
git commit -m "feat: add eb-kit show, env and run commands"
```
