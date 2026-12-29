#!/usr/bin/env python3
"""Приём выгрузки положений из tools/trace_front_line.html в data/positions/.

Файл из HTML — это уже набор положений вида {"year": 1941, "positions": [...]}.
Скрипт проверяет его схемой положения, дописывает записи в data/positions/<год>.json
и прогоняет полную проверку датасета. При ошибке файл откатывается, ручная правка
выгрузки не требуется.

    python3 tools/positions_import.py positions-klin-vi-1942.json
    python3 tools/positions_import.py positions-klin-vi-1942.json --check
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import jsonschema  # noqa: E402
import validate as vov  # noqa: E402

ROOT_DEFAULT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read_json(path: pathlib.Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def _write_json(path: pathlib.Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def validate_export(root: pathlib.Path, payload: dict) -> tuple[list[str], int | None]:
    """Проверить выгрузку схемой и вернуть (ошибки, год)."""
    dataset = vov.Dataset(str(root), None)
    validator = jsonschema.Draft202012Validator(
        dataset.schemas["position"], registry=vov._schema_registry(dataset))
    errors = [
        f"позиция {list(err.absolute_path)}: {err.message}"
        for err in sorted(validator.iter_errors(payload), key=lambda e: list(e.absolute_path))
    ]
    positions = payload.get("positions") if isinstance(payload, dict) else None
    if not isinstance(positions, list) or not positions:
        errors.append("выгрузка пуста: нужен непустой массив positions")
        return errors, None
    years = set()
    for pos in positions:
        if not isinstance(pos, dict):
            continue
        date = (pos.get("as_of") or {}).get("date") or ""
        if len(date) >= 4 and date[:4].isdigit():
            years.add(int(date[:4]))
    if len(years) != 1:
        errors.append("в одной выгрузке должны быть положения одного года, получено: "
                      + ", ".join(str(y) for y in sorted(years)) if years else "годы не определены")
        return errors, None
    year = next(iter(years))
    declared = payload.get("year")
    if declared is not None and declared != year:
        errors.append(f"year={declared} не совпадает с датами положений ({year})")
    ids = [p.get("id") for p in positions if isinstance(p, dict)]
    if len(ids) != len(set(ids)):
        errors.append("в выгрузке повторяются id положений")
    return errors, year


def import_file(root: pathlib.Path, input_path: pathlib.Path, check: bool = False,
                vault: str | None = None) -> tuple[int, list[str]]:
    try:
        payload = _read_json(input_path)
    except (OSError, json.JSONDecodeError) as exc:
        return 1, [f"не удалось прочитать {input_path}: {exc}"]

    errors, year = validate_export(root, payload)
    if errors:
        return 1, [f"ОШИБКА  {error}" for error in errors]
    assert year is not None
    positions = payload["positions"]

    target = root / "data" / "positions" / f"{year}.json"
    old_text = target.read_text(encoding="utf-8") if target.exists() else None
    if target.exists():
        existing = _read_json(target)
        if existing.get("year") != year:
            return 1, [f"ОШИБКА  {target}: year={existing.get('year')} не равен {year}"]
    else:
        existing = {"year": year, "positions": []}

    known_ids = {pos.get("id") for pos in existing.get("positions") or []}
    duplicates = sorted(str(pos.get("id")) for pos in positions if pos.get("id") in known_ids)
    if duplicates:
        return 1, [f"ОШИБКА  положения с такими id уже есть в данных: {', '.join(duplicates)}"]

    if check:
        return 0, [f"Проверено: положений к импорту {len(positions)} (год {year}), "
                  f"файл {os.path.relpath(str(input_path), str(root))}"]

    existing["positions"].extend(positions)
    _write_json(target, existing)
    dataset_errors = vov.run(str(root), vault)
    if dataset_errors:
        if old_text is None:
            target.unlink(missing_ok=True)
        else:
            target.write_text(old_text, encoding="utf-8")
        return 1, [f"ОШИБКА  {error}" for error in sorted(dataset_errors)]

    return 0, [f"Импортировано положений: {len(positions)} → {os.path.relpath(str(target), str(root))}"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("input", help="JSON-выгрузка положений из trace_front_line.html")
    parser.add_argument("--root", default=ROOT_DEFAULT)
    parser.add_argument("--vault", default=None)
    parser.add_argument("--check", action="store_true", help="только проверить, не записывать")
    args = parser.parse_args(argv)

    code, messages = import_file(pathlib.Path(args.root), pathlib.Path(args.input),
                                 args.check, args.vault)
    for message in messages:
        print(message)
    return code


if __name__ == "__main__":
    sys.exit(main())
