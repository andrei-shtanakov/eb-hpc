---
type: issue
status: verified
eb_major: [5]
eb_version: "5.4.0"
software: "ccdc"
version: "2026.2.0"
toolchain: [GCCcore-12.3.0]
signature: "ModuleNotFoundError: No module named 'ccdc'"
site_scope: generic
tags: [easybuild, python-api]
aliases: ["CCDC Python API import", "run_csd_python_api"]
related: []
evidence: "Вывод на кластере. В системном Python 3.9.25 импорт завершился ошибкой, в комплектном Python 3.11.16 прошёл."
verified_at: 2026-12-24
verified_by: andrei
review_after: 2027-06-24
---
# После загрузки CCDC команда python выдаёт ModuleNotFoundError при import ccdc

## Симптом

После загрузки модуля `ccdc/2026.2.0-GCCcore-12.3.0` команда `python`
запускала системный Python 3.9.25. На `import ccdc` он отвечал

```text
ModuleNotFoundError: No module named 'ccdc'
```

## Причина

Модуль добавляет в `PATH` каталог `ccdc-software/csd-python-api` с
командой `run_csd_python_api`. Пакет `ccdc` установлен в отдельном
окружении Miniconda из поставки CCDC. В проверенной установке это
Python 3.11.16.

## Решение

Запускать код через `run_csd_python_api`. Без аргументов откроется
интерактивная сессия, для файла подойдёт `run_csd_python_api script.py`.
В этой сборке команда активирует окружение и передаёт аргументы Python.
Для этого не требуется добавлять `miniconda/bin` в общий `PATH` модуля
или задавать `PYTHONHOME` и `PYTHONPATH`.

## Проверка

В оболочке с загруженным модулем выполнить

```bash
run_csd_python_api <<'PY'
import sys
import ccdc
from ccdc import io

print("Python:", sys.executable)
print("CCDC:", ccdc.__file__)
PY
```

В сеансе на кластере оба импорта прошли. Путь интерпретатора заканчивался
на `csd-python-api/miniconda/bin/python`, путь пакета — на
`python3.11/site-packages/ccdc/__init__.py`. Если импорт работает,
[проверьте, какую базу открыл API](ccdc-csd-wrong-database.md).
