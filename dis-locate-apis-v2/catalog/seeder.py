"""
Seed the Precisely catalog into pgvector from schema_data.py and GraphQL schema.

Usage:
    python -m catalog.seeder

Requires CATALOG_DATABASE_URL or defaults to localhost:5432.
"""

import json
import logging
import sys
import os
from collections import Counter
from pathlib import Path
from typing import Dict, List

from catalog.db import get_connection, setup_schema, UPDATE_FTS_SQL
from catalog.embeddings import embed_text, to_pgvector_literal
from catalog.decode_mappings_data import CATALOG_DECODE_MAPPINGS
from catalog.schema_data import CATALOG_DATASETS
from catalog.schema_parser import get_schema_path, load_catalog_fields_from_schema

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

UPSERT_DATASET_SQL = """
INSERT INTO catalog_datasets (
    type_name, description, category, graphql_field,
    entry_points, query_types, join_path,
    key_fields, synonyms, use_cases, embedding
) VALUES (
    %(type_name)s, %(description)s, %(category)s, %(graphql_field)s,
    %(entry_points)s::jsonb, %(query_types)s::jsonb, %(join_path)s,
    %(key_fields)s::jsonb, %(synonyms)s, %(use_cases)s, %(embedding)s::vector
)
ON CONFLICT (type_name) DO UPDATE SET
    description   = EXCLUDED.description,
    category      = EXCLUDED.category,
    graphql_field = EXCLUDED.graphql_field,
    entry_points  = EXCLUDED.entry_points,
    query_types   = EXCLUDED.query_types,
    join_path     = EXCLUDED.join_path,
    key_fields    = EXCLUDED.key_fields,
    synonyms      = EXCLUDED.synonyms,
    use_cases     = EXCLUDED.use_cases,
    embedding     = EXCLUDED.embedding;
"""

UPSERT_FIELD_SQL = """
INSERT INTO catalog_fields (
    type_name, field_name, graphql_type,
    description, synonyms, is_key, is_deprecated, embedding
) VALUES (
    %(type_name)s, %(field_name)s, %(graphql_type)s,
    %(description)s, %(synonyms)s, %(is_key)s, %(is_deprecated)s, %(embedding)s::vector
)
ON CONFLICT (type_name, field_name) DO UPDATE SET
    graphql_type  = EXCLUDED.graphql_type,
    description   = EXCLUDED.description,
    synonyms      = EXCLUDED.synonyms,
    is_key        = EXCLUDED.is_key,
    is_deprecated = EXCLUDED.is_deprecated,
    embedding     = EXCLUDED.embedding;
"""

UPDATE_FIELDS_FTS_SQL = """
UPDATE catalog_fields
SET fts_doc = to_tsvector('english',
    type_name || ' ' ||
    field_name || ' ' ||
    COALESCE(description, '') || ' ' ||
    COALESCE(array_to_string(synonyms, ' '), '')
);
"""

UPSERT_DECODE_MAPPING_SQL = """
INSERT INTO catalog_decode_mappings (
    type_name,
    field_name,
    lookup_table,
    lookup_key_column,
    lookup_value_column,
    mapping_json,
    notes
) VALUES (
    %(type_name)s,
    %(field_name)s,
    %(lookup_table)s,
    %(lookup_key_column)s,
    %(lookup_value_column)s,
    %(mapping_json)s::jsonb,
    %(notes)s
)
ON CONFLICT (type_name, field_name) DO UPDATE SET
    lookup_table = EXCLUDED.lookup_table,
    lookup_key_column = EXCLUDED.lookup_key_column,
    lookup_value_column = EXCLUDED.lookup_value_column,
    mapping_json = EXCLUDED.mapping_json,
    notes = EXCLUDED.notes;
"""

UPSERT_DECODE_VALUE_SQL = """
INSERT INTO catalog_decode_values (
    type_name,
    field_name,
    code,
    label,
    source
) VALUES (
    %(type_name)s,
    %(field_name)s,
    %(code)s,
    %(label)s,
    %(source)s
)
ON CONFLICT (type_name, field_name, code) DO UPDATE SET
    label = EXCLUDED.label,
    source = EXCLUDED.source;
"""

