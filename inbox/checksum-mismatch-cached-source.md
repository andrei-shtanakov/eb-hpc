---
type: issue
status: draft
eb_major: [5]
eb_version: "5.4.0"
software: "copilot-cli"
toolchain: [system]
signature: "Checksum verification for using failed"
site_scope: generic
tags: [easybuild, step/fetch]
aliases: ["checksum verification failed"]
related: []
evidence: "tests/fixtures/logs/checksum-failed.log"
verified_at:
verified_by: ""
review_after:
---
# Контрольная сумма не совпала с файлом из каталога исходников

## Симптом

Сборка падает на шаге `fetch`, метод `checksum_step`, меньше чем за секунду,
без загрузки:

```text
>> /opt/easybuild/sources/c/copilot-cli/copilot-linux-x64.tar.gz [SHA256: 039933c9...]
== FAILED: Installation ended unsuccessfully: Checksum verification for
   /opt/easybuild/sources/c/copilot-cli/copilot-linux-x64.tar.gz using 42a1593b... failed.
```

Первая сумма — у файла на диске, вторая — из easyconfig-файла.

## Причина

EasyBuild нашёл файл с нужным именем в каталоге исходников и не стал его
скачивать, а содержимое файла не то, которого ждёт easyconfig. Возможные
причины, от частой к редкой:

1. В easyconfig-файле сумма от другой версии или опечатка.
2. Имя файла у апстрима не содержит версии (`copilot-linux-x64.tar.gz`), и в
   каталоге лежит архив другой версии.
3. Апстрим перевыпустил архив под тем же именем.
4. Файл скачался не полностью.

В исходном случае причина не установлена: это гипотезы.

## Решение

Не подставлять новую сумму вслепую. Сначала выяснить, какой файл лежит:

```bash
sha256sum <каталог исходников>/c/copilot-cli/copilot-linux-x64.tar.gz
```

и сравнить с суммой, которую публикует апстрим для нужной версии.

- Файл верный, сумма в easyconfig-файле нет: исправить сумму
  (`eb <файл>.eb --inject-checksums sha256 --force` перезапишет её по файлу
  на диске).
- Файл от другой версии: не трогать общий каталог, положить верный архив в
  личный каталог исходников, он стоит первым в `sourcepath`. Чтобы версии
  больше не путались, сохранять архив под именем с версией:

  ```python
  sources = [
      {
          "download_filename": "copilot-linux-x64.tar.gz",
          "filename": "%(name)s-%(version)s-linux-x64.tar.gz",
      }
  ]
  ```

## Проверка

```bash
scripts/eb-kit run -- eb copilot-cli-1.0.129.eb --fetch
```

Шаг `fetch` должен пройти без ошибки контрольной суммы. На кластере решение
не проверялось.
