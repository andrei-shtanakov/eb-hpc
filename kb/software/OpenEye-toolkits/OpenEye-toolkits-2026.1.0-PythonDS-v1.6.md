---
type: software
status: verified
software: "OpenEye-toolkits"
version: "2026.1.0"
toolchain: [SYSTEM]
versionsuffix: "-PythonDS-v1.6"
moduleclass: "chem"
easyblock: "Binary"
eb_major: [5]
eb_version: ""
site_scope: site
gpu: false
tags: [easybuild, container, python-api]
aliases: ["OpenEye Python API в PythonDS", "openeye-pyds-exec"]
dependencies: [PythonDS/v1.6, OpenEye/2026.1.0]
related: []
evidence: "README рецепта в репозитории easyconfig-файлов площадки; владелец площадки подтвердил, что модуль собран и работает."
verified_at: 2026-12-24
verified_by: andrei
review_after: 2027-06-24
---
# OpenEye Toolkits 2026.1.0 внутри PythonDS/v1.6

Python API OpenEye ставится снаружи контейнера PythonDS и подключается к нему
обёрткой. Образ PythonDS и штатные `pyds`/`pyds-exec` не меняются.

| Рецепт | Назначение |
| --- | --- |
| `OpenEye-toolkits-2026.1.0-PythonDS-v1.6.eb` | Python API, работает через PythonDS/v1.6 |
| `OpenEye-2026.1.0.eb` | Приложения и C++ toolkit на хосте; зависимость модуля с Python API |
| `OpenEye-toolkits-2025.2.3-GCCcore-12.3.0.eb` | Прежний рецепт Python API на обычном Python/GCCcore |

Дальше речь о первом рецепте.

## Особенности сборки

OpenEye/2026.1.0 даёт приложения и C++ toolkit; Python API поставляется
отдельно. PythonDS/v1.6 запускает контейнер с Python 3.12. Python хоста и
`PYTHONPATH` хоста задачу не решают: штатные `pyds`/`pyds-exec` очищают
`PYTHONPATH` и `LD_LIBRARY_PATH` и запускают контейнер с `--cleanenv`.

- Easyblock `Binary`, тулчейн `SYSTEM`. Зависимости:
  `('PythonDS/v1.6', EXTERNAL_MODULE)` и `('OpenEye', '2026.1.0', '', SYSTEM)`.
  Зависимость от Python хоста не добавлять: установку выполняет Python из
  контейнера.
- От PythonDS зависит только новый модуль; обычная загрузка PythonDS OpenEye
  не подключает.
- `install.sh` запускает pip контейнерным Python через `pyds-exec`:
  `--isolated install --no-index --no-deps --no-compile --target`. Пакеты
  ложатся под корень установки в `python/`. Wheel не объявляет зависимостей.
- Установка записывает контрольную сумму образа в `container.sha256`. Хеш
  большого образа считается заметное время. При запуске сумма не проверяется.
- Обе зависимости должны уже существовать как модули; `--robot` не нужен.

## Требования перед сборкой

- Модули `PythonDS/v1.6` и `OpenEye/2026.1.0`, обёртка `pyds-exec`,
  Singularity или Apptainer.
- Внутри PythonDS: Python 3.12, pip, Linux x86_64, glibc не ниже 2.28.
- Чтение образа PythonDS и файла лицензии OpenEye; разрешены bind mounts.
- Модуль PythonDS выгружает часть модулей Python хоста. После загрузки
  зависимостей проверьте, что `eb` по-прежнему запускается.

## Исходники

В каталоге исходников, в `o/OpenEye-toolkits/`, лежат три файла:

```text
OpenEye-toolkits-2026.1.0-PythonDS-v1.6.tar.gz
SHA256SUMS
openeye_toolkits-2026.1.0-py312-none-manylinux_2_28_x86_64.whl
```

- Wheel кладётся отдельно, не внутрь архива, и не хранится в git. Его берут
  из утверждённого источника OpenEye. SHA256:
  `68b848356145c00735bb3a22682fa2f412b186efefddf98b72b158fa941c9db8`.
- Тег wheel ограничивает поставку Python 3.12, Linux x86_64 и glibc 2.28+.
- Архив содержит ровно `payload/install.sh`, `payload/openeye-pyds-exec` и
  `payload/verify.py`.
- Обе суммы закреплены в easyconfig-файле. Проверка файлов:
  `sha256sum -c SHA256SUMS` и `tar -tzf <архив>`.
- Для сборки в префикс разработки файлы кладут в личный каталог исходников;
  в общий каталог не писать.

## Сборка

Пути берутся из `eb-kit.ini` и `eb-kit.local.ini`.

```bash
scripts/eb-kit show
eval "$(scripts/eb-kit env)"
module load PythonDS/v1.6 OpenEye/2026.1.0
module list
command -v eb pyds-exec singularity
printf '%s\n' "${PYTHONDS_VERSION:-UNSET}"
test -r "$PYTHONDS_CONTAINER" && test -r "$OE_LICENSE"
pyds-exec python --version
pyds-exec python -m pip --version
pyds-exec getconf GNU_LIBC_VERSION
scripts/eb-kit run -- eb OpenEye-toolkits-2026.1.0-PythonDS-v1.6.eb --dry-run
```

Ожидается `PYTHONDS_VERSION=v1.6`, Python 3.12 и glibc не ниже 2.28. Если в
контейнере нет pip, это решается с сопровождающим PythonDS до сборки.

