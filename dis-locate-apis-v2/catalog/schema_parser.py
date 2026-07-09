"""Parse GraphQL SDL and generate full field-level catalog entries.

This replaces hand-curated field lists for coverage-critical workflows.
"""

from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Set

from catalog.schema_data import CATALOG_DATASETS

DEFAULT_SCHEMA_FILENAME = "schema (1).graphqls"


def _default_schema_path() -> Path:
    # catalog/ -> project root
    return Path(__file__).resolve().parent.parent / DEFAULT_SCHEMA_FILENAME


def get_schema_path() -> Path:
    env_path = os.getenv("CATALOG_SCHEMA_PATH")
    if env_path:
        return Path(env_path)
    return _default_schema_path()


def _split_camel(name: str) -> str:
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    s = s.replace("_", " ")
    return s.lower().strip()


def _is_key_field(field_name: str) -> bool:
    lower = field_name.lower()
    strong_keys = {
        "preciselyid",
        "parcelid",
        "buildingid",
        "propertyattributeid",
        "historicalpropertyattributeid",
        "pointofinterestid",
        "serviceabilityid",
        "apn",
        "fips",
        "geographyid",
        "postalcode",
    }
    if lower in strong_keys:
        return True
    if lower.endswith("id"):
        return True
    return False


def _build_synonyms(field_name: str, description: str) -> List[str]:
    synonyms = {_split_camel(field_name)}
    # Keep this lightweight and deterministic.
    desc_lower = (description or "").lower()
    for token in ("zip", "zipcode", "postal code", "latitude", "longitude"):
        if token in desc_lower:
            synonyms.add(token)
    return sorted(s for s in synonyms if s)


def _base_graphql_type(type_name: str) -> str:
    # Convert GraphQL wrappers like [Type!]! into Type.
    return type_name.replace("[", "").replace("]", "").replace("!", "").strip()


def _expand_nested_enabled() -> bool:
    raw = os.getenv("CATALOG_EXPAND_NESTED_FIELDS", "true").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def _category_map() -> Dict[str, str]:
    return {entry["type_name"]: entry["category"] for entry in CATALOG_DATASETS}


def parse_schema_fields(schema_text: str) -> List[Dict[str, object]]:
    """Extract all object-type fields from GraphQL SDL text."""
    dataset_categories = _category_map()
    parsed_fields: List[Dict[str, object]] = []
    fields_by_type: Dict[str, List[Dict[str, object]]] = {}

    current_type: Optional[str] = None
    pending_desc: Optional[str] = None
    in_block_desc = False
    block_desc_lines: List[str] = []

    type_start_re = re.compile(r"^\s*type\s+([A-Za-z_][A-Za-z0-9_]*)\b")
    # Field lines can include args and directives:
    # field(arg: Type): ReturnType @deprecated(...)
    field_re = re.compile(
        r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*(?:\([^)]*\))?\s*:\s*([^\s@]+)"
    )

    for raw_line in schema_text.splitlines():
        line = raw_line.rstrip()
        stripped = line.strip()

        if not stripped or stripped.startswith("#"):
            continue

        if in_block_desc:
            if '"""' in stripped:
                before, _, _ = stripped.partition('"""')
                if before:
                    block_desc_lines.append(before)
                pending_desc = " ".join(x.strip() for x in block_desc_lines).strip()
                block_desc_lines = []
                in_block_desc = False
            else:
                block_desc_lines.append(stripped)
            continue

        if stripped.startswith('"""'):
            if stripped.count('"""') >= 2:
                # Single-line triple-quoted description.
                pending_desc = stripped.split('"""')[1].strip()
            else:
                in_block_desc = True
                trailing = stripped.replace('"""', "", 1).strip()
                if trailing:
                    block_desc_lines.append(trailing)
            continue

        if stripped.startswith('"') and stripped.count('"') >= 2:
            pending_desc = stripped.split('"', 2)[1].strip()
            continue

        if current_type is None:
            match = type_start_re.match(stripped)
            if match:
                current_type = match.group(1)
            continue

        if stripped.startswith("}"):
            current_type = None
            pending_desc = None
            continue

        field_match = field_re.match(stripped)
        if not field_match:
            continue

        field_name = field_match.group(1)
        graphql_type = field_match.group(2)
        description = pending_desc or ""
        pending_desc = None
        is_deprecated = "@deprecated" in stripped

        entry = {
            "type_name": current_type,
            "field_name": field_name,
            "graphql_type": graphql_type,
            "description": description,
            "synonyms": _build_synonyms(field_name, description),
            "is_key": _is_key_field(field_name),
            "is_deprecated": is_deprecated,
            "category": dataset_categories.get(current_type, "schema"),
        }
        parsed_fields.append(entry)
        fields_by_type.setdefault(current_type, []).append(entry)

    if _expand_nested_enabled():
        known_types: Set[str] = set(fields_by_type.keys())
        seen_paths: Set[tuple[str, str]] = {
            (str(e["type_name"]), str(e["field_name"])) for e in parsed_fields
        }
        expanded: List[Dict[str, object]] = []

        for entry in parsed_fields:
            parent_type = str(entry["type_name"])
            parent_field = str(entry["field_name"])
            target_type = _base_graphql_type(str(entry["graphql_type"]))
            if target_type not in known_types:
                continue

            for child in fields_by_type.get(target_type, []):
                nested_field = f"{parent_field}.{child['field_name']}"
                key = (parent_type, nested_field)
                if key in seen_paths:
                    continue

                parent_desc = str(entry.get("description") or "")
                child_desc = str(child.get("description") or "")
                if parent_desc and child_desc:
                    nested_desc = f"{parent_desc} -> {child_desc}"
                else:
                    nested_desc = child_desc or parent_desc

                expanded_entry = {
                    "type_name": parent_type,
                    "field_name": nested_field,
                    "graphql_type": child["graphql_type"],
                    "description": nested_desc,
                    "synonyms": _build_synonyms(nested_field, nested_desc),
                    "is_key": bool(child.get("is_key", False)),
                    "is_deprecated": bool(entry.get("is_deprecated", False))
                    or bool(child.get("is_deprecated", False)),
                    "category": dataset_categories.get(parent_type, "schema"),
                }
                expanded.append(expanded_entry)
                seen_paths.add(key)

        parsed_fields.extend(expanded)

    return parsed_fields


def load_catalog_fields_from_schema(
    schema_path: Optional[Path] = None,
) -> List[Dict[str, object]]:
    path = schema_path or get_schema_path()
    text = path.read_text(encoding="utf-8")
    return parse_schema_fields(text)


@lru_cache(maxsize=1)
def load_catalog_fields_cached() -> List[Dict[str, object]]:
    return load_catalog_fields_from_schema()