DELETE_SEEDED_DECODE_VALUES_SQL = """
DELETE FROM catalog_decode_values
WHERE source = 'mapping_json'
   OR source LIKE 'external:%'
   OR source LIKE 'seed:%';
"""


def _seed_placeholder_decode_values_enabled() -> bool:
    raw = os.getenv("CATALOG_SEED_PLACEHOLDER_DECODE_VALUES", "true").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def _build_placeholder_decode_values(
    mappings: List[Dict[str, object]],
    explicit_rows: List[Dict[str, str]],
) -> List[Dict[str, str]]:
    """Create one placeholder decode row per mapping that has no explicit values."""
    explicit_pairs = {
        (str(row.get("type_name")), str(row.get("field_name")))
        for row in explicit_rows
        if row.get("type_name") and row.get("field_name")
    }

    placeholders: List[Dict[str, str]] = []
    for mapping in mappings:
        type_name = str(mapping.get("type_name") or "").strip()
        field_name = str(mapping.get("field_name") or "").strip()
        if not type_name or not field_name:
            continue

        pair = (type_name, field_name)
        if pair in explicit_pairs:
            continue

        lookup_table = str(mapping.get("lookup_table") or "").strip()
        label = "Lookup-backed decode mapping seeded"
        if lookup_table:
            label = f"Lookup-backed decode mapping seeded ({lookup_table})"

        placeholders.append(
            {
                "type_name": type_name,
                "field_name": field_name,
                "code": "__MAPPING_PRESENT__",
                "label": label,
                "source": "seed:placeholder",
            }
        )

    return placeholders


def _load_fields_or_fail(schema_path) -> tuple[List[Dict[str, object]], str]:
    """
    Load catalog fields from schema.

    Schema is required for field seeding to keep catalog coverage grounded in
    the actual SDL.
    """
    if schema_path.exists():
        catalog_fields = load_catalog_fields_from_schema(schema_path)
        logger.info(
            "Loaded %d fields from schema: %s", len(catalog_fields), schema_path
        )
        return catalog_fields, "schema"

    logger.error(
        "Schema file not found at %s. Field seeding requires a valid schema file. "
        "Set CATALOG_SCHEMA_PATH to an existing .graphqls file or place the default schema in repo root.",
        schema_path,
    )
    sys.exit(1)


def _validate_seed_inputs(
    datasets: List[Dict[str, object]],
    fields: List[Dict[str, object]],
) -> None:
    min_datasets = int(os.getenv("CATALOG_MIN_DATASETS", "1"))
    min_fields = int(os.getenv("CATALOG_MIN_FIELDS", "1"))

    if len(datasets) < min_datasets:
        logger.error(
            "Dataset count validation failed: got %d, expected >= %d",
            len(datasets),
            min_datasets,
        )
        sys.exit(1)

    if len(fields) < min_fields:
        logger.error(
            "Field count validation failed: got %d, expected >= %d",
            len(fields),
            min_fields,
        )
        sys.exit(1)

    dataset_categories = {
        str(entry.get("category", "")).strip()
        for entry in datasets
        if str(entry.get("category", "")).strip()
    }
    required_categories_env = os.getenv("CATALOG_REQUIRED_CATEGORIES", "")
    if required_categories_env.strip():
        required_categories = {
            part.strip() for part in required_categories_env.split(",") if part.strip()
        }
        missing = sorted(required_categories - dataset_categories)
        if missing:
            logger.error("Missing required categories: %s", ", ".join(missing))
            sys.exit(1)


