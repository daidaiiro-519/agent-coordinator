"""skill.json の outputs の宣言から、出力の名前に対応するスキーマとテンプレートの場所を決める。"""

from __future__ import annotations

import json
from pathlib import Path

import json_schema_library
from skill_outputs.usecases.errors import UsecaseError

INTERFACE_TOOLS = ("shape", "render")  # 作る Skill へ写す口の道具


def declared_outputs(root: Path) -> list[str]:
    """root の skill.json の outputs（無ければ空）。"""
    document = root / "skill.json"
    try:
        value = json.loads(document.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise UsecaseError(f"{document} が無い。scripts/ は、skill.json があるフォルダの中に置く") from error
    except (OSError, json.JSONDecodeError) as error:
        raise UsecaseError(f"{document} を JSON として読めない（{error}）。JSON の誤りを直して、やり直す") from error
    return list(value.get("outputs", [])) if isinstance(value, dict) else []


def require_declared(root: Path, name: str) -> None:
    outputs = declared_outputs(root)
    if name not in outputs:
        listed = "、".join(outputs) or "（宣言が無い）"
        raise UsecaseError(
            f"出力 {name!r} は {root / 'skill.json'} の outputs に無い（宣言してあるのは {listed}）。"
            "名前を直すか、skill.json の outputs に足してから、やり直す"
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
        raise UsecaseError(f"{what} {path} が無い。パスを確かめて、やり直す") from error
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise UsecaseError(f"{what} {path} を JSON として読めない（{error}）。JSON の誤りを直して、やり直す") from error


def exposed_tools(root: Path, available: list[str]) -> list[str]:
    """CLI と MCP が出す道具：skill.json の scripts.tools にある名前（宣言が無ければ全部）。"""
    try:
        value = json.loads((root / "skill.json").read_text(encoding="utf-8"))
        declared = [tool["name"] for tool in value["scripts"]["tools"]]
    except (OSError, ValueError, KeyError, TypeError):
        return list(available)
    return [name for name in available if name in declared]


def load_jsonschema():
    """jsonschema を返す。使えなければ UsecaseError。"""
    try:
        return json_schema_library.load_jsonschema()
    except json_schema_library.Unavailable as error:
        raise UsecaseError(str(error)) from error
