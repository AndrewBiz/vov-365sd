#!/usr/bin/env python3
"""Задачи движка для исследователя — обратный канал к инбоксу.

Движок сам говорит, что нужно добыть: привязать лист, снять координаты пунктов,
обвести полосы. Задача — не пожелание, а контракт: зачем, что именно, чем,
что ждём во входящих и по чему она закроется.

    python3 tools/tasks.py sync            # породить задачи из состояния данных
    python3 tools/tasks.py sync --dry-run  # показать, что появится
    python3 tools/tasks.py list            # сводка
    python3 tools/tasks.py close <id>      # закрыть (только при наличии файлов)
    python3 tools/tasks.py check           # контракт задач: обязательные поля

Задачи лежат только в `tasks/`: открытые и в работе — в корне, закрытые и
отклонённые — в `tasks/done/`. Статусы вне `data/`: это состояние работы,
а не свидетельство истории. В Obsidian остаются только `Входящие для разбора`.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import shutil
import sys

import yaml

ROOT_DEFAULT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INBOX = "Хобби/365сд/Входящие для разбора"

REQUIRED_FIELDS = ("id", "kind", "status", "priority", "created", "about",
                   "tool", "estimate_min", "expects", "done_when")


def load(path: pathlib.Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def slug(text: str, limit: int = 44) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return base[:limit].strip("-") or "sheet"


def sheet_key(path: str) -> str:
    """Короткий ключ листа: из имени файла, без серии и расширения."""
    name = os.path.splitext(os.path.basename(path))[0]
    if "100K_" in name:
        name = name.split("100K_", 1)[1]
    name = name.replace("_Ost", "").replace("_", "-")
    return slug(name, 40)


def short_key(path: str) -> str:
    """Человеческий ключ листа для служебных ключей: «klin-vi-1942», «rshew-ix-1942»."""
    name = os.path.splitext(os.path.basename(path))[0]
    if "100K_" in name:
        name = name.split("100K_", 1)[1]
    parts = [part for part in name.replace("_Ost", "").split("_") if part]
    return slug("-".join(parts[-2:]), 28)


def source_stem(path: str) -> str:
    """Имя исходного файла без последнего расширения: основа имени результата."""
    return os.path.splitext(os.path.basename(path))[0]


def result_name(source_path: str, suffix: str) -> str:
    """Имя результата: stem исходника + суффикс (например, .points, .tif)."""
    return source_stem(source_path) + suffix


INBOX_NOTE = (
    "Если у файлов из разных задач совпадают имена — разложить их по разным подпапкам "
    "внутри входящих (например, повторив имя исходной папки); если имена уникальны — "
    "можно положить прямо в корень."
)


def expect_inbox(source_path: str, suffix: str) -> str:
    """Каноническое ожидаемое место во входящих: INBOX/<stem исходника><суффикс>."""
    return f"{INBOX}/{result_name(source_path, suffix)}"


def read_task(path: pathlib.Path) -> dict:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        raise ValueError(f"{path.name}: нет YAML-шапки")
    _, head, body = text.split("---\n", 2)
    data = yaml.safe_load(head) or {}
    data["_body"] = body.lstrip("\n")
    data["_path"] = str(path)
    return data


def render_task(task: dict) -> str:
    head = {key: value for key, value in task.items()
            if not key.startswith("_") and key != "body"}
    text = yaml.safe_dump(head, allow_unicode=True, sort_keys=False, width=100)
    body = task.get("body") or task.get("_body") or ""
    return f"---\n{text}---\n\n{body.strip()}\n"


def all_tasks(root: pathlib.Path) -> dict[str, dict]:
    tasks: dict[str, dict] = {}
    paths = sorted((root / "tasks").glob("task-*.md"))
    paths += sorted((root / "tasks" / "done").glob("task-*.md"))
    for path in paths:
        try:
            task = read_task(path)
        except Exception as exc:  # noqa: BLE001 — битый файл не должен ронять остальные
            print(f"  ПРЕДУПРЕЖДЕНИЕ  {exc}")
            continue
        tasks[task["id"]] = task
    return tasks


# ---------------------------------------------------------------- состояние

def calibration_state(root: pathlib.Path) -> dict[tuple[str, str], dict]:
    path = root / "data/calibration/index.json"
    if not path.exists():
        return {}
    data = load(path)
    return {(sheet["source_id"], sheet["file"]): sheet for sheet in data.get("sheets", [])}


def positions_and_events(root: pathlib.Path) -> tuple[list[dict], list[dict]]:
    positions: list[dict] = []
    for path in sorted((root / "data/positions").glob("*.json")):
        positions.extend(load(path).get("positions") or [])
    events: list[dict] = []
    for path in sorted((root / "data/events").glob("*.json")):
        events.extend(load(path).get("events") or [])
    return positions, events


# ---------------------------------------------------------------- генераторы

def georef_task(source: dict, file_entry: dict, priority: str, today: str) -> dict:
    fname = os.path.basename(file_entry["path"])
    key = sheet_key(file_entry["path"])
    tid = f"task-georef-{source['id'][4:]}-{key}"
    points = expect_inbox(file_entry["path"], ".points")
    tif = expect_inbox(file_entry["path"], ".tif")
    body = f"""# Привязать лист к координатам