def _log_seed_summary(
    datasets: List[Dict[str, object]],
    fields: List[Dict[str, object]],
    field_source: str,
) -> None:
    dataset_categories = sorted(
        {
            str(entry.get("category", "")).strip()
            for entry in datasets
            if str(entry.get("category", "")).strip()
        }
    )
    type_names = {str(field.get("type_name", "")).strip() for field in fields}
    field_count = len(fields)
    nested_count = sum(1 for field in fields if "." in str(field.get("field_name", "")))
    deprecated_count = sum(
        1 for field in fields if bool(field.get("is_deprecated", False))
    )
    key_count = sum(1 for field in fields if bool(field.get("is_key", False)))

    per_type_counts = Counter(
        str(field.get("type_name", "")).strip()
        for field in fields
        if str(field.get("type_name", "")).strip()
    )
    top_types = sorted(per_type_counts.items(), key=lambda pair: (-pair[1], pair[0]))[
        :5
    ]
    top_types_text = ", ".join(f"{name}:{count}" for name, count in top_types)

    logger.info(
        "Seed validation summary | source=%s | datasets=%d | field_types=%d | fields=%d | "
        "nested=%d | deprecated=%d | key=%d | categories=%s",
        field_source,
        len(datasets),
        len(type_names),
        field_count,
        nested_count,
        deprecated_count,
        key_count,
        ",".join(dataset_categories),
    )
    if top_types_text:
        logger.info("Top field-heavy types: %s", top_types_text)


def _decode_value_rows_from_json(payload: object, source: str) -> List[Dict[str, str]]:
    rows: List[Dict[str, str]] = []

    # Supported shapes:
    # 1) [{type_name, field_name, code, label, source?}, ...]
    # 2) {TypeName: {fieldName: {code: label}}}
    if isinstance(payload, list):
        for item in payload:
            if not isinstance(item, dict):
                continue
            type_name = item.get("type_name")
            field_name = item.get("field_name")
            code = item.get("code")
            label = item.get("label")
            if not type_name or not field_name or code is None or label is None:
                continue
            rows.append(
                {
                    "type_name": str(type_name),
                    "field_name": str(field_name),
                    "code": str(code),
                    "label": str(label),
                    "source": source,
                }
            )
        return rows

    if isinstance(payload, dict):
        for type_name, fields in payload.items():
            if not isinstance(fields, dict):
                continue
            for field_name, mapping in fields.items():
                if not isinstance(mapping, dict):
                    continue
                for code, label in mapping.items():
                    rows.append(
                        {
                            "type_name": str(type_name),
                            "field_name": str(field_name),
                            "code": str(code),
                            "label": str(label),
                            "source": source,
                        }
                    )
    return rows


