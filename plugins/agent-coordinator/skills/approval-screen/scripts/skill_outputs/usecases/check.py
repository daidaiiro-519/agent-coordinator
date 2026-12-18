"""形の検証：出力の JSON を、出力の名前（schemas/output/<名前>.schema.json）で決まるスキーマに、標準の検証器（jsonschema）でかける。"""

from __future__ import annotations

from pathlib import Path

from skill_outputs.usecases import declaration
from skill_outputs.usecases.errors import UsecaseError


def _pointer(parts) -> str:
    return "/" + "/".join(str(part) for part in parts)


def check(root: Path, name: str, file: str | Path, tool: str = "check") -> dict:
    """{"ok": 真偽, "violations": [{"location", "reason"}...]} を返す。location は JSON Pointer（根は /）。reason は、外れた理由と、外れたスキーマの規則の位置。"""
    jsonschema = declaration.load_jsonschema()
    declaration.require_output(root, name)
    schema = declaration.read_json(declaration.schema_path(root, name), "スキーマ")
    instance = declaration.read_json(Path(file), "出力の JSON")
    try:
        validator = jsonschema.Draft202012Validator(schema, registry=declaration.registry(root))
        validator.check_schema(schema)
    except jsonschema.SchemaError as error:
        raise UsecaseError(f"スキーマ {declaration.schema_path(root, name)} が JSON Schema 2020-12 として誤っている（{error.message}）") from error
    violations = []
    for error in sorted(validator.iter_errors(instance), key=lambda e: [str(p) for p in e.absolute_path]):
        location = _pointer(error.absolute_path)
        reason = error.message
        if error.validator == "not" and isinstance(error.validator_value, dict) and error.validator_value.get("description"):
            reason = f"{error.instance!r} は、この規則が禁じている値になっている：{error.validator_value['description']}"
        if error.validator in ("anyOf", "oneOf") and isinstance(error.schema, dict) and error.schema.get("description"):
            reason = f"{error.message[:60]}…。{error.schema['description']}"
        violations.append({
            "location": location,
            "reason": f"{reason}（スキーマの規則：{_pointer(error.absolute_schema_path)}）",
        })
    return {"ok": not violations, "violations": violations}
