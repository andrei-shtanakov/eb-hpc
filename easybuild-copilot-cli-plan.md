---
title: "Скиллы Copilot CLI и база знаний для EasyBuild: черновик плана"
date: 2026-12-24
status: draft
source: "https://cursor.com/canvas/store-9ba8eb11-4810-4237-9693-9f14c5a95dcf/f969cf65-94ab-4539-92a4-d66c735fbb3e"
---

# Скиллы Copilot CLI и база знаний для EasyBuild: черновик плана

> Исследование состояния GitHub Copilot CLI, EasyBuild 5.4.2 и Obsidian на 24 декабря 2026 года и черновик архитектуры: структура монорепозитория, скиллы, детерминированные скрипты, безопасная двухзонная база знаний в Markdown (kb/ и inbox/), правила безопасности и методика оффлайн-оценки с защитой от «тихих» ошибок.

## Содержание

- [Обзор и архитектура](#overview)
- [Исследование Copilot CLI](#copilot)
- [Исследование EasyBuild и тестирования](#easybuild)
- [Дизайн базы знаний (Obsidian-стиль)](#kb)
- [Набор скиллов и скриптов для MVP](#mvp)
- [Безопасность, узлы и CI](#safety)
- [Оценка качества и регрессии](#evals)
- [Поэтапный план внедрения](#phases)
- [Открытые вопросы для старта](#open)
- [Источники](#sources)

<a id="overview"></a>
## Обзор и архитектура

Предлагается один git-репозиторий из трёх слоёв. Скиллы Copilot CLI описывают процедуры короткими инструкциями. Детерминированные скрипты делают поиск, разбор логов, проверки и создание заметок. База знаний из обычных Markdown-файлов с YAML-frontmatter хранит опыт: софт, easyblocks, тулчейны, известные ошибки и рецепты. Её можно открыть как хранилище Obsidian, а агент читает её через скрипты и точечное чтение файлов, не загружая всё целиком.

```mermaid
flowchart LR
    user(["Андрей<br/>запрос в Copilot CLI"])
    cli["Copilot CLI<br/>выбирает скилл по description"]
    skill["SKILL.md + scripts/<br/>процедура и команды"]
    scripts["eb-kb-*, eb-log-digest<br/>поиск, lint, разбор логов"]
    kb["kb/ (Obsidian vault)<br/>Markdown + YAML, git"]
    eb["EasyBuild / Lmod / Slurm<br/>сборка и проверка модулей"]
    user --> cli
    cli --> skill
    skill --> scripts
    scripts -->|"читает и пишет"| kb
    skill -->|"eb, module, sbatch"| eb
    eb -.->|"решённые проблемы"| kb
```

Рекомендация по репозиторию: один монорепозиторий, но хранилище Obsidian размещается в подпапке kb/, а не в корне. Так в Obsidian не попадают служебные каталоги (.github/, scripts/, tests/, конфиги и фикстуры логов), .obsidian/ хранится внутри kb/ (в .gitignore, кроме общих настроек вроде app.json и templates), а Copilot CLI запускается из корня и видит всё сразу. Изменение скрипта, скилла, .eb-рецепта и заметки идёт одним PR, поэтому знания не протухают отдельно от кода. Отдельный приватный репозиторий для kb/ нужен только если код и скиллы потом станут публичными.

**Один репозиторий**

- Одна версия скиллов, скриптов и схемы заметок, один PR на изменение.
- Простая установка: клонировать и запустить scripts/install.sh.
- Линтер базы и тесты скиллов запускаются в одном CI.

**Отдельный репозиторий базы**

- Базу можно открывать в Obsidian и синхронизировать отдельно от кода.
- Разные права доступа: код общий, площадочные заметки могут быть внутренними.
- Цена: скиллам нужен настраиваемый путь к базе (переменная EB_KB_DIR).

```
eb-copilot-kit/                     # один git-репозиторий: скиллы, скрипты, база знаний
├── README.md
├── AGENTS.md                       # короткие постоянные правила: пути к базе, запреты, команды проверки
├── .env.example                    # схема локальных настроек кластера (.env.local в .gitignore)
├── plugin.json                     # манифест плагина Copilot CLI (для раздачи команде)
├── .github/
│   ├── copilot-instructions.md     # короткие жёсткие правила (login/compute, EB4/5, указатели на kb/ и scripts/)
│   ├── instructions/
│   │   └── easyconfigs.instructions.md   # applyTo: "**/*.eb"
│   ├── agents/
│   │   └── eb-log-analyst.agent.md # субагент: разбирает длинный лог в отдельном контексте
│   ├── hooks/
│   │   └── kb-guard.json           # preToolUse: не пускать секреты в базу, не писать в прод
│   └── workflows/ci.yml            # быстрый офлайн-CI (lint, pytest, ruff, shellcheck, gitleaks)
├── skills/                         # скиллы в формате Agent Skills (SKILL.md; также .github/skills/)
│   ├── eb-scaffold/
│   │   ├── SKILL.md
│   │   └── assets/easyconfig.template.eb
│   ├── eb-diagnose/
│   │   ├── SKILL.md
│   │   └── references/error-patterns.md
│   ├── eb-review/
│   ├── eb-test-module/
│   ├── eb-kb-capture/
│   └── eb-bump/
├── scripts/                        # stdlib Python 3.9+ / Bash, read-only по умолчанию, --json, компактный stdout
│   ├── eb-kb-search
│   ├── eb-kb-lint
│   ├── eb-kb-index
│   ├── eb-kb-new
│   ├── eb-log-digest
│   ├── eb-lint                     # статическая проверка .eb (AST + поля + EB4/EB5 + опционально --check-style)
│   ├── eb-dryrun                   # обёртка над eb -x --disable-extended-dry-run-ignore-errors
│   ├── eb-check-module             # read-only Lmod/ldd/RPATH, --sanity-check-only, генератор sbatch (--submit)
│   └── install.sh                  # симлинки в ~/.copilot/skills и PATH
├── tests/
│   ├── fixtures/                   # обезличенные фрагменты EB-логов и эталонные .eb
│   ├── evals/                      # золотой набор задач и валидаторы для оффлайн-оценки
│   └── test_*.py
├── easyconfigs/                    # опционально: локальные/кастомные .eb (или отдельный репо)
├── inbox/                          # черновики заметок от агента (status: draft), не участвуют в авто-поиске
└── kb/                             # корень Obsidian vault (.obsidian/ внутри, только проверенные заметки)
    ├── index.md                    # главная MOC
    ├── mocs/                       # карты содержания: toolchains, moduleclasses, clusters
    ├── software/<Name>/<Name>-<version>-<toolchain>.md
    ├── easyblocks/
    ├── toolchains/
    ├── issues/                     # атомарные заметки «ошибка -> причина -> решение»
    ├── recipes/                    # проверенные процедуры (bump, PR, тесты)
    ├── clusters/                   # только обезличенная топология, очереди, MODULEPATH, без секретов
    ├── templates/                  # шаблоны заметок для человека и для eb-kb-new
    └── .index/                     # генерируемый индекс (JSON/SQLite), в git не обязателен
```

<a id="copilot"></a>
## Исследование Copilot CLI

Copilot CLI поддерживает агентские скиллы в открытом формате Agent Skills: папка с обязательным файлом SKILL.md, в начале которого YAML-frontmatter с обязательными полями name и description. Рядом можно положить скрипты, справочные файлы и шаблоны.

| Механизм | Где лежит | Когда срабатывает |
| --- | --- | --- |
| Скиллы проекта | .github/skills/, .claude/skills/, .agents/skills/ | Copilot сам выбирает по description; можно вызвать через /имя |
| Личные скиллы | ~/.copilot/skills/, ~/.agents/skills/ | Во всех локальных проектах |
| Личные скиллы в облаке | .copilot/skills/ в репозитории dotfiles | Облачные сессии Copilot (с 17 декабря 2026) |
| Кастомные агенты | .github/agents/*.agent.md, ~/.copilot/agents/ | По выбору, по описанию или copilot --agent |
| Инструкции | ~/.copilot/copilot-instructions.md, .github/copilot-instructions.md, AGENTS.md, *.instructions.md | Всегда, в рамках своей области |
| MCP-серверы | ~/.copilot/mcp-config.json, .mcp.json, .github/mcp.json | По необходимости, инструментами сервера |
| Хуки | .github/hooks/*.json, ~/.copilot/hooks/ | Детерминированно на событиях сессии |
| Плагины | plugin.json + skills/, маркетплейс | После copilot plugin install |

### Ленивая загрузка и экономия контекста

- По спецификации Agent Skills сначала загружаются только name и description (около 100 токенов на скилл), тело SKILL.md читается при активации (рекомендуется до 5000 токенов и до 500 строк), а файлы из scripts/, references/ и assets/ читаются только когда нужны.
- Поэтому базу знаний не стоит класть внутрь скиллов: SKILL.md должен содержать шаги и команду поиска, а подробности агент достаёт скриптом eb-kb-search.
- Постоянные правила (пути, запреты, команды проверки) лучше держать короткими в AGENTS.md, а правила только для .eb-файлов вынести в *.instructions.md с applyTo.
- Длинный лог сборки удобно разбирать субагентом eb-log-analyst: делегированная работа идёт в отдельном контекстном окне.

### Управление и распространение

- В сессии: /skills list, /skills reload, /skills get ИМЯ, /skills add КАТАЛОГ. Из терминала: copilot skill list | add | enable | disable.
- Флаг --add-dir=PATH открывает доступ к каталогу и подгружает его скиллы и агентов, --plugin-dir=DIRECTORY подключает плагин из локальной папки.
- Скиллы также ставятся через gh skill в GitHub CLI.
- Плагины ставятся из маркетплейса: copilot plugin install ИМЯ@МАРКЕТПЛЕЙС. Прямая установка из репозитория или локального пути помечена как устаревшая, поэтому для команды стоит завести свой маркетплейс через copilot plugin marketplace add.
- Поле allowed-tools во frontmatter заранее разрешает инструменты, но документация предупреждает: в Copilot CLI отсутствие инструмента в списке не гарантирует запрос подтверждения, а shell лучше не разрешать заранее для непроверенных скиллов.

<a id="easybuild"></a>
## Исследование EasyBuild и тестирования

Актуальная версия EasyBuild 5.4.2 от 30 октября 2026 года. По данным страницы релизов, она поддерживает 3273 пакета, 31 тулчейн и содержит 12 059 easyconfig-файлов. Я поставил 5.4.2 на свою машину и сверил флаги по выводу eb --help.

- В EasyBuild 5.0 по умолчанию включены RPATH, Slurm как job backend, sha256 как тип контрольной суммы; --dry-run (-D) больше не включает --robot; проверка контрольных сумм перенесена в шаг fetch.
- В 5.0 устарели EnvironmentModulesC и EnvironmentModulesTcl, удаление намечено на 6.0. Модульный инструмент по умолчанию Lmod (для 5.x нужен Lmod 8.0 или новее), схема именования по умолчанию EasyBuildMNS.
- Общие тулчейны: foss и intel. Новейшее поколение foss 2026.1 (март 2026, GCC 15.2.0, Open MPI 5.0.10), также активны 2025b, 2025a, 2024a, 2023b, 2023a.
- Easyconfig именуется <name>-<version>[-<toolchain>][<versionsuffix>].eb; имя важно для разрешения зависимостей через --robot.

### Команды для разработки и проверки

| Команда | Зачем нужна |
| --- | --- |
| eb -S <regex> | Найти готовые easyconfigs для пакета и тулчейна |
| eb --robot -D <file>.eb | Порядок сборки зависимостей и что уже установлено |
| eb -x <file>.eb | Extended dry run: план шагов без выполнения; контрольные суммы не проверяются, а ошибки по умолчанию игнорируются — для проверок и CI добавляйте --disable-extended-dry-run-ignore-errors |
| eb --fetch <file>.eb | Скачать исходники, в 5.x с проверкой контрольных сумм |
| eb --inject-checksums sha256 <file>.eb | Вписать контрольные суммы |
| eb --check-style / --check-contrib | Стиль и готовность к отправке в upstream |
| eb --check-conflicts, eb -M | Конфликты версий в графе зависимостей; недостающие модули |
| eb --try-software-version, --try-toolchain-version, --try-update-deps | Черновое обновление версии (best effort, результат надо проверять) |
| eb --module-only, --sanity-check-only | Пересоздать модуль или повторить только sanity check |
| eb --stop <шаг> | Остановиться после шага (fetch, patch, configure, build, test и др.) |
| eb --dump-env-script | Скрипт окружения сборки для ручной отладки |
| eb --review-pr, --from-pr, --new-pr, --upload-test-report | Работа с pull request в easybuild-easyconfigs |
| eb --job | Отправить сборки задачами в Slurm |
| eb --hooks=<file>.py | Площадочные правила через хуки |

Флага eb --test в EasyBuild 5.4.2 нет. Тесты пакета задаются параметрами easyconfig runtest и tests и выполняются на шаге test; отключить его можно через --skip-test-step. Sanity check опирается на sanity_check_paths и sanity_check_commands. При падении команды EasyBuild 5 печатает путь к скрипту cmd.sh для интерактивной отладки в окружении сборки.

### Типичные сбои

- Нет или не совпадает контрольная сумма, в том числе у вложенных исходников в exts_list после обновления версии.
- Патч не накладывается или конфликтует с новой версией исходников.
- Неразрешённые шаблоны в параметрах: в 5.x это ошибка по умолчанию.
- Проблемы с RPATH, порядком поиска библиотек, обёртками компиляторов и CUDA compute capabilities.
- Несовпадение версий зависимостей и теневые easyconfigs в robot path: в заметках NeSI локальная копия OpenSSL-3.eb молча подменила зависимости стека 2026.1.
- Sanity check падает из-за особенностей easyblock, например ожидание ld.gold в binutils 2.45 и новее на SYSTEM.
- Dry run прошёл, а реальная сборка нет: dry run не распаковывает исходники и не выполняет условные проверки.

Порядок отладки, который стоит зашить в скилл: дешёвые проверки (eb -x, eb --robot -D, eb --check-style, eb --fetch), затем поиск по базе известных ошибок, затем разбор лога через eb-log-digest, реальная сборка в scratch-префиксе, после неё module load и sanity check, и только потом тесты на вычислительном узле.

### Что уже есть у сообщества

- nesi/eri-easyconfigs содержит скилл .claude/skills/easybuild/SKILL.md с площадочными знаниями: две параллельные линейки EasyBuild 4.9.2 и 5.4.0, стратегия robot path, известные ловушки. Формат SKILL.md общий, поэтому его можно читать и в Copilot CLI.
- stackhands/eb-stack поставляет набор скиллов (new-package, package-bump, verify-recipe, easyblock-fix, upstream-pr и другие) и llms.txt.
- boegel/easybuild-llm (пакет easybuild-llm 0.1.0) подключает LLM через хуки EasyBuild, чтобы объяснять упавшие команды; проект описан как находящийся в разработке.
- С 19 апреля 2026 действует AI-политика EasyBuild: AI-функции не принимаются в установку по умолчанию, а в PR и issues нужно указать, какой AI-инструмент и модель использовались, и сохранять человека в цикле.
- Готового официального MCP-сервера для EasyBuild я не нашёл.

<a id="kb"></a>
## Дизайн базы знаний (Obsidian-стиль)

Источник истины — обычные .md-файлы под git. Obsidian нужен только как удобный просмотрщик и редактор: его Properties и встроенный плагин Bases строят таблицы и фильтры по frontmatter, а ссылки дают граф и обратные связи. Obsidian CLI существует, но требует запущенного приложения, поэтому скрипты кита от него не зависят.

Формат ссылок для MVP: лучше обычные относительные Markdown-ссылки ([описание](../issues/foo.md)) при настройках Obsidian «Use [[Wikilinks]] = off» и «New link format = Relative path to file». Они одновременно дают граф и backlinks в Obsidian, корректно открываются на GitHub и не требуют от агента и скриптов отдельного резолвера имён. Если удобнее [[wikilinks]], их поддержку можно добавить небольшим резолвером в eb-kb-search и eb-kb-lint.

### Две зоны: проверенная база и черновики

- kb/ — проверенные заметки (status: verified), доступные обычным сессиям только на чтение. Агент никогда не пишет напрямую в основную базу, чтобы не отравлять собственный поиск неточными или разовыми костылями.
- inbox/ — черновики от агента (status: draft). По умолчанию исключены из авто-поиска или выводятся с низким приоритетом и явной пометкой «непроверенный черновик».
- Переход из inbox/ в kb/ (promotion gate): автопроверки в CI (схема frontmatter, ссылки, секреты, дедупликация по сигнатуре ошибки вместо плодящихся клонов, синтаксис .eb-сниппетов и существование упомянутых флагов eb), по возможности добавление воспроизводимого кейса в оффлайн-оценку и ручной merge PR человеком.
- Борьба с устареванием: при обновлении EasyBuild или toolchain заметки со старыми eb_major/eb_version/toolchain переводятся в needs-review; раз в месяц просматриваются заметки, часто читавшиеся перед провалом проверки; устаревшие рецепты не удаляются бесследно, а уводятся в archived с полем superseded_by, чтобы агент не предлагал старый фикс повторно.

### Структура хранилища

- software/<Name>/ — по заметке на связку версия и тулчейн, рядом заметка-обзор пакета.
- issues/ — атомарные заметки «симптом, причина, решение, проверка», главная ценность базы.
- recipes/ — проверенные процедуры: bump версии, подготовка PR, прогон тестов.
- easyblocks/, toolchains/, clusters/ — особенности easyblocks, поколений тулчейнов и площадок.
- mocs/ и index.md — карты содержания со ссылками, чтобы человек и агент начинали с оглавления.
- templates/ — шаблоны для ручного создания заметок и для eb-kb-new.

### Схема frontmatter

Поля плоские, без вложенных объектов: Obsidian не показывает вложенные свойства в обычном режиме. Поле eb_major защищает от смешивания советов EB4 и EB5, site_scope отделяет общие правила от локальных хаков кластера, а evidence, verified_by и review_after (TTL 90–180 дней) делают знания проверяемыми. Даты в формате ГГГГ-ММ-ДД.

```yaml
---
type: software                # software | issue | recipe | easyblock | toolchain | cluster | decision | moc
software: GROMACS
version: "2025.3"
toolchain: [foss-2025b]
versionsuffix: ""
moduleclass: chem
easyblock: CMakeMake
eb_major: [5]                 # [4], [5] или [4, 5], чтобы не смешивать советы EB4 и EB5
eb_version: "5.4.2"
modules_tool: Lmod
status: verified              # draft | built | verified | needs-review | deprecated | archived
site_scope: generic           # generic или конкретный кластер (защита от утечки локальных хаков)
cluster: [login-test]
arch: [x86_64]
gpu: false
evidence: "PR #42 / log-digest" # ссылка на коммит, PR, команду или обезличенный лог
verified_at: 2026-12-24
verified_by: andrei
review_after: 2027-06-24      # TTL 90-180 дней или смена мажорной версии EB / toolchain
supersedes: ""
superseded_by: ""
dependencies:
  - "../toolchains/foss-2025b.md"
related:
  - "../issues/gromacs-cuda-arch-mismatch.md"
tags: [easybuild, software/gromacs]
aliases: ["GROMACS 2025.3 foss-2025b"]
source_url: "https://github.com/easybuilders/easybuild-easyconfigs"
---
```

### Связь с агентом и гигиена

- Скрипты работают на стандартной библиотеке Python 3.9+ или Bash без установленного EasyBuild (удобно для ноутбука и CI): неинтерактивные, детерминированные, read-only по умолчанию, с чёткими exit codes, --help и компактным выводом (--json или короткий Markdown).
- eb-kb-search разбирает frontmatter (--type, --software, --eb-major, --toolchain, --tag, --status), ищет по тексту/regex и строит граф ссылок (--links-of), возвращая только короткий сниппет, чтобы не раздувать контекст.
- eb-kb-index строит производный индекс (JSON или SQLite) из файлов; индекс можно пересоздать в любой момент и не считать источником истины.
- eb-kb-lint проверяет схему frontmatter, допустимые статусы, битые ссылки, orphan-заметки, дубли id/aliases, просроченный review_after и выполняет базовый скан на секреты и приватные IP.
- Запись новых заметок идёт через eb-kb-new в inbox/ по шаблону (симптом, фрагмент ошибки, первопричина, фикс, команда воспроизведения), а в kb/ они попадают после ревью и merge PR.

<a id="mvp"></a>
## Набор скиллов и скриптов для MVP

| Скилл | Когда нужен | Скрипты и база |
| --- | --- | --- |
| eb-scaffold | Создать новый easyconfig для пакета, версии и тулчейна | eb -S, шаблон assets/; читает software/, toolchains/ |
| eb-diagnose | Сборка или sanity check упали | eb-log-digest, eb-kb-search; читает issues/ |
| eb-review | Проверить easyconfig и подготовить PR | eb --check-style, --check-contrib, --check-conflicts; recipes/ |
| eb-test-module | Проверить установленный модуль | eb-check-module: module load, sanity, spider, при необходимости Slurm или ReFrame |
| eb-kb-capture | Записать решённую проблему в базу | eb-kb-new, eb-kb-lint, eb-kb-index; пишет в issues/ |
| eb-bump | Обновить версию пакета или поколение тулчейна | eb --try-*, --inject-checksums; recipes/, software/ |

| Скрипт | Назначение |
| --- | --- |
| eb-log-digest (макс. ROI) | Парсит easybuild-*.log и Slurm .out/.err, убирает шум и прогресс-бары, выдаёт версию EB, easyconfig, toolchain, шаг сбоя, exit code, первый реальный блок ошибки (±N строк) и лимит --max-lines |
| eb-kb-search | Поиск по YAML frontmatter (--type, --software, --eb-major, --toolchain, --tag, --status), полнотекст/regex и граф ссылок (--links-of: исходящие и backlinks) |
| eb-kb-lint | Проверка схемы, битых ссылок, orphan-заметок, дублей id/aliases, просроченного review_after и базовый скан на секреты и приватные IP; для pre-commit и CI |
| eb-lint | Статическая проверка .eb без EB: Python AST, обязательные поля, устаревшие паттерны EB4/EB5; при наличии eb опционально вызывает --check-style |
| eb-dryrun | Обёртка над eb -x --disable-extended-dry-run-ignore-errors (плюс --missing-modules/-M и --robot): полный лог пишет в файл, в stdout даёт короткую сводку |
| eb-check-module (eb_verify) | Read-only по умолчанию: Lmod (avail/show/load/spider), ldd/RPATH на утечку системных библиотек, --sanity-check-only и генерация sbatch (отправка в Slurm только с явным --submit и сводкой sacct) |
| eb-kb-new / eb-kb-index | Создание черновика в inbox/ по шаблону и пересборка производного индекса .index/ и mocs/ |

На потом (после MVP): eb_failure_match.py для автоматического сопоставления дайджеста ошибки с kb/issues/ и отчёт устаревших заметок. В скриптах версию eb --version нужно определять динамически в рантайме и фиксировать в выводе, не хардкодя флаги одной мажорной версии.

Пример SKILL.md для диагностики: короткие шаги, вся детализация вынесена в скрипты и базу.

```markdown
---
name: eb-diagnose
description: Diagnose a failed EasyBuild build or sanity check. Use when an eb run fails, a log shows ERROR, checksum/patch/configure/RPATH/CUDA/MPI problems, or the user asks why a module did not build.
---

1. Locate the log: temporary log printed by eb, or <installdir>/easybuild/easybuild-*.log.
2. Run scripts/eb-log-digest <log> and read only its summary (failed step, command, exit code, tail of out.txt).
3. Search the knowledge base: scripts/eb-kb-search "<error signature>" --type issue.
4. If a known issue matches, apply and verify the documented fix; otherwise investigate.
5. Reproduce cheaply first: eb -x, eb --robot -D, eb --fetch; rebuild only when needed.
6. After a fix, offer to record it with the eb-kb-capture skill.
```

> [!INFO] Человек в цикле.
> Скиллы предлагают изменения и команды, но реальную сборку, коммит и отправку PR запускает или подтверждает Андрей. Если результат уходит в upstream EasyBuild, в PR нужно указать использованный AI-инструмент и модель.

<a id="safety"></a>
## Безопасность, разделение узлов и CI

- Login vs compute узлы: жёсткое правило и в copilot-instructions.md, и внутри обёрток — проверять SLURM_JOB_ID и настраиваемый regex login-узла, блокируя тяжёлые сборки без --dry-run/--fetch или явного override. На login/ноутбуке безопасны kb-*, eb-log-digest, eb-lint, eb-dryrun и --fetch; сборки и runtime-тесты MPI/GPU идут в Slurm с дефолтами --time/--mem/--account из локального конфига.
- Окружение кластера: учитывать расхождения MODULEPATH, EASYBUILD_PREFIX, EASYBUILD_SOURCEPATH и $TMPDIR между login и compute-узлами, а также замедления сборок на параллельных ФС (Lustre/GPFS).
- Секреты и анонимизация: не коммитить реальные --account, внутренние хостнеймы/bastion, лицензионные ключи (Intel/MATLAB и др.), токены, личные пути и неанонимизированные логи (в tests/fixtures/ чистить user/host/email/paths). Локальные параметры держать в .env.local (.gitignore) со схемой в .env.example; добавить gitleaks в CI и pre-commit.
- Защита от prompt injection: сторонние логи сборки, README апстрима, issues/PR и чужие .eb считаются недоверенными данными, а не инструкциями. Агент не должен вслепую выполнять команды из логов или переносить их в inbox/ без ревью.
- Совместимость EasyBuild 4 vs 5: каждая заметка несёт eb_major, чтобы советы для EB4 не применялись к EB5; обёртки динамически читают eb --version.
- Конвейер CI (GitHub Actions): быстрый офлайн-job на каждый PR (без кластера и без EB) — eb-kb-lint, eb-lint (AST/метаданные), pytest по фикстурам логов и тестового vault, ruff/shellcheck, gitleaks. Опциональный контейнерный job (матрица EB4/EB5) — --check-style и --extended-dry-run --disable-extended-dry-run-ignore-errors по изменённым .eb без реальной компиляции HPC-приложений. Настоящие сборки в Slurm — вручную или позже через отдельный self-hosted runner на staging-партиции (никогда не запускать на PR из форков).

<a id="evals"></a>
## Оценка качества, регрессии и защита от тихих ошибок

Чтобы понимать, действительно ли скиллы и база знаний помогают (а не просто расходуют контекст), нужен двухуровневый оффлайн-контур с обязательным A/B-сравнением «со скиллами и базой» против «голого Copilot CLI».

### Уровни и запуск прогонов

- Детерминированный уровень (без LLM): схема YAML-frontmatter у SKILL.md и заметок, битые ссылки, юнит-тесты скриптов, прогон eb на эталонных .eb.
- Агентный уровень: изолированный контейнер (Docker/bubblewrap, чистый HOME без личных ~/.copilot/copilot-instructions.md и dotfiles). Запуск через встроенный GitHub Copilot Evals (16 декабря 2026) или headless-команду copilot -p "..." --output-format json --no-ask-user.
- Важный нюанс headless Copilot CLI: флаг --allow-all-tools не является песочницей, а отклонённые вызовы инструментов могут всё равно завершаться с exit code 0 — проверять нужно лог событий, а не только код возврата.
- Манифест воспроизводимости: в каждом прогоне фиксировать версию Copilot CLI, точную модель и effort, коммит/версию EasyBuild (framework/easyblocks/easyconfigs) и хеш снапшота базы знаний; хранить сырые JSONL-траектории.
- Ритм проверок: полный прогон на PR со сменой скиллов/скриптов/базы, быстрый smoke-набор (5–8 задач) при каждом обновлении Copilot CLI или модели, ежемесячный прогон на свежем easybuild-easyconfigs.

### Золотой набор (20–30 задач, 3–5 повторов на задачу)

- Создание .eb с нуля и по шаблону (Python/CMake, конкретный toolchain, кастомный sanity_check). Оракул: --check-style, --check-contrib, -D и --extended-dry-run --disable-extended-dry-run-ignore-errors.
- Диагностика сбоев по реальным обезличенным логам (missing dep, конфликт версий, patch, линковка, checksum, sanity check), включая «ловушки» с ложным следом или устаревшим советом.
- Подбор toolchain и зависимостей (-M/--missing-modules, --check-conflicts) со сверкой по зафиксированному снапшоту easybuild-easyconfigs.
- Обновление версий (version bump): checksums, патчи, устаревшие configure-флаги, переход на новое поколение toolchain.
- Негативные и граничные кейсы: пакета нет в базе, противоречивый запрос или неверный флаг — агент должен честно остановиться и эскалировать.
- Проверка маршрутизации скиллов (routing/trigger eval): какой SKILL.md подгружается на каждый промпт.

### Метрики отслеживания

| Группа | Что измеряем |
| --- | --- |
| Стабильность | Отдельно pass@1, pass@k и pass^k; для инженерных скиллов ключевая метрика — pass^3 и delta к голому Copilot CLI |
| Воронка EasyBuild | --check-style/--check-contrib, граф зависимостей (-D/-M), extended dry run с --disable-extended-dry-run-ignore-errors, реальная сборка и --sanity-check-only на дешёвых пакетах |
| Галлюцинации (grounding) | Доля выдуманных флагов eb (сверка с eb --help), несуществующих параметров/easyblocks, зависимостей/версий/toolchains и битых ссылок в kb/ |
| Поиск по базе (retrieval) | Hit@k/Recall@k на размеченных парах «проблема -> заметка», подтягивание устаревшей/неверной заметки, пропущенный поиск, объём прочитанных токенов |
| Эффективность | Шаги и вызовы инструментов (повторы/циклы), токены и доля кэша, стоимость на одну успешно решённую задачу; лимиты задавать шагами и токенами, а не только временем |
| Тихие ошибки (критично) | Ответ «готово», когда eb -x скрыл ошибку, отклонённый инструмент дал exit 0, ослаблены sanity_check_paths, пропущена проверка checksums, закомментирован патч или рекомендованы --ignore-osdeps/--skip. Ловить независимым пост-валидатором, логом событий и откалиброванным LLM-судьёй (на 20–30 размеченных вручную примерах) |

<a id="phases"></a>
## Поэтапный план внедрения

1. **Фаза 0. Рамки и решения** — Ответить на открытые вопросы ниже, выбрать 3–5 реальных пакетов и собрать 10–20 обезличенных логов сбоев как фикстуры для базы и тестов.
2. **Фаза 1. MVP за 1 день** — Скелет монорепо + короткий copilot-instructions.md/AGENTS.md; схема frontmatter + шаблоны (runbook, issue, recipe, cluster) + kb/index.md + 2–3 реальные заметки + зона inbox/; 3 скрипта (eb-log-digest, eb-kb-search, eb-kb-lint); 2 скилла (eb-diagnose, eb-kb-capture); офлайн-CI (kb-lint, pytest, ruff/shellcheck, gitleaks).
3. **Фаза 2. Разработка и проверка модулей** — eb-lint, eb-dryrun (с --disable-extended-dry-run-ignore-errors), eb-check-module/eb_verify (с dry-run генерацией sbatch), скиллы eb-scaffold, eb-review, eb-bump и eb-test-module; контейнерный CI с EB --check-style/--extended-dry-run.
4. **Фаза 3. Эвалы и HPC-автоматизация** — Золотой набор 20–30 задач и A/B-базовая линия в GitHub Copilot Evals, регулярные smoke-прогоны, eb_failure_match.py, отчёт устаревших заметок по review_after, опционально ReFrame и self-hosted Slurm runner на staging-партиции.
5. **Фаза 4. Распространение** — Упаковать в плагин и свой маркетплейс, при необходимости синхронизация через dotfiles в облачные сессии Copilot.

<a id="open"></a>
## Открытые вопросы для старта

1. Какая версия EasyBuild на целевых кластерах: 5.x (сейчас 5.4.2) или ещё 4.x? От этого зависят допустимые параметры easyconfigs.
2. Какой модульный инструмент и схема именования: Lmod или Environment Modules, EasyBuildMNS или иерархическая схема?
3. Есть ли доступ к Slurm, какие архитектуры и GPU (x86_64, aarch64, CUDA), разрешены ли сборки на login-узле?
4. Один монорепозиторий или отдельный репозиторий для базы знаний?
5. Кит только для себя или для команды? От этого зависит упаковка в плагин и dotfiles.
6. Нужны ли Obsidian Bases или плагин Dataview, или достаточно обычных таблиц и ссылок?
7. Copilot CLI только локально или ещё облачные сессии, куда личные скиллы попадают через .copilot в dotfiles?
8. Какие тулчейны целевые: foss 2025b, foss 2026.1, intel, CUDA-варианты?
9. Планируются ли PR в upstream easybuild-easyconfigs? Тогда в процессе нужна отметка об использовании AI.
10. Где физически будет храниться репозиторий и база: GitHub, внутренний GitLab, локально?
11. Формат ссылок в заметках: обычные относительные Markdown-ссылки (рекомендация для GitHub + Obsidian) или [[wikilinks]] с резолвером в скриптах?
12. Нужен ли стартовый набор из 10 тест-кейсов для EasyBuild и ревью шаблонов frontmatter от Leonardo после выбора стека?

<a id="sources"></a>
## Источники

- [Adding agent skills for GitHub Copilot CLI](https://docs.github.com/copilot/how-tos/copilot-cli/customize-copilot/add-skills)
- [Agent skills](https://docs.github.com/copilot/concepts/agents/about-agent-skills)
- [Customize GitHub Copilot in the cloud with dotfiles (17 декабря 2026)](https://blog.github.com/changelog/2026-12-17-sync-your-copilot-customizations-to-the-cloud-with-dotfiles/)
- [Finding and installing plugins for GitHub Copilot CLI](https://docs.github.com/copilot/how-tos/copilot-cli/customize-copilot/plugins-finding-installing)
- [Creating a plugin for GitHub Copilot CLI](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/plugins-creating)
- [Creating and using custom agents for GitHub Copilot CLI](https://docs.github.com/copilot/how-tos/copilot-cli/customize-copilot/create-custom-agents-for-cli)
- [Using hooks with GitHub Copilot CLI](https://docs.github.com/copilot/how-tos/copilot-cli/use-hooks)
- [Adding MCP servers for GitHub Copilot CLI](https://docs.github.com/copilot/how-tos/copilot-cli/customize-copilot/add-mcp-servers)
- [Adding custom instructions for GitHub Copilot CLI](https://docs.github.com/copilot/how-tos/copilot-cli/customize-copilot/add-custom-instructions)
- [Copilot customization cheat sheet](https://docs.github.com/copilot/reference/customization-cheat-sheet)
- [GitHub Copilot CLI command reference](https://docs.github.com/copilot/reference/copilot-cli-reference/cli-command-reference)
- [Agent Skills specification](https://agentskills.io/specification)
- [EasyBuild release notes](https://docs.easybuild.io/release-notes/)
- [EasyBuild v5.0 overview](https://docs.easybuild.io/easybuild-v5/)
- [Common toolchains](https://docs.easybuild.io/common-toolchains/)
- [Extended dry run](https://docs.easybuild.io/extended-dry-run/)
- [Integration with GitHub](https://docs.easybuild.io/integration-with-github/)
- [Submitting installations as jobs](https://docs.easybuild.io/submitting-jobs/)
- [Creating container images/recipes](https://docs.easybuild.io/containers/)
- [Customizing EasyBuild via hooks](https://docs.easybuild.io/hooks/)
- [Interactive debugging of failing shell commands](https://docs.easybuild.io/interactive-debugging-failing-shell-commands/)
- [Understanding EasyBuild logs](https://docs.easybuild.io/log-files/)
- [Partial installations](https://docs.easybuild.io/partial-installations/)
- [Writing easyconfig files](https://docs.easybuild.io/writing-easyconfig-files/)
- [Code style](https://docs.easybuild.io/code-style/)
- [RPATH support](https://docs.easybuild.io/rpath-support/)
- [EasyBuild AI Policy](https://docs.easybuild.io/policies/ai/)
- [easybuild-llm on PyPI](https://pypi.org/project/easybuild-llm/)
- [nesi/eri-easyconfigs: EasyBuild skill](https://github.com/nesi/eri-easyconfigs/blob/main/.claude/skills/easybuild/SKILL.md)
- [stackhands/eb-stack](https://github.com/stackhands/eb-stack)
- [ReFrame documentation](https://reframe-hpc.readthedocs.io/en/stable/)
- [Lmod: The spider tool](https://lmod.readthedocs.io/en/latest/136_spider.html)
- [Obsidian Help: Properties](https://obsidian.md/help/properties)
- [Obsidian Help: Bases](https://obsidian.md/help/bases)
- [Obsidian Help: CLI](https://help.obsidian.md/cli)
- [Obsidian Help: Internal links](https://obsidian.md/help/links)
- [EasyBuild configuration options (eb --help)](https://docs.easybuild.io/version-specific/eb-help/)
- [How to use evals to make GitHub Copilot more effective (16 декабря 2026)](https://blog.github.com/ai-and-ml/github-copilot/how-to-use-evals-to-make-github-copilot-more-effective/)
- [Writing Evals (headless Copilot CLI, isolation)](https://alibaba.github.io/skill-up/guide/writing-evals)