## Зачем

Пока лист не привязан, с него нельзя снять ни одной координаты: ни деревни, ни полосы
частей. Все положения дивизии за этот период остаются текстом без геометрии, а значит
не попадают ни на карту, ни в анимацию. Это первая задача цепочки — остальные ждут её.

## Что именно

- Лист: `{fname}`
- Источник: `{source['id']}` — {source.get('title', '')}
- Требуемая точность привязки: **среднеквадратичная ошибка ≤ 250 м** (масштаб 1:100 000;
  лучше 100–150 м). Больше 250 м — привязку принимать нельзя: на карте это уже полкилометра,
  то есть соседняя деревня.

## Чем и как

QGIS (уже установлен), модуль **Растр → Georeferencer**.

1. Открыть растр: `{fname}` из хранилища.
2. Опорные точки — **только координатная сетка** (на листе есть градусная рамка с
   подписями широты и долготы). Внутренние ориентиры — перекрёстки, церкви — не годятся:
   их координат у нас нет, и тогда точка опоры превращается в догадку.
3. Взять **6–8 точек**. Если градусная сетка прочерчена по полю — брать её пересечения
   (четыре ближних к углам и две-три в середине листа). Если прочерчена только рамка —
   брать выходы меридианов и параллелей на рамку: четыре угла рамки плюс по одной-две
   точки на каждую сторону, чтобы преобразование держалось не только на краях.
   Подписи на рамке читаются: на угле листа видно `37° 00′ ostw. Greenw.`
4. Преобразование — **аффинное (первого порядка)**. Полином второго порядка на один
   ровный скан не брать: степеней свободы больше, чем смысла, остатки «улучшаются» обманом.
5. Выход: GeoTIFF, сжатие LZW, EPSG:3857 (Web Mercator — как у подложки).
6. Сохранить файл точек (`.points`) отдельно: по нему видно, какими ориентирами привязан лист.
7. Проверка: открыть привязанный лист поверх подложки OSM и убедиться, что сетка и
   характерные дороги совпадают; расхождение по краям тоже посмотреть — аффинное
   преобразование не исправляет перспективу, и это нормально, если оно меньше 250 м.

## Что ждём во входящих

`{points}` — файл точек Georeferencer
`{tif}` — привязанный GeoTIFF (LZW, EPSG:3857)

Положить в `{INBOX}`. Имя — как указано: по нему задача и закрывается. {INBOX_NOTE}

## Когда закрыто

- в `data/calibration/index.json` у листа стоит `status: georef`, `gcp` и `rms_m`;
- `python3 tools/validate.py` и `python3 tools/build.py --check` зелёные.

