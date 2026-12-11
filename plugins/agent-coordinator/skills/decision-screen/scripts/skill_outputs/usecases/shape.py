"""形の検証：出力の JSON を、skill.json の outputs の宣言で決まるスキーマに、標準の検証器（jsonschema）でかける。"""

from __future__ import annotations

from pathlib import Path

from skill_outputs.usecases import declaration
from skill_outputs.usecases.errors import UsecaseError


def _pointer(parts) -> str:
    return "/" + "/".join(str(part) for part in parts)


def shape(root: Path, name: str, file: str | Path, tool: str = "shape") -> dict:
    """{"ok": 真偽, "violations": [{"location", "reason", "next_action"}...]} を返す。location は JSON Pointer（根は /）。next_action は、直したあとにもう一度実行する道具 tool を示す。"""
    jsonschema = declaration.load_jsonschema()
    declaration.require_declared(root, name)
    schema = declaration.read_json(declaration.schema_path(root, name), "スキーマ")
    instance = declaration.read_json(Path(file), "出力の JSON")
    try:
        validator = jsonschema.Draft202012Validator(schema, registry=declaration.registry(root))
        validator.check_schema(schema)
    except jsonschema.SchemaError as error:
        raise UsecaseError(f"スキーマ {declaration.schema_path(root, name)} が JSON Schema 2020-12 として誤っている（{error.message}）。スキーマを直して、やり直す") from error
    violations = []
    for error in sorted(validator.iter_errors(instance), key=lambda e: [str(p) for p in e.absolute_path]):
        location = _pointer(error.absolute_path)
        reason = error.message
        if error.validator == "not" and isinstance(error.validator_value, dict) and error.validator_value.get("description"):
            reason = f"{error.instance!r} は、この規則に当たる値になっている：{error.validator_value['description']}"
        violations.append({
            "location": location,
            "reason": reason,
            "next_action": f"{file} の {location} を、スキーマの規則（{_pointer(error.absolute_schema_path)}）に合うように直し、{tool} をもう一度実行する",
        })
    return {"ok": not violations, "violations": violations}
