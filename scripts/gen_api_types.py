"""Generate TypeScript types directly from FastAPI's OpenAPI schema (offline, zero npm network)."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from vitalis.api.main import app

OUT_PATH = Path("apps/web/src/api/schema.generated.ts")


def _ts_type(schema: dict[str, Any], schemas: dict[str, Any]) -> str:
    if "$ref" in schema:
        return schema["$ref"].rsplit("/", 1)[-1]
    if "anyOf" in schema:
        return " | ".join(_ts_type(sub, schemas) for sub in schema["anyOf"])
    if "enum" in schema:
        return " | ".join(repr(v).replace("'", '"') for v in schema["enum"])
    t = schema.get("type")
    if t == "string":
        return "string"
    if t in {"integer", "number"}:
        return "number"
    if t == "boolean":
        return "boolean"
    if t == "null":
        return "null"
    if t == "array":
        return f"Array<{_ts_type(schema.get('items') or {}, schemas)}>"
    if t == "object":
        addl = schema.get("additionalProperties")
        if isinstance(addl, dict):
            return f"Record<string, {_ts_type(addl, schemas)}>"
        return "Record<string, unknown>"
    return "unknown"


def render_typescript() -> str:
    spec = app.openapi()
    schemas: dict[str, Any] = (spec.get("components") or {}).get("schemas") or {}
    lines = [
        "/* AUTO-GENERATED from FastAPI OpenAPI schema via scripts/gen_api_types.py — DO NOT EDIT. */",
        "",
    ]
    for name in sorted(schemas):
        obj = schemas[name]
        props: dict[str, Any] = obj.get("properties") or {}
        required = set(obj.get("required") or [])
        lines.append(f"export interface {name} {{")
        for prop_name, prop_schema in props.items():
            opt = "" if prop_name in required else "?"
            lines.append(f"  {prop_name}{opt}: {_ts_type(prop_schema, schemas)};")
        lines.append("}")
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    args = parser.parse_args(argv)
    content = render_typescript()
    if args.check:
        if not args.out.exists() or args.out.read_text(encoding="utf-8") != content:
            raise SystemExit(f"{args.out} is out of date; run `python scripts/gen_api_types.py`")
        return 0
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(content, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