Если лист не привязывается по градусной рамке (подписи не читаются, рамка обрезана) —
написать об этом в задаче и не подставлять координаты по памяти: тогда нужен другой
экземпляр листа, и это отдельная задача.
"""
    return {
        "id": tid, "kind": "georeference-sheet", "status": "open", "priority": priority,
        "created": today,
        "about": {"source_id": source["id"], "file": file_entry["path"]},
        "tool": "qgis-georeferencer", "estimate_min": 60, "depends_on": [],
        "expects": [{"path": points, "why": "GCP: чем привязан лист", "required": True},
                    {"path": tif, "why": "привязанный GeoTIFF — основа для съёмки координат", "required": True}],
        "done_when": ["в data/calibration/index.json status=georef с rms_m",
                      "validate и build --check зелёные"],
        "body": body,
    }


def places_task(source: dict, sheet: dict, places: list[dict], georef_id: str, today: str) -> dict:
    key = sheet_key(sheet["file"])
    tid = f"task-places-{source['id'][4:]}-{key}"
    rows = "\n".join(f"| `{p['id']}` | {p['names']['modern']} | `{p.get('region', '—')}` | | |"
                     for p in places)
    geo = expect_inbox(sheet["file"], ".places.geojson")
    body = f"""# Снять координаты населённых пунктов с привязанного листа

## Зачем

Эти пункты названы в оперсводках как места частей, но у них нет координат: строгий
геокодер их не нашёл (деревни переименованы или исчезли). Пока координат нет, положения
частей остаются строкой без геометрии — на карту не ложатся, анимация не строится.
Геокодер ослаблять нельзя: «похожее» село в другом районе — это ложный факт.

## Что именно

Координаты **центра населённого пункта**, допуск **≤ 250 м**. Если пункт на листе
подписан, но название читается иначе (старая орфография, немецкая транслитерация) —
ставить точку и писать в графе «что видно на листе» написание с листа.

| Пункт | Название | Район (по документу) | Широта | Долгота |
|---|---|---|---|---|
{rows}

## Чем и как

QGIS, привязанный лист из предыдущей задачи (`{georef_id}`).

1. Открыть GeoTIFF листа, включить подложку OSM для контроля.
2. Создать слой `Точки` (GeoJSON, EPSG:3857) с полями `place_id`, `name`, `note`.
3. Поставить точку в центр деревни; `place_id` — строго из таблицы выше.
4. Если пункт на листе **не подписан** — не ставить точку «примерно там»: написать в
   `note` «нет на листе» и оставить пункт незакрытым. Это нормальный результат, а не провал.
5. Экспорт слоя.

## Что ждём во входящих

`{geo}` — слой точек в EPSG:3857 (QGIS перепроецирует при экспорте, если попросить WGS84 —
тоже годится, поле `place_id` обязательно).

Положить в `{INBOX}`. {INBOX_NOTE}

## Когда закрыто

- в `data/places.json` у этих пунктов `state: found`, координаты с провенансом «снято с листа»;
- `python3 tools/validate.py` зелёный;
- `python3 tools/trajectories.py` больше не пишет «нет координат» по этим положениям.
"""
    return {
        "id": tid, "kind": "digitize-places", "status": "open", "priority": "high",
        "created": today,
        "about": {"source_id": source["id"], "file": sheet["file"],
                  "place_ids": [p["id"] for p in places]},
        "tool": "qgis", "estimate_min": 45, "depends_on": [georef_id],
        "expects": [{"path": geo, "why": "координаты шести пунктов", "required": True}],
        "done_when": ["data/places.json: state=found с провенансом «снято с листа»",
                      "validate зелёный",
                      "trajectories не сообщает «нет координат» по этим положениям"],
        "body": body,
    }


def trace_task(source: dict, file_entry: dict, today: str) -> dict:
    key = sheet_key(file_entry["path"])
    tid = f"task-trace-{source['id'][4:]}-{key}"
    fname = os.path.basename(file_entry["path"])
    out = expect_inbox(file_entry["path"], ".positions.json")
    priority = "high" if source["id"] == "src-mapywig-100k" and "Klin" in file_entry["path"] else "normal"
    body = f"""# Обвести положения частей по привязанному листу

## Зачем

Лист привязан, но положений частей с него ещё нет: на карте видны полосы и подписи,
а в датасете это по-прежнему пустота. Пока полосы не обведены, у частей нет геометрии
на этот период — они не ложатся на карту и не строятся в анимацию.

## Что именно

- Лист: `{fname}`
- Источник: `{source['id']}` — {source.get('title', '')}
- Обводить **только то, что нанесено на лист**: полосы и рубежи — `sector`/`line`,
  районы — `area`, КП — `cp`, стрелки и маршруты — `route`. Подпись с листа — дословно,
  дату и время брать из подписи, без догадок.
