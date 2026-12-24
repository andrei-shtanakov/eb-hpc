---
type: software
status: draft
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
aliases: []
dependencies: [PythonDS/v1.6, OpenEye/2026.1.0]
related: []
evidence: "Тред OpenEye: предоставленные скрипты, метаданные wheel, ошибка sanity check и последующий вывод успешной сборки; runtime acceptance не показана."
verified_at:
verified_by: ""
review_after:
---
# OpenEye Toolkits 2026.1.0 внутри PythonDS/v1.6

## Особенности сборки

Источник — обсуждение подготовки OpenEye-toolkits/2026.1.0-PythonDS-v1.6,
предоставленные easyconfig, обёртки и вывод пользователя со сборки.
Точная версия EasyBuild в обсуждении не приведена; eb_major ниже обозначает
целевой контекст KB, а не доказанную совместимость с каждой версией EasyBuild.

OpenEye/2026.1.0 предоставляет приложения и C++ toolkit; Python API поставляется
отдельно. PythonDS/v1.6 запускает контейнер с Python 3.12.13. Обычный host
Python и добавление host PYTHONPATH не решают задачу: штатные pyds/pyds-exec
очищают PYTHONPATH и LD_LIBRARY_PATH и используют --cleanenv.

Решение — внешний каталог Python-пакетов и отдельная обёртка, без изменения
образа PythonDS или штатных pyds/pyds-exec. Только новый toolkit-модуль зависит
от PythonDS; обычная загрузка PythonDS не подключает OpenEye.

- Рецепт использует Binary и SYSTEM; зависимости —
  ('PythonDS/v1.6', EXTERNAL_MODULE) и ('OpenEye', '2026.1.0', '', SYSTEM).
- Два отдельных источника: OpenEye-toolkits-2026.1.0-PythonDS-v1.6.tar.gz
  со скриптами и openeye_toolkits-2026.1.0-py312-none-manylinux_2_28_x86_64.whl.
  Wheel кладут рядом с архивом в настроенный каталог исходников, не внутрь архива.
- Архив содержит ровно payload/install.sh, payload/openeye-pyds-exec и
  payload/verify.py. Оба источника имеют отдельные SHA256 в easyconfig.
- Проверенный wheel: openeye-toolkits 2026.1.0, Requires-Python >=3.11,<3.15,
  Requires-Dist не объявлены; тег wheel ограничивает эту поставку Python 3.12,
  Linux x86_64 и glibc >=2.28. SHA256 wheel:
  68b848356145c00735bb3a22682fa2f412b186efefddf98b72b158fa941c9db8.
  Для этого wheel Python 3.10 не поддерживается.
- install.sh запускает pip контейнерным Python через штатный pyds-exec:
  --isolated install --no-index --no-deps --no-compile --target.
  На хосте установленный toolkit лежит под корнем установки в python/.
- openeye-pyds-exec подключает корень установки read-only в
  /opt/openeye-toolkits, каталог файла лицензии — в /opt/openeye-license.
  Эти пути относятся к контейнеру, а не к host prefix.
- Обёртка передаёт контейнерные PYTHONPATH и OE_LICENSE через оба префикса
  SINGULARITYENV_ и APPTAINERENV_, добавляет bind mounts и вызывает pyds-exec.
  Сохраняется штатный запуск singularity run --app plenty.
- OE_LICENSE должен указывать на читаемый файл. В заметку не переносится
  site-specific путь лицензии; он требует настройки площадки. Даже import-only
  sanity-команда проходит предварительную проверку доступности файла обёрткой.
- container.sha256 фиксирует образ при установке, но не проверяется автоматически
  при каждом запуске. Версии modulefile и launcher также нужно сохранять отдельно.

## Сборка в eb-hpc

Пути берутся из eb-kit.ini / eb-kit.local.ini, не из примера scratch-установки
в исходном обсуждении. Проверить конфигурацию, затем окружение зависимостей:

```bash
scripts/eb-kit show
eval "$(scripts/eb-kit env)"
module load PythonDS/v1.6 OpenEye/2026.1.0
module list
printf '%s\n' "${PYTHONDS_VERSION:-UNSET}" "${PYTHONDS_CONTAINER:-UNSET}"
command -v eb pyds-exec singularity
pyds-exec python --version
pyds-exec python -m pip --version
pyds-exec getconf GNU_LIBC_VERSION
scripts/eb-kit run -- eb OpenEye-toolkits-2026.1.0-PythonDS-v1.6.eb --dry-run
```

Архив и wheel размещает администратор в разрешённом конфигурацией каталоге
исходников; в общую read-only source tree не писать. После согласования полной
сборки и выбора разрешённого build node команда установки:

```bash
scripts/eb-kit run -- eb OpenEye-toolkits-2026.1.0-PythonDS-v1.6.eb --enforce-checksums
```

Не отключать sanity check или checksum для обхода ошибки.
[Ошибка окружения PythonDS при sanity check](openeye-sanity-pythonds-environment.md)
описана отдельно.

## Проверка модуля и запуск пользователем

```bash
eval "$(scripts/eb-kit env)"
module load OpenEye-toolkits/2026.1.0-PythonDS-v1.6
module list
openeye-pyds-exec python /opt/openeye-toolkits/share/openeye/verify.py
openeye-pyds-exec python /opt/openeye-toolkits/share/openeye/verify.py --license
openeye-pyds-exec python -c 'import numpy, pandas; from openeye import oechem; print(oechem.OEChemGetVersion())'
```

Ожидаемый итог проверки лицензии: OEChem license and molecule operation: PASS.
Версия компонента OEChem может отличаться от версии дистрибутива 2026.1.0.

Запуск своего скрипта: openeye-pyds-exec python script.py input.sdf output.sdf.
Интерактивный Python: openeye-pyds-exec python; выход — exit() или Ctrl+D.
Оболочка: openeye-pyds-exec bash --norc; внутри доступны python и скрипты,
выход — exit. Модули загружаются снаружи, ml внутри контейнера не ожидается.
Стандартные pyds/pyds-exec и host python не получают toolkit автоматически.
Скрипты и данные должны быть видны через разрешённые площадкой bind mounts.

## Границы подтверждения

В обсуждении пользователь предоставил итог Installation ended successfully
для OpenEye-toolkits/2026.1.0-PythonDS-v1.6. Это подтверждает сообщённый успех
сборки; точные изменения после первой ошибки sanity check не приведены.
Локально проверялись checksum wheel/архива, ShellCheck и три теста обёртки
с подставным launcher. Реальные результаты --license, NumPy/pandas и workload
на compute node в треде отсутствуют. Не считать их выполненными.
OEChem-проверка не подтверждает лицензии остальных toolkit и работу GPU.
