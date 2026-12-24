# eb-hpc

Кит для разработки и тестирования модулей EasyBuild на HPC-кластере через
GitHub Copilot CLI. План проекта: `easybuild-copilot-cli-plan.md`.

Сейчас готов слой конфигурации: команда `scripts/eb-kit`.

## Пути

Все пути задаются конфигурацией, в скриптах их нет.

- `eb-kit.ini` — значения по умолчанию, хранится в git.
- `eb-kit.local.ini` — реальные пути кластера, в git не попадает. Перекрывает
  первый файл по ключам. Другой файл можно указать через `EB_KIT_CONFIG`.

Пример `eb-kit.local.ini`:

```ini
[modules]
; Пусто = взять MODULEPATH из окружения.
standard_modulepath = /apps/easybuild/modules/all
dev_prefix = /scratch/${env:USER}/eb-dev

[easybuild]
; Свои загрузки пишутся в первый путь, общий каталог только читается.
sourcepath = /scratch/${env:USER}/eb-sources:/apps/easybuild/sources
; Свой репозиторий с easyconfig-файлами, клонированный рядом.
extra_robot_paths = ../site-easyconfigs:easyconfigs
```

Существующие модули остаются по стандартному пути. Новые модули ставятся в
`dev_prefix`, а `<dev_prefix>/modules/all` добавляется в конец `MODULEPATH`:
при совпадении имён побеждает стандартный модуль. Если `dev_prefix` пересекается
со стандартным путём, команда не запускается.

В значениях работают подстановки `${секция:ключ}` и `${env:ИМЯ}`, а также `~`.
Каталог сборки по умолчанию — `<dev_prefix>/build`. Если переносите его на
локальный диск узла, берите каталог, принадлежащий только вам, а не
предсказуемый путь в общем `/tmp`.

Относительные пути считаются от корня репозитория, списки пишутся через
двоеточие. Неизвестный ключ или незаданная переменная — ошибка (код 2).

## Команды

```bash
scripts/eb-kit show [--json]        # итоговые пути и переменные окружения
scripts/eb-kit run -- eb -x foo.eb  # запустить команду с этими путями
scripts/eb-kit run -- bash -lc 'module avail'
eval "$(scripts/eb-kit env)"        # то же окружение для ручной работы
```

`run` возвращает код запущенной команды. `module` — функция оболочки, поэтому
вызывается через `bash -lc`.

Скрипты работают на Python 3.9 без сторонних пакетов.

## Разработка

```bash
uv sync
uv run pytest
uv run ruff check . && uv run pyrefly check
```