- Базис — `map`, точность — **250 м**, статус — `черновик`.
- Для каждого положения нужны: `id`, `unit`, `as_of`, `kind`, `geometry`, `label`,
  `sheet` (`source_id`, локатор, цвет и легенда листа), `basis`, `accuracy_m`, `status`.

## Чем и как

`tools/trace_front_line.html` (обводка по скану), затем экспорт в формат положений.

1. Открыть привязанный лист.
2. Обвести каждую полосу/рубеж отдельно; не сшивать полосы разных частей в одну линию.
3. Для каждой полосы указать часть, время из подписи, цвет и легенду листа.
4. Экспортировать положения в JSON в формате `data/positions/<год>.json`.

## Что ждём во входящих

`{out}` — положения частей, снятые с листа (формат `data/positions`).

Положить в `{INBOX}`. {INBOX_NOTE}

## Когда закрыто

- в `data/positions/<год>.json` есть положения с `basis: map` и провенансом на этот лист;
- `python3 tools/validate.py` и `python3 tools/build.py --check` зелёные.
"""
    return {
        "id": tid, "kind": "trace-positions", "status": "open", "priority": priority,
        "created": today,
        "about": {"source_id": source["id"], "file": file_entry["path"]},
        "tool": "trace_front_line.html", "estimate_min": 60, "depends_on": [],
        "expects": [{"path": out, "why": "положения частей, обведённые по листу", "required": True}],
        "done_when": ["в data/positions/<год>.json есть положения basis: map с провенансом на лист",
                      "validate и build --check зелёные"],
        "body": body,
    }


def _locator_text(value) -> str:
    if isinstance(value, dict):
        return " ".join(_locator_text(v) for v in value.values())
    if isinstance(value, list):
        return " ".join(_locator_text(v) for v in value)
    return str(value)


def position_from_sheet(pos: dict, source_id: str, file_path: str, files_in_source: int) -> bool:
    """Положение снято с этого листа? Для одного листа в источнике достаточно source_id."""
    sheet = pos.get("sheet") or {}
    if pos.get("basis") != "map" or sheet.get("source_id") != source_id:
        return False
    if files_in_source <= 1:
        return True
    locator = _locator_text(sheet.get("locator") or "").lower()
    candidates = {
        os.path.basename(file_path).lower(),
        os.path.splitext(os.path.basename(file_path))[0].lower(),
        short_key(file_path).lower(),
        sheet_key(file_path).lower(),
    }
    return any(candidate and candidate in locator for candidate in candidates)


def front_lines(root: pathlib.Path) -> list[dict]:
    lines: list[dict] = []
    for path in sorted((root / "data/front_lines").glob("*.json")):
        lines.extend(load(path).get("front_lines") or [])
    return lines


def manifest_sheets(root: pathlib.Path, source: dict) -> list[dict]:
    cache_path = source.get("cache_path")
    if not cache_path:
        return []
    path = root / cache_path / "manifest.json"
    if not path.exists():
        return []
    data = load(path)
    vault_dir = data.get("vault_dir") or ""
    return [{**sheet, "vault_dir": sheet.get("vault_dir") or vault_dir}
            for sheet in (data.get("sheets") or [])]


def front_line_task(source: dict, sheet: dict, today: str) -> dict:
    page = str(sheet.get("page") or "sheet")
    file_name = sheet.get("file") or ""
    date = str(sheet.get("date") or "")
    tid = f"task-front-line-{slug(page)}"
    vault_dir = (sheet.get("vault_dir") or "").strip("/")
    source_file = f"{vault_dir}/{file_name}" if vault_dir else file_name
    out = expect_inbox(source_file, ".pixels.json")
    priority = "high" if date in {"1941-11-28", "1941-12-06"} else "normal"
    body = f"""# Оцифровать линию фронта на {date}

## Зачем

Линия фронта на {date} снята с листа атласа Lage Ost, но в датасете её нет: пока лист
не обведён, слой `front_lines` пуст, а события дивизии не с чем сверить по месту. Без
этой линии нельзя собрать кадры фронта за ноябрь — начало декабря 1941 года.

## Что именно

