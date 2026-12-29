# Tasks

## 1. Имена результатов и поиск во входящих

- [x] 1.1 В `tools/tasks.py` добавить `source_stem(path)` и `result_name(source_path, suffix)` и перевести на них `georef_task` (`.points`, `.tif`), `places_task` (`.places.geojson`), `trace_task` (`.positions.json`), `front_line_task` (`.pixels.json`); путь в `expects` — `INBOX/<имя>`; для Lage Ost взять `vault_dir` из манифеста и положить полный путь листа в `about.file`; проверить `python3 tools/tasks.py check` и что id/`sheet_key` не изменились.
- [x] 1.2 Реализовать разрешение ожидаемого файла во входящих: корень по каноническому пути → рекурсивный поиск по basename → при нескольких кандидатах сопоставление по подпапке (имя папки исходника) → иначе отказ «неоднозначное совпадение» со списком путей; сохранить приём файла, уже лежащего рядом с исходником.
- [x] 1.3 В `close` после успешной проверки датасета переносить найденные файлы из входящих в папку исходного файла под тем же именем, удалять опустевшие подпапки входящих; при существующем целевом файле — отказ, не перетирать.
- [x] 1.4 В `tests/test_dataset.py` добавить тесты: (а) georef-задача ждёт `.points`/`.tif` с именем исходника в корне входящих; (б) результаты с уникальными именами принимаются из корня; (в) одинаковые имена из разных папок принимаются из разных подпапок; (г) неоднозначные одноимённые файлы — отказ; (д) файл с другим именем не закрывает задачу; (е) успешный `close` переносит файлы к исходнику — `python3 -m unittest discover -s tests`.

## 2. Миграция существующих задач и документация

- [x] 2.1 Обновить `expects` и разделы «Что ждём / Куда положить» у существующих открытых задач в `tasks/*.md` (id, `status`, `created` сохранить; `in-work` не трогать): заменить `1939-greif.*` на имена исходников, положить канонические пути в `INBOX`; проверить `grep -R "1939-greif" tasks/` — пусто, `python3 tools/tasks.py check` зелёный.
- [x] 2.2 Выполнить `python3 tools/tasks.py sync`, убедиться, что зеркало `~/Documents/Obsidian Vault/Хобби/365сд/Задачи для исследователя/` обновилось и в нём новые имена путей (проверить задачу привязки РККА и задачу Lage Ost).
- [x] 2.3 Обновить `docs/developers/Задачи для исследователя.md`: правило имён (stem + суффикс), входящие как единая точка входа (корень при уникальных именах, подпапки при совпадении), рекурсивный поиск и перенос результата движком; при необходимости поправить `README.md` и `docs/developers/obsidian-flow.md`; проверить соответствие текста коду.

## 3. Релиз ядра и итоговая проверка

- [x] 3.1 Работа в ветке `feature/align-task-output-names`: `python3 tools/release_core.py --bump minor`, заполнить `tools/CHANGELOG.md`, закоммитить.
- [ ] 3.2 Итоговая проверка: `python3 tools/validate.py`, `python3 tools/build.py --check`, `python3 -m unittest discover -s tests -v`, `openspec validate align-task-output-names --strict` — всё зелёное; слить в master, выполнить `python3 tools/build.py && python3 tools/build.py --check`, запушить в оба remote.

## Workflow follow-up

- После слияния и проверки заархивировать change (`openspec archive align-task-output-names`), проверить обновлённую `openspec/specs/researcher-tasks/spec.md`.
