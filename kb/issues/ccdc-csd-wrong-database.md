---
type: issue
status: verified
eb_major: [5]
eb_version: "5.4.0"
software: "ccdc"
version: "2026.2.0"
toolchain: [GCCcore-12.3.0]
signature: ""
site_scope: generic
tags: [easybuild, csd, python-api]
aliases: ["CSD.ini root", "EntryReader открывает старую базу", "as546be_ASER.sqlite"]
related: []
evidence: "Вывод EntryReader до и после изменения CSD.ini на рабочем узле. Один старый файл сменился четырьмя файлами общей CSD."
verified_at: 2026-12-24
verified_by: andrei
review_after: 2027-06-24
---
# CCDC открывает старую базу CSD из домашнего каталога

## Симптом

В CCDC 2026.2.0 вызов `io.EntryReader("CSD")` успешно открывал
`as546be_ASER.sqlite` из домашнего каталога. В ней было 1 341 400 записей.
В общей базе ожидались `as601be_CIP.sqlite` и три обновления. Искать в ней
файл со старым именем бесполезно — основной файл сменил имя.

## Причина

Ключ `root` в секции `[General]` пользовательского `CSD.ini` указывал
на старую копию данных. В другом запуске API открыл копию из каталога
установки, хотя `CCDC_TOOLKIT_SQLITE_DATABASE` и `CSD_DATA_DIRECTORY`
в окружении указывали на общую базу. Проверка `os.path.samefile` для
двух одноимённых файлов вернула `False`. Одних переменных в этом случае
не хватило. Приоритет `CSD_dev.ini` в эксперименте не устанавливался.

## Решение

В `~/.config/CCDC/CSD.ini` изменить только `root` в секции `[General]`.
Подставить вместо `<shared>` путь к общей поставке данных на площадке.
Значение заканчивается на **`ccdc-data/`**. Внутри него должен быть
подкаталог `csd/` с файлами SQLite.

```ini
[General]
root=<shared>/ccdc-data/
```

Остальные параметры, включая `LastUpdateReminder`, сохранить. Для
проверки запустить новый процесс API. В этом опыте хватило изменения
`CSD.ini`, симлинк в каталоге установки не понадобился.

## Проверка

После загрузки модуля использовать [встроенный Python CCDC](ccdc-python-module-not-found.md).

```bash
run_csd_python_api <<'PY'
from ccdc import io

with io.EntryReader("CSD") as db:
    print("Databases:", db.file_name)
    print("Entries:", len(db))
PY
```

После изменения `root` API открыл из общего каталога `ccdc-data/csd/`
четыре файла — `as601be_CIP.sqlite`, `Feb26_CIP.sqlite`, `May26_CIP.sqlite`
и `Sep26_CIP.sqlite`. Для этого набора получено **1 469 017 записей**.

Проверяйте пути, а не только число записей. Столько же было в копии из
каталога установки. В этом опыте `db.file_name` возвращал строку для
одного файла и список для нескольких. Цикл по строке выводит отдельные
символы пути. Для диагностики достаточно вывести значение целиком.

Выбор базы в ConQuest (`cq`) проверьте отдельно. После ручного выбора
новый каталог появился в `retained_databases` и `additional_databases`
файла `~/.csds_defaults3`, хотя `database['root']` остался прежним.
Успешный тест API не подтверждает выбор базы в интерфейсе.