- Лист: `{file_name}` (страница `{page}`)
- Источник: `{source['id']}` — {source.get('title', '')}
- Дата обстановки: **{date}** — дата линии обязана совпадать с датой листа.
- Масштаб 1:1 000 000: точность линии ±5–10 км, в данных `accuracy_km: 10`,
  `accuracy_level: sheet-1m`. Более точную линию по этому листу не получить.
- Обвести **80–150 точек** вдоль линии фронта в полосе Клин — Калинин — Ржев
  (или по всей видимой линии, если лист это позволяет): ровно, без «сшивания» с чужими
  схемами, только по самому листу.

## Чем и как

`tools/trace_front_line.html`, затем `tools/front_line_trace.py`.

1. Открыть скан листа из хранилища: `{source_file}`.
2. Откалибровать лист по 3–6 городам (координаты есть в `data/places.json`; для листа
   `ca000124` калибровка уже лежит в `data/calibration/lage-ost-ca000124.json` — её можно
   загрузить в инструменте кнопкой «загрузить JSON»).
3. Обвести линию фронта в `trace_front_line.html` и выгрузить пиксели, сохранив файл под именем из раздела ниже.
4. Положить выгрузку во входящие под именем из раздела ниже — движок переведёт её в
   `data/front_lines/1941.json` командой `front_line_trace.py`.

## Что ждём во входящих

`{out}` — выгрузка обводки линии (`pixels` + `calibration_points` из `trace_front_line.html`).

Положить в `{INBOX}`. {INBOX_NOTE}

## Когда закрыто

- в `data/front_lines/1941.json` есть линия `fl-{date}` с провенансом на лист `{page}`;
- `python3 tools/validate.py` и `python3 tools/build.py --check` зелёные.