def _load_external_decode_values() -> List[Dict[str, str]]:
    """Load optional authoritative decode values from JSON files."""
    raw_path = os.getenv("CATALOG_DECODE_VALUES_PATH", "").strip()
    if not raw_path:
        return []

    path = Path(raw_path)
    files: List[Path] = []
    if path.is_file() and path.suffix.lower() == ".json":
        files = [path]
    elif path.is_dir():
        files = sorted(path.glob("*.json"))

    all_rows: List[Dict[str, str]] = []
    for file_path in files:
        try:
            payload = json.loads(file_path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("Skipping decode values file %s: %s", file_path, exc)
            continue
        all_rows.extend(
            _decode_value_rows_from_json(
                payload=payload, source=f"external:{file_path.name}"
            )
        )

    logger.info("Loaded %d external decode values from %s", len(all_rows), path)
    return all_rows


def seed() -> None:
    try:
        conn = get_connection()
    except Exception as e:
        logger.error("Cannot connect to catalog database: %s", e)
        logger.error(
            "Start postgres with: docker compose up -d\n"
            "Then set CATALOG_DATABASE_URL or use default: "
            "postgresql://catalog:catalog@localhost:5432/catalog"
        )
        sys.exit(1)

    schema_path = get_schema_path()
    catalog_fields, field_source = _load_fields_or_fail(schema_path)
    external_decode_values = _load_external_decode_values()
    _validate_seed_inputs(CATALOG_DATASETS, catalog_fields)
    _log_seed_summary(CATALOG_DATASETS, catalog_fields, field_source)

    try:
        setup_schema(conn)

        with conn.cursor() as cur:
            for entry in CATALOG_DATASETS:
                embedding_text = " ".join(
                    [
                        str(entry.get("type_name") or ""),
                        str(entry.get("description") or ""),
                        " ".join(
                            str(value) for value in entry.get("synonyms", []) or []
                        ),
                        " ".join(
                            str(value) for value in entry.get("use_cases", []) or []
                        ),
                    ]
                )
                row = {
                    "type_name": entry["type_name"],
                    "description": entry["description"],
                    "category": entry["category"],
                    "graphql_field": entry.get("graphql_field"),
                    "entry_points": json.dumps(entry.get("entry_points", [])),
                    "query_types": json.dumps(entry.get("query_types", [])),
                    "join_path": entry.get("join_path"),
                    "key_fields": json.dumps(entry.get("key_fields", [])),
                    "synonyms": entry.get("synonyms", []),
                    "use_cases": entry.get("use_cases", []),
                    "embedding": to_pgvector_literal(embed_text(embedding_text)),
                }
                cur.execute(UPSERT_DATASET_SQL, row)

            cur.execute(UPDATE_FTS_SQL)

            for field in catalog_fields:
                embedding_text = " ".join(
                    [
                        str(field.get("type_name") or ""),
                        str(field.get("field_name") or ""),
                        str(field.get("description") or ""),
                        " ".join(
                            str(value) for value in field.get("synonyms", []) or []
                        ),
                    ]
                )
                cur.execute(
                    UPSERT_FIELD_SQL,
                    {
                        "type_name": field["type_name"],
                        "field_name": field["field_name"],
                        "graphql_type": field.get("graphql_type"),
                        "description": field.get("description"),
                        "synonyms": field.get("synonyms", []),
                        "is_key": field.get("is_key", False),
                        "is_deprecated": field.get("is_deprecated", False),
                        "embedding": to_pgvector_literal(embed_text(embedding_text)),
                    },
                )

            cur.execute(DELETE_SEEDED_DECODE_VALUES_SQL)

            explicit_decode_values: List[Dict[str, str]] = list(external_decode_values)

            for mapping in CATALOG_DECODE_MAPPINGS:
                cur.execute(
                    UPSERT_DECODE_MAPPING_SQL,
                    {
                        "type_name": mapping["type_name"],
                        "field_name": mapping["field_name"],
                        "lookup_table": mapping.get("lookup_table"),
                        "lookup_key_column": mapping.get("lookup_key_column"),
                        "lookup_value_column": mapping.get("lookup_value_column"),
                        "mapping_json": json.dumps(mapping.get("mapping_json", {})),
                        "notes": mapping.get("notes"),
                    },
                )

                mapping_json = mapping.get("mapping_json") or {}
                if isinstance(mapping_json, dict):
                    for code, label in mapping_json.items():
                        row = {
                            "type_name": mapping["type_name"],
                            "field_name": mapping["field_name"],
                            "code": str(code),
                            "label": str(label),
                            "source": "mapping_json",
                        }
                        explicit_decode_values.append(row)
                        cur.execute(UPSERT_DECODE_VALUE_SQL, row)

            for row in external_decode_values:
                cur.execute(UPSERT_DECODE_VALUE_SQL, row)

            placeholder_decode_values: List[Dict[str, str]] = []
            if _seed_placeholder_decode_values_enabled():
                placeholder_decode_values = _build_placeholder_decode_values(
                    mappings=CATALOG_DECODE_MAPPINGS,
                    explicit_rows=explicit_decode_values,
                )
                for row in placeholder_decode_values:
                    cur.execute(UPSERT_DECODE_VALUE_SQL, row)

            cur.execute(UPDATE_FIELDS_FTS_SQL)

        conn.commit()
        logger.info("Seeded %d catalog dataset entries.", len(CATALOG_DATASETS))
        logger.info("Seeded %d catalog field entries.", len(catalog_fields))
        logger.info("Seeded %d catalog decode mappings.", len(CATALOG_DECODE_MAPPINGS))
        logger.info("Seeded %d external decode values.", len(external_decode_values))
        logger.info(
            "Seeded %d placeholder decode values.", len(placeholder_decode_values)
        )
    finally:
        conn.close()


if __name__ == "__main__":
    seed()
