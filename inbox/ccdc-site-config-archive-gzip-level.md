---
type: issue
status: draft
eb_major: [5]
eb_version: "5.4.0"
software: "ccdc"
toolchain: [GCCcore-12.3.0]
signature: "test_archive_rebuild_is_reproducible"
site_scope: generic
tags: [easybuild, reproducibility, checksum]
aliases: ["gzip compression level", "архив site-config не воспроизводится"]
related: []
evidence: "Локальный прогон test_ccdc_easyconfig.py на Python 3.14.10 и 3.15.2."
verified_at:
verified_by: ""
review_after:
---
# Архив site-config для CCDC не воспроизводится байт в байт на Python 3.15

## Симптом

В проекте с рецептом `ccdc-2026.2.0-GCCcore-12.3.0.eb` локально выполнена команда

```bash
python3.14 -B -m unittest discover -s easybuild/tests -p 'test_ccdc_easyconfig.py'
```

На Python 3.14.10 прошли 20 тестов с временными файлами и имитацией
запуска CCDC. На Python 3.15.2 прошли 19 из 20. В
`test_archive_rebuild_is_reproducible` отличались байты gzip при одинаковом
содержимом tar. Упаковщик `make_archive.py` не задаёт уровень сжатия.
В проверенных окружениях по умолчанию использовались соответственно
`9` и `6`.

Архив `ccdc-site-config-2026.2.0-1.tar.gz` — источник
[рецепта CCDC](ccdc-2026-2-shared-csd.md) с SHA-256 в easyconfig-файле,
поэтому пересобранный с другим уровнем сжатия архив не пройдёт проверку
контрольной суммы.

## Причина

Уровень сжатия gzip по умолчанию различается между версиями Python, а
упаковщик его не задаёт.

## Решение

Задать уровень сжатия в `make_archive.py` явно. С уровнем `9` получена
точная копия исходного архива.

## Проверка

Тест `test_archive_rebuild_is_reproducible` должен проходить на обеих
версиях Python. После исправления упаковщика прогон не повторялся.