Если линия на листе не читается или лист обрезан — написать об этом в задаче и не
подставлять координаты по памяти: тогда нужен другой экземпляр листа, это отдельная задача.
"""
    return {
        "id": tid, "kind": "trace-front-line", "status": "open", "priority": priority,
        "created": today,
        "about": {"source_id": source["id"], "page": page, "file": source_file, "date": date},
        "tool": "trace_front_line.html", "estimate_min": 90, "depends_on": [],
        "expects": [{"path": out, "why": "выгрузка обводки линии фронта", "required": True}],
        "done_when": [f"в data/front_lines/1941.json есть линия fl-{date} с провенансом на лист {page}",
                      "validate и build --check зелёные"],
        "body": body,
    }


def line_covers_sheet(line: dict, source_id: str, sheet_date: str, page: str) -> bool:
    prov = line.get("provenance") or {}
    locator = prov.get("locator") or {}
    if prov.get("source_id") != source_id:
        return False
    if locator.get("sheet") == page or locator.get("sheet_date") == sheet_date:
        return True
    value = (line.get("date") or {}).get("value") or {}
    return value.get("from") == sheet_date and value.get("to") == sheet_date


def generate(root: pathlib.Path, today: str) -> list[dict]:
    sources = {s["id"]: s for s in load(root / "data/sources.json")["sources"]}
    places = {p["id"]: p for p in load(root / "data/places.json")["places"]}
    positions, events = positions_and_events(root)
    calibration = calibration_state(root)
    lines = front_lines(root)

    wanted_places: dict[str, set[str]] = {}
    for pos in positions:
        if pos.get("place") and not pos.get("geometry"):
            wanted_places.setdefault(pos["place"], set()).add("positions")
    for event in events:
        for place_id in event.get("places") or []:
            wanted_places.setdefault(place_id, set()).add("events")

    tasks: list[dict] = []
    used_ids: set[str] = set()
    georef_ids: dict[str, str] = {}  # ключ — путь к файлу листа

    for source_id, source in sorted(sources.items()):
        if source.get("kind") not in {"map", "historical-map"}:
            continue
        files = source.get("files") or []
        for file_entry in files:
            state = calibration.get((source_id, file_entry["path"])) or {}
            if state.get("status") in {"georef", "checked"}:
                georef_ids[file_entry["path"]] = state.get("task_id") or ""
                if not any(position_from_sheet(pos, source_id, file_entry["path"], len(files))
                           for pos in positions):
                    task = _unique_task(trace_task(source, file_entry, today),
                                        file_entry["path"], used_ids)
                    used_ids.add(task["id"])
                    tasks.append(task)
                continue
            priority = "high" if source_id == "src-mapywig-100k" and "Klin" in file_entry["path"] else "normal"
            task = _unique_task(georef_task(source, file_entry, priority, today),
                                file_entry["path"], used_ids)
            used_ids.add(task["id"])
            tasks.append(task)
            georef_ids[file_entry["path"]] = task["id"]

    for source_id, source in sorted(sources.items()):
        if source.get("kind") != "historical-map":
            continue
        for sheet in manifest_sheets(root, source):
            page = str(sheet.get("page") or "")
            date = str(sheet.get("date") or "")
            if not page or not date:
                continue
            if any(line_covers_sheet(line, source_id, date, page) for line in lines):
                continue
            task = front_line_task(source, sheet, today)
            while task["id"] in used_ids:
                task["id"] += "-2"
            used_ids.add(task["id"])
            tasks.append(task)

    missing = sorted(pid for pid in wanted_places
                     if pid in places and places[pid].get("state") == "unfound")
    if missing:
        pairs = [(s, f) for s in sources.values() if s.get("kind") in {"map", "historical-map"}
                 for f in (s.get("files") or [])]
        if pairs:
            # Для декабря 1941 подходит лист Клина: Высоковск, Ямуга, Селинское — его район.
            target, sheet_file = next(((s, f) for s, f in pairs if "Klin" in f["path"]), pairs[0])
            georef_id = georef_ids.get(sheet_file["path"], "")
            task = _unique_task(
                places_task(target, {"source_id": target["id"], "file": sheet_file["path"]},
                            [places[pid] for pid in missing], georef_id, today),
                sheet_file["path"], used_ids)
            used_ids.add(task["id"])
            tasks.append(task)

    return tasks


# ---------------------------------------------------------------- запись

def _normalize_done(root: pathlib.Path) -> None:
    """Перенести задачи, помеченные done/dropped в корне, в tasks/done/."""
    tasks_dir = root / "tasks"
    done_dir = tasks_dir / "done"
    for path in sorted(tasks_dir.glob("task-*.md")):
        try:
            task = read_task(path)
        except Exception:  # noqa: BLE001 — битый файл не должен блокировать sync
            continue
        if task.get("status") not in {"done", "dropped"}:
            continue
        done_dir.mkdir(parents=True, exist_ok=True)
        dest = done_dir / path.name
        if not dest.exists():
            path.replace(dest)


def sync(root: pathlib.Path, today: str, dry_run: bool = False) -> int:
    if not dry_run:
        _normalize_done(root)
    existing = all_tasks(root)
    created, skipped = 0, 0
    generated = generate(root, today)
    (root / "tasks").mkdir(exist_ok=True)

    for task in generated:
        old = existing.get(task["id"])
        if old:
            if old.get("status") in {"done", "dropped"}:
                skipped += 1
                continue
            if old.get("status") == "in-work":
                skipped += 1
                print(f"  пропуск (in-work, есть заметки человека): {task['id']}")
                continue
            skipped += 1
            continue
        path = root / "tasks" / f"{task['id']}.md"
        if dry_run:
            print(f"  появится: {path.name} — {task['about']}")
        else:
            path.write_text(render_task(task), encoding="utf-8")
        created += 1
        existing[task["id"]] = task

    index = {"updated": today,
             "tasks": [{key: task.get(key) for key in
                        ("id", "kind", "status", "priority", "created", "depends_on", "about")}
                       for task in sorted(existing.values(), key=lambda t: (t["status"] != "open", t["id"]))]}
    if not dry_run:
        (root / "tasks/index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n",
                                               encoding="utf-8")

    print(f"задач: {len(existing)} (создано {created}, без изменений {skipped})")
    return 0


def list_tasks(root: pathlib.Path) -> int:
    tasks = all_tasks(root)
    if not tasks:
        print("задач нет — запустить sync")
        return 0
    for status in ("open", "in-work", "done", "dropped"):
        group = [t for t in tasks.values() if t.get("status") == status]
        if not group:
            continue
        print(f"\n{status} ({len(group)}):")
        for task in sorted(group, key=lambda t: (t.get("priority") != "high", t["id"])):
            deps = f" ← {', '.join(task['depends_on'])}" if task.get("depends_on") else ""
            print(f"  [{task.get('priority','normal'):6}] {task['id']}{deps}")
    return 0


def check(root: pathlib.Path) -> int:
    tasks = all_tasks(root)
    bad = 0
    for task in tasks.values():
        missing = [field for field in REQUIRED_FIELDS if task.get(field) in (None, "", [], {})]
        if missing:
            print(f"ОШИБКА  {task['id']}: нет полей {', '.join(missing)}")
            bad += 1
        if not task.get("expects"):
            print(f"ОШИБКА  {task['id']}: задача без ожидаемых файлов не может быть закрыта")
            bad += 1
        for dep in task.get("depends_on") or []:
            if dep and dep not in tasks:
                print(f"ОШИБКА  {task['id']}: зависимость '{dep}' не найдена")
                bad += 1
    print(f"задач: {len(tasks)}, нарушений: {bad}")
    return 1 if bad else 0


def _vault_bases(root: pathlib.Path) -> list[pathlib.Path]:
    """Где искать входящие: Obsidian vault (боевой) и корень проекта (тесты/фикстуры)."""
    return [pathlib.Path.home() / "Documents/Obsidian Vault", root]


def _source_dirname(task: dict) -> str:
    about = task.get("about") or {}
    source = about.get("file") or ""
    return os.path.dirname(source)


def _inbox_candidates(base: pathlib.Path, filename: str) -> list[pathlib.Path]:
    inbox = base / INBOX
    if not inbox.is_dir():
        return []
    canonical = inbox / filename
    found = [canonical] if canonical.is_file() else []
    found.extend(p for p in sorted(inbox.rglob(filename)) if p.is_file() and p != canonical)
    return found


def _folder_matches(candidate: pathlib.Path, inbox: pathlib.Path, task: dict) -> bool:
    source_dir = os.path.basename(_source_dirname(task))
    if not source_dir:
        return False
    try:
        parts = candidate.relative_to(inbox).parts[:-1]
    except ValueError:
        return False
    return source_dir in parts


def _shared_expected(all_tasks: dict[str, dict] | None, filename: str) -> bool:
    if not all_tasks:
        return False
    count = 0
    for task in all_tasks.values():
        if task.get("status") in {"done", "dropped"}:
            continue
        if any(os.path.basename(item.get("path", "")) == filename
               for item in task.get("expects") or []):
            count += 1
    return count > 1


def resolve_expected(root: pathlib.Path, task: dict,
                     all_tasks: dict[str, dict] | None = None
                     ) -> tuple[list[tuple[pathlib.Path, pathlib.Path]],
                                list[str], list[tuple[str, list[str]]]]:
    """Найти ожидаемые файлы: рядом с исходником или во входящих (корень/подпапки).

    Возвращает (найденные (путь, база vault), отсутствующие rel, неоднозначные (имя, пути)).
    """
    found: list[tuple[pathlib.Path, pathlib.Path]] = []
    missing: list[str] = []
    ambiguous: list[tuple[str, list[str]]] = []
    for item in task.get("expects") or []:
        if not item.get("required", True):
            continue
        rel = item["path"]
        filename = os.path.basename(rel)
        adjacent = None
        for base in _vault_bases(root):
            dest = base / _source_dirname(task) / filename if _source_dirname(task) else None
            if dest and dest.is_file():
                adjacent = (dest, base)
                break
        if adjacent:
            found.append(adjacent)
            continue
        candidates = [(c, base) for base in _vault_bases(root)
                      for c in _inbox_candidates(base, filename)]
        if not candidates:
            missing.append(rel)
            continue
        if len(candidates) == 1:
            cand, base = candidates[0]
            in_root = cand.parent == base / INBOX
            if in_root and _shared_expected(all_tasks, filename):
                ambiguous.append((filename, [str(c) for c, _ in candidates]))
            else:
                found.append((cand, base))
            continue
        matched = [(c, b) for c, b in candidates
                   if _folder_matches(c, b / INBOX, task)]
        if len(matched) == 1:
            found.append(matched[0])
        else:
            ambiguous.append((filename, [str(c) for c, _ in candidates]))
    return found, missing, ambiguous


def _destination(base: pathlib.Path, task: dict, filename: str) -> pathlib.Path | None:
    source_dir = _source_dirname(task)
    if not source_dir:
        return None
    return base / source_dir / filename


def _cleanup_empty_inbox_dirs(path: pathlib.Path, inbox: pathlib.Path) -> None:
    parent = path.parent
    while parent != inbox and parent.is_dir():
        try:
            parent.rmdir()
        except OSError:
            break
        parent = parent.parent


def _unique_task(task: dict, source_path: str, used: set[str]) -> dict:
    """Развести id задач для одинаковых имён исходников из разных папок."""
    if task["id"] not in used:
        return task
    parent = os.path.basename(os.path.dirname(source_path)) or "root"
    suffix = slug(parent, 24)
    if not suffix or suffix == "sheet":
        suffix = hashlib.sha1(parent.encode("utf-8")).hexdigest()[:6]
    tid = f"{task['id']}-{suffix}"
    n = 2
    while tid in used:
        tid = f"{task['id']}-{suffix}-{n}"
        n += 1
    task["id"] = tid
    return task


def _dataset_errors(root: pathlib.Path) -> list[str]:
    tools_dir = str(pathlib.Path(__file__).resolve().parent)
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    import validate as dataset_validate
    return dataset_validate.run(str(root), None)


def close(root: pathlib.Path, task_id: str, force: bool = False) -> int:
    tasks = all_tasks(root)
    task = tasks.get(task_id)
    if not task:
        print(f"задача '{task_id}' не найдена")
        return 1
    found, missing, ambiguous = resolve_expected(root, task, tasks)
    if (missing or ambiguous) and not force:
        if missing:
            print("закрытие отклонено — нет ожидаемых файлов:")
            for path in missing:
                print(f"  нет: {path}")
        if ambiguous:
            print("закрытие отклонено — неоднозначное совпадение имён:")
            for filename, paths in ambiguous:
                print(f"  {filename}:")
                for path in paths:
                    print(f"    {path}")
        print("файл без приёма не закрывает задачу: положить во входящие "
              "(при совпадении имён — в разные подпапки) и провести приём")
        return 1
    errors = _dataset_errors(root)
    if errors:
        print("закрытие отклонено — проверка датасета не пройдена:")
        for error in sorted(errors):
            print(f"  {error}")
        return 1
    moves: list[tuple[pathlib.Path, pathlib.Path, pathlib.Path]] = []
    for path, base in found:
        dest = _destination(base, task, path.name)
        if dest is None or dest == path:
            continue
        if dest.exists():
            print(f"закрытие отклонено — целевой файл уже существует: {dest}")
            return 1
        moves.append((path, dest, base / INBOX))
    for src, dest, inbox in moves:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dest))
        _cleanup_empty_inbox_dirs(src, inbox)
    task["status"] = "done"
    task["closed"] = dt.date.today().isoformat()
    done_dir = root / "tasks" / "done"
    done_dir.mkdir(parents=True, exist_ok=True)
    done_path = done_dir / f"{task_id}.md"
    old_path = pathlib.Path(task.get("_path") or root / "tasks" / f"{task_id}.md")
    done_path.write_text(render_task(task), encoding="utf-8")
    if old_path != done_path and old_path.exists():
        old_path.unlink()
    final_paths = [str(_destination(base, task, path.name) or path) for path, base in found]
    print(f"закрыто: {task_id} (файлов найдено: {len(found)}, отсутствует: {len(missing)})")
    for path in final_paths:
        print(f"  {path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["sync", "list", "close", "check"])
    parser.add_argument("task_id", nargs="?")
    parser.add_argument("--root", default=ROOT_DEFAULT)
    parser.add_argument("--date")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true", help="закрыть без файлов (не рекомендуется)")
    args = parser.parse_args(argv)

    root = pathlib.Path(args.root)
    today = args.date or dt.date.today().isoformat()
    if args.command == "sync":
        return sync(root, today, args.dry_run)
    if args.command == "list":
        return list_tasks(root)
    if args.command == "check":
        return check(root)
    if not args.task_id:
        print("нужен id задачи")
        return 1
    return close(root, args.task_id, args.force)


if __name__ == "__main__":
    sys.exit(main())
