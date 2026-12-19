"""描く：出力の JSON を、出力の名前（と描き分けの指定）で決まるテンプレートに Jinja2 で流して、ファイルに書く。"""

from __future__ import annotations

from pathlib import Path

from skill_outputs.definition import escaping, tokens
from skill_outputs.usecases import declaration
from skill_outputs.usecases.errors import UsecaseError
from skill_outputs.usecases.check import check

_TEMPLATES = Path("assets") / "templates" / "output"
_TOKENS = Path("assets") / "tokens.json"
_SUFFIX = ".j2"


def template_for(root: Path, name: str, variant: str | None, format: str | None = None) -> Path:
    """テンプレートのファイル。描き分けの指定が無ければ <名前>.<拡張子>.j2、あれば <名前>/<指定>.<拡張子>.j2。拡張子が複数あるときは format（md か html）で選ぶ。"""
    folder = root / _TEMPLATES / name if variant else root / _TEMPLATES
    stem = variant or name
    found = sorted(p for p in folder.glob(f"{stem}.*{_SUFFIX}") if p.is_file()) if folder.is_dir() else []
    where = f"{folder.relative_to(root)}/{stem}.<拡張子>{_SUFFIX}"
    if not found:
        raise UsecaseError(f"出力 {name} のテンプレート {where} が無い")
    if format:
        chosen = [p for p in found if p.name == f"{stem}.{format}{_SUFFIX}"]
        if not chosen:
            raise UsecaseError(f"{where} に format {format!r} のテンプレートが無い（あるのは {'、'.join(p.name for p in found)}）")
        return chosen[0]
    if len(found) > 1:
        raise UsecaseError(f"{where} に当たるテンプレートが {len(found)} 個ある（{'、'.join(p.name for p in found)}）")
    return found[0]


def _folder_of(file: str | Path) -> dict:
    """描く出力の JSON があるフォルダが持つ、出力と参照の名前（スキーマのファイル名から読む）。SKILL.md の「出力と参照」の表が使う。スキーマが無いフォルダは、どちらも空。"""
    folder = Path(file).resolve().parent
    return {"outputs": declaration.names_in(folder, "output"), "references": declaration.names_in(folder, "references")}


def render(root: Path, name: str, file: str | Path, out: str | Path, variant: str | None = None, format: str | None = None, check_schema: bool = True) -> dict:
    """出力の JSON の形を確かめ、合えばテンプレートで描いて out に書き、{"ok": True, "name", "variant", "template", "path"} を返す。合わなければ書かず、{"ok": False, "violations"}（check と同じ）を返す。check_schema が偽のときは形を確かめない（出力でなく、Builder が出力に項目を足して組み立てた入力を描くとき）。"""
    try:
        import jinja2
    except ImportError as error:
        raise UsecaseError("jinja2 が入っていない。`uv run scripts/cli.py …` で動かすか、`pip install jsonschema jinja2` で入れて、やり直す") from error
    declaration.require_output(root, name)
    template = template_for(root, name, variant, format)
    if check_schema:
        shaped = check(root, name, file, tool="render")
        if not shaped["ok"]:
            return shaped
    value = declaration.read_json(Path(file), "出力の JSON")
    schema_file = declaration.schema_path(root, name)
    schema = declaration.read_json(schema_file, "スキーマ") if schema_file.is_file() else {}
    token_file = root / _TOKENS
    try:
        tree = tokens.tree(declaration.read_json(token_file, "トークン")) if token_file.is_file() else {}
    except (ValueError, KeyError, TypeError) as error:
        raise UsecaseError(f"{token_file} のトークンを読めない（{error}）") from error
    environment = jinja2.Environment(
        loader=jinja2.FileSystemLoader([template.parent, root / _TEMPLATES]),
        autoescape=template.name.endswith(".html" + _SUFFIX),
        keep_trailing_newline=True,
        undefined=jinja2.Undefined,
    )
    environment.policies["json.dumps_kwargs"] = {"ensure_ascii": False}
    environment.filters.update(yaml_string=escaping.yaml_string, toml_string=escaping.toml_string, toml_multiline=escaping.toml_multiline, table_cell=escaping.table_cell, tidy_lines=escaping.tidy_lines)
    try:
        text = environment.get_template(template.name).render(value=value, tokens=tree, schema=schema, folder=_folder_of(file))
    except jinja2.TemplateError as error:
        raise UsecaseError(f"テンプレート {template.relative_to(root)} で描けなかった（{error}）") from error
    path = Path(out).resolve()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    except OSError as error:
        raise UsecaseError(f"{path} を書けなかった（{error}）") from error
    return {"ok": True, "name": name, "variant": variant, "template": template.relative_to(root).as_posix(), "path": str(path)}
