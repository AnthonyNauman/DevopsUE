# DevopsUE

DevopsUE содержит вспомогательные Python-скрипты для проектов Unreal Engine на Windows. Подключайте репозиторий как Git-подмодуль рядом с файлом `.uproject`.

## Первый запуск

Первым шагом после подключения подмодуля запустите `setup.py` из корня UE-проекта. Для запуска нужен Python 3.11.

```powershell
python .\DevopsUE\setup.py
```

Скрипт находит `.uproject`, проверяет установку движка по `EngineAssociation` и создаёт в корне проекта недостающие файлы `devopsue.json`, `.gitignore` и `.clang-format`. Скрипты для генерации проектных файлов и очистки появляются в `Scripts/Misc`. При повторном запуске setup сохраняет существующие настройки и добавляет недостающие правила в `.gitignore`.

Git игнорирует сгенерированную папку `Scripts/`, Python-кэш, локальные виртуальные окружения и артефакты Python. Правила применяются к файлам, которые Git ещё не отслеживает.

## Ручная настройка

Если рядом с подмодулем несколько файлов `.uproject`, укажите нужный явно.

```powershell
python .\DevopsUE\setup.py --project .\MyGame.uproject
```

Через `--ue_path` можно сразу указать абсолютный путь к установке Unreal Engine. Внутри этого каталога должна находиться папка `Engine`. Через `--test_prefix` можно задать префикс при создании `devopsue.json`.

```powershell
python .\DevopsUE\setup.py --ue_path 'C:\Program Files\Epic Games\UE_5.6' --test_prefix MG
```

Без `--ue_path` скрипт сначала ищет движок по `EngineAssociation`, а затем пробует переменную окружения `UE_PATH`. Без `--test_prefix` скрипт берёт префикс из `TEST_NAMES` или составляет его из заглавных букв имени проекта. Например, для `CardGameSystem` это `CGS`. Для уже созданного конфига измените поле `test_names`.

Если удобнее использовать переменные окружения, их можно задать для текущего сеанса PowerShell.

```powershell
$env:UE_PATH = 'C:\Program Files\Epic Games\UE_5.6'
$env:TEST_NAMES = 'MG'
python .\DevopsUE\setup.py
```

Справка по параметрам доступна через `--help` или `-h`.

```powershell
python .\DevopsUE\setup.py --help
```

### Copyright для исходников

```powershell
python .\DevopsUE\setup.py --copyright 'Copyright 2026 Studio Name. All rights reserved.'
```

Укажите текст одной строкой. Setup записывает его в `Config/DefaultGame.ini` в параметр `CopyrightNotice`, который Unreal использует при создании C++-классов. DevopsUE берёт тот же текст для новых Python-скриптов, C++-тестов, Automation Spec и C#-таргетов.

## UE Automation Tests

После запуска `setup.py` из корня проекта доступны команды в `Scripts/Tests`.

```powershell
python .\Scripts\Tests\create_test_file.py InventorySmoke
python .\Scripts\Tests\create_spec_file.py InventoryBehavior --category MG.Inventory
python .\Scripts\Tests\run_tests.py --filter MG --null-rhi
```

Файлы создаются в `Source/<Module>/Private/Tests/`. Модуль и относительную папку можно указать через `--module` и `--path`. По умолчанию категория и фильтр берутся из `test_names` в `devopsue.json`.

Скомпилируйте Editor-цель после добавления или изменения C++-тестов. `run_tests.py` использует готовую сборку и сохраняет `Tests.log` и встроенный `index.json` в отдельной папке внутри `Saved/Automation/`. Используйте `--null-rhi` для тестов без рендеринга. Лимит запуска можно задать через `--timeout` в секундах.

## Команды в `Scripts/Misc`

Для скриптов, созданных ранней версией DevopsUE, повторно запустите `setup.py`, чтобы обновить старые импорты в этих двух командах.

### Форматирование и субмодули

```powershell
python .\Scripts\Misc\format_all_files.py
python .\Scripts\Misc\update_submodules.py
```

Форматирование применяет правила `.clang-format` к файлам `.cpp`, `.h`, `.hpp` и `.cs` в `Source/`. Для запуска нужен `clang-format` в `PATH`. Команда обновления рекурсивно инициализирует субмодули на коммитах, закреплённых в Git.

### Генерация проектных файлов

Запустите команду из корня UE-проекта. Файлы для IDE создаёт UnrealBuildTool.

```powershell
python .\Scripts\Misc\generate_project_files.py
```

Команда выбирает движок по `--ue_path`, затем по `EngineAssociation` и, наконец, по переменной окружения `UE_PATH`. Проект берётся из поля `project_file` в `devopsue.json`.

### Очистка проекта

```powershell
python .\Scripts\Misc\clean_intermediate_files.py
```

Очистка удаляет `Intermediate`, `DerivedDataCache`, `Saved`, `Binaries`, `.vs`, `Build`, `Documentation` и все файлы `*.sln` в корне UE-проекта. Справку по каждой команде можно открыть через `--help`.

## Сборка и запуск

После запуска `setup.py` из корня проекта доступны команды:

```powershell
python .\Scripts\Targets\create_server_target.py
python .\Scripts\Cook\cook.py --type server --platform Linux
python .\Scripts\Package\package.py --type server --platform Win64 --configuration Shipping
python .\Scripts\Run\run_server.py --configuration Shipping
```

Для клиентской цели используйте `create_client_target.py`. При нескольких модулях команду можно уточнить через `--module`. `package.py` также поддерживает `game`, `client` и `client-with-server`. `repackage.py` запускает Unreal ResavePackages для ассетов проекта.

Меняйте версию игры в `Version.txt`. Начальная версия — `0.1.0.0`. Например, сервер Win64 Shipping архивируется в `Artifacts/0.1.0.0/Server-Win64-Shipping`. Чтобы запустить сборку из другого каталога, передайте `--exe` нужной команде Run. `run_client.py` и `run_2_clients.py` принимают `--host` и `--port`, а `run_listen_server.py` запускает игру в режиме listen server.

Для локальной сессии из редактора используйте:

```powershell
python .\Scripts\Run\run_server_2_clients.py --port 7777
python .\Scripts\Run\stop_multiplayer.py
```

Команда остановки завершает процессы этой Editor-сессии. Параметры каждой команды доступны через `--help`.