Полная сборка, после согласования:

```bash
scripts/eb-kit run -- eb OpenEye-toolkits-2026.1.0-PythonDS-v1.6.eb --enforce-checksums
```

Получается модуль `OpenEye-toolkits/2026.1.0-PythonDS-v1.6`. Sanity check и
проверку контрольных сумм не отключать.

## Проверка модуля

В новой сессии. Каталог модулей добавляют через `module use <prefix>/modules/all`,
если его нет в `MODULEPATH`.

```bash
module load OpenEye-toolkits/2026.1.0-PythonDS-v1.6
command -v openeye-pyds-exec
openeye-pyds-exec python /opt/openeye-toolkits/share/openeye/verify.py
openeye-pyds-exec python /opt/openeye-toolkits/share/openeye/verify.py --license
```

Проверка лицензии должна закончиться строкой
`OEChem license and molecule operation: PASS`.

Совместная работа с библиотеками PythonDS:

```bash
openeye-pyds-exec python - <<'PY'
import numpy
import pandas
from openeye import oechem

mol = oechem.OEGraphMol()
assert oechem.OESmilesToMol(mol, "CCO")
assert mol.NumAtoms() == 3
print("OEChem:", oechem.OEChemGetVersion())
PY
```

- Версия компонента OEChem может отличаться от версии поставки 2026.1.0.
- Проверка OEChem не подтверждает лицензии остальных toolkit и работу GPU.
  Проверяйте те API, которые нужны пользователю, и повторяйте нагрузку на
  вычислительном узле через планировщик.
- `openeye-pyds-exec python -m pip check` и `pyds-exec python -m pip check`:
  сравнение двух выводов отделяет старые проблемы PythonDS от новых.
- `sha256sum -c "$OPENEYE_PYDS_ROOT/container.sha256"` показывает, тот ли
  образ, что был при установке.

## Запуск пользователем

Модуль сам загружает PythonDS/v1.6 и OpenEye/2026.1.0.

| Задача | Команда |
| --- | --- |
| Скрипт | `openeye-pyds-exec python script.py input.sdf output.sdf` |
| Интерактивный Python | `openeye-pyds-exec python`, выход `exit()` или Ctrl+D |
| Оболочка в контейнере | `openeye-pyds-exec bash --norc`, выход `exit` |

- Скрипты и данные должны быть видны внутри контейнера, то есть лежать в
  каталогах, которые подключает обёртка PythonDS площадки.
- Модули загружают на хосте до входа в контейнер; `ml` внутри не работает.
- В пакетных заданиях используются те же `module load` и `openeye-pyds-exec`.
- Штатные `pyds`, `pyds-exec` и `python` хоста toolkit не получают.

## Как работает обёртка

`openeye-pyds-exec` вызывает штатный `pyds-exec` и сохраняет его запуск
`singularity run --app plenty`. Для дочернего процесса она задаёт
`PYTHONPATH` и `OE_LICENSE` через оба префикса, `SINGULARITYENV_` и
`APPTAINERENV_`, и добавляет подключения только на чтение:

| На хосте | В контейнере |
| --- | --- |
| Каталог установки toolkit | `/opt/openeye-toolkits` |
| Каталог с файлом лицензии | `/opt/openeye-license` |

Поэтому `/opt/openeye-toolkits/share/openeye/verify.py` — путь внутри
контейнера, а не на хосте. `OE_LICENSE` должен указывать на читаемый файл
хоста; запасной путь задан в самой обёртке и зависит от площадки. Приложения
OpenEye с хоста обёртка в контейнер не подключает.

## Типовые сбои

| Симптом | Что проверить |
| --- | --- |
| `load PythonDS/v1.6 first` | `module list`, `PYTHONDS_VERSION`, `PYTHONDS_CONTAINER`, `command -v pyds-exec`. Обёртка требует `PYTHONDS_VERSION=v1.6`; путь в `/opt` ни при чём |
| Файл лицензии не читается | `OE_LICENSE` и права на файл. Читаемый файл нужен даже для проверки импорта: обёртка подключает его каталог |
| Ошибка контрольной суммы | Имена и содержимое обоих источников. Проверку не отключать |
| Ошибка импорта или разделяемой библиотеки | Версию Python в контейнере, архитектуру, системные библиотеки, подключения; воспроизвести через обёртку |
| Не найден скрипт или входной файл | Виден ли каталог внутри PythonDS, а не только на хосте |

## Сопровождение

- Изменения в `payload/` нужно внести и в архив, затем обновить его сумму в
  easyconfig-файле и в `SHA256SUMS`. Переупаковка может изменить сумму архива
  даже при неизменных скриптах.
- Сумму wheel менять только при смене самого wheel.
- Для другого wheel, образа PythonDS или версии Python создаётся новый рецепт
  с новой версией, а закреплённые входные данные не подменяются.
- Локальные проверки скриптов: `bash -n`, `shellcheck` и
  `python3 -m unittest discover -s tests -v`. Они работают с подставной
  обёрткой и не заменяют проверку с настоящим контейнером и лицензией.

## Границы подтверждения

Владелец площадки подтвердил, что модуль собран и работает. Какие проверки из
раздела «Проверка модуля» при этом выполнялись (лицензия, NumPy и pandas,
нагрузка на вычислительном узле), не записано. При первой сборке sanity check
упал с `load PythonDS/v1.6 first`; что изменилось перед удачной сборкой, не
установлено. Версия EasyBuild, которой шла сборка, не записана.
