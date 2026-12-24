---
type: issue
status: draft
eb_major: [5]
eb_version: ""
software: "OpenEye-toolkits"
toolchain: []
signature: "openeye-pyds-exec: load PythonDS first"
site_scope: site
tags: [easybuild, sanity-check]
aliases: []
related: []
evidence: "Тред OpenEye: предоставленные скрипты, метаданные wheel, ошибка sanity check и последующий вывод успешной сборки; runtime acceptance не показана."
verified_at:
verified_by: ""
review_after:
---
# OpenEye sanity check: load PythonDS/v1.6 first

## Симптом

При sanity check сборка останавливается до запуска контейнера:

```text
openeye-pyds-exec: load PythonDS/v1.6 first
```

Проверочная команда использует контейнерный путь
/opt/openeye-toolkits/share/openeye/verify.py. Сам этот путь не является причиной
приведённого отказа: обёртка ещё не вызвала pyds-exec.

## Причина

Непосредственное условие отказа в предоставленной обёртке:
[[ ${PYTHONDS_VERSION:-} == v1.6 ]]. Переменная в окружении проверки не задана
или отличается от v1.6. Сообщение не доказывает отсутствие modulefile как такового.
Почему нужное окружение не дошло до sanity check, в треде не установлено.

## Диагностика и решение

```bash
eval "$(scripts/eb-kit env)"
module load PythonDS/v1.6
module list
printf '%s\n' "${PYTHONDS_VERSION:-UNSET}" "${PYTHONDS_CONTAINER:-UNSET}"
command -v pyds-exec
```

Проверить объявление зависимости ('PythonDS/v1.6', EXTERNAL_MODULE), порядок
загрузки/выгрузки и окружение sanity-команды в данных диагностики сборки.
Читать упавший лог через scripts/eb-log-digest по правилам проекта, не открывать
полный build log напрямую. Загрузка зависимости в родительской оболочке ещё
не подтверждает её присутствие в процессе проверки EasyBuild.
Не менять /opt-путь и не отключать sanity check как предполагаемое решение.

## Проверка

После исправления окружения повторить import-only и license-проверки из
[заметки об интеграции](../kb/software/OpenEye-toolkits/OpenEye-toolkits-2026.1.0-PythonDS-v1.6.md), затем workload на compute node.

## Что известно

Позднее тот же модуль был собран, и владелец площадки подтвердил, что он
работает. Что изменилось между двумя попытками, не записано. Это незакрытая
диагностика, а не подтверждённый способ устранить ошибку.
