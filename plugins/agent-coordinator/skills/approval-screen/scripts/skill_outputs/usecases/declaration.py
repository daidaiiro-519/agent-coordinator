"""Skill のフォルダから、出力の名前（schemas/output/<名前>.schema.json）と、参照の名前（schemas/references/<名前>.schema.json）を読み、出力の名前に対応するスキーマとテンプレートの場所を決める。"""

from __future__ import annotations

import json
from pathlib import Path

import json_schema_library
from skill_outputs.usecases.errors import UsecaseError

INTERFACE_TOOLS = ("check", "render")  # 作る Skill へコピーするインターフェースの道具


def names_in(root: Path, section: str) -> list[str]:
    """root の schemas/<section>/ の下の <名前>.schema.json から読んだ名前（並びは名前順）。section は output か references。"""
    folder = root / "schemas" / section
    suffix = ".schema.json"
    return sorted(path.name[: -len(suffix)] for path in folder.glob(f"*{suffix}") if path.is_file()) if folder.is_dir() else []


def output_names(root: Path) -> list[str]:
    """root の Skill が持つ出力の名前（schemas/output/ の下のスキーマのファイル名）。"""
    return names_in(root, "output")


def require_output(root: Path, name: str) -> None:
    outputs = output_names(root)
    if name not in outputs:
        listed = "、".join(outputs) or "（スキーマが無い）"
        raise UsecaseError(
            f"出力 {name!r} のスキーマ {root / 'schemas' / 'output' / (name + '.schema.json')} が無い（あるのは {listed}）。"
        )


def schema_path(root: Path, name: str) -> Path:
    return root / "schemas" / "output" / f"{name}.schema.json"


def sibling_schemas(root: Path) -> dict[str, dict]:
    """出力のスキーマの $id → スキーマ。ほかの出力のスキーマの定義（$defs）を $ref で共有するときに、たどる先になる。読めない物は入れない。"""
    found = {}
    for path in sorted((root / "schemas" / "output").glob("*.schema.json")):
        try:
            schema = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        if isinstance(schema, dict) and isinstance(schema.get("$id"), str):
            found[schema["$id"]] = schema
    return found


def registry(root: Path):
    """sibling_schemas を、検証器が $ref でたどれる形（referencing の Registry）にする。"""
    from referencing import Registry
    from referencing.jsonschema import DRAFT202012

    return Registry().with_resources([(identifier, DRAFT202012.create_resource(schema)) for identifier, schema in sibling_schemas(root).items()])


def read_json(path: Path, what: str) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise UsecaseError(f"{what} {path} が無い") from error
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise UsecaseError(f"{what} {path} を JSON として読めない（{error}）") from error


def load_jsonschema():
    """jsonschema を返す。使えなければ UsecaseError。"""
    try:
        return json_schema_library.load_jsonschema()
    except json_schema_library.Unavailable as error:
        raise UsecaseError(str(error)) from error
