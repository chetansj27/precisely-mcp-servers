"""
Catalog search: full-text search against catalog_datasets in postgres.

Database is the single runtime source of truth for dataset and field lookup.
"""

import json
import logging
import re
import math
from collections import Counter
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# ----------------------------------------------------------------- SQL search

SEARCH_SQL = """
SELECT
    type_name,
    description,
    category,
    graphql_field,
    entry_points,
    query_types,
    join_path,
    key_fields,
    synonyms,
    use_cases,
    ts_rank(fts_doc, query) AS rank
FROM catalog_datasets, websearch_to_tsquery('english', %(query)s) query
WHERE fts_doc @@ query
  {category_filter}
ORDER BY rank DESC
LIMIT %(limit)s;
"""

SEARCH_BY_CATEGORY_SQL = """
SELECT
    type_name, description, category, graphql_field,
    entry_points, query_types, join_path, key_fields,
    synonyms, use_cases
FROM catalog_datasets
WHERE category = %(category)s
ORDER BY type_name
LIMIT %(limit)s;
"""

SEMANTIC_SEARCH_SQL = """
SELECT
    type_name,
    description,
    category,
    graphql_field,
    entry_points,
    query_types,
    join_path,
    key_fields,
    synonyms,
    use_cases,
    (1 - (embedding <=> %(embedding)s::vector)) AS semantic_score
FROM catalog_datasets
WHERE embedding IS NOT NULL
    AND (%(category)s IS NULL OR category = %(category)s)
ORDER BY embedding <=> %(embedding)s::vector
LIMIT %(limit)s;
"""

SEMANTIC_CANDIDATES_SQL = """
SELECT
    type_name,
    description,
    category,
    graphql_field,
    entry_points,
    query_types,
    join_path,
    key_fields,
    synonyms,
    use_cases
FROM catalog_datasets
WHERE (%(category)s IS NULL OR category = %(category)s)
ORDER BY type_name
LIMIT %(limit)s;
"""

LIST_TYPES_SQL = """
SELECT
        f.type_name,
        COALESCE(d.category, 'schema') AS category,
        COUNT(*) AS field_count,
        SUM(CASE WHEN f.is_key THEN 1 ELSE 0 END) AS key_field_count,
        SUM(CASE WHEN f.is_deprecated THEN 1 ELSE 0 END) AS deprecated_field_count,
        SUM(CASE WHEN f.field_name LIKE '%%.%%' THEN 1 ELSE 0 END) AS nested_field_count
FROM catalog_fields f
LEFT JOIN catalog_datasets d ON d.type_name = f.type_name
WHERE (%(include_nested)s = true OR f.field_name NOT LIKE '%%.%%')
    AND (%(include_deprecated)s = true OR f.is_deprecated = false)
GROUP BY f.type_name, COALESCE(d.category, 'schema')
ORDER BY field_count DESC, f.type_name
LIMIT %(limit)s;
"""

TYPE_FIELDS_SQL = """
SELECT
        type_name, field_name, graphql_type, description, synonyms, is_key, is_deprecated
FROM catalog_fields
WHERE type_name = %(type_name)s
    AND (%(include_nested)s = true OR field_name NOT LIKE '%%.%%')
    AND (%(include_deprecated)s = true OR is_deprecated = false)
    AND (%(key_only)s = false OR is_key = true)
ORDER BY is_key DESC, field_name
LIMIT %(limit)s;
"""

FIELD_DETAILS_SQL = """
SELECT
        type_name, field_name, graphql_type, description, synonyms, is_key, is_deprecated
FROM catalog_fields
WHERE type_name = %(type_name)s
    AND field_name = %(field_name)s
LIMIT 1;
"""

CATALOG_STATS_SQL = """
SELECT
        COUNT(*) AS total_fields,
        COUNT(DISTINCT type_name) AS total_types,
        SUM(CASE WHEN is_key THEN 1 ELSE 0 END) AS key_fields,
        SUM(CASE WHEN is_deprecated THEN 1 ELSE 0 END) AS deprecated_fields,
        SUM(CASE WHEN field_name LIKE '%%.%%' THEN 1 ELSE 0 END) AS nested_fields
FROM catalog_fields;
"""

TOP_TYPES_SQL = """
SELECT
        type_name,
        COUNT(*) AS field_count
FROM catalog_fields
WHERE (%(include_nested)s = true OR field_name NOT LIKE '%%.%%')
    AND (%(include_deprecated)s = true OR is_deprecated = false)
GROUP BY type_name
ORDER BY field_count DESC, type_name
LIMIT %(limit)s;
"""

DECODE_MAPPINGS_FOR_TYPE_SQL = """
SELECT
    type_name,
    field_name,
    lookup_table,
    lookup_key_column,
    lookup_value_column,
    mapping_json,
    notes
FROM catalog_decode_mappings
WHERE type_name = %(type_name)s
ORDER BY field_name;
"""

DECODE_MAPPINGS_FOR_FIELDS_SQL = """
SELECT
    type_name,
    field_name,
    lookup_table,
    lookup_key_column,
    lookup_value_column,
    mapping_json,
    notes
FROM catalog_decode_mappings
WHERE type_name = %(type_name)s
    AND field_name = ANY(%(field_names)s)
ORDER BY field_name;
"""

DECODE_MAPPING_SQL = """
SELECT
    type_name,
    field_name,
    lookup_table,
    lookup_key_column,
    lookup_value_column,
    mapping_json,
    notes
FROM catalog_decode_mappings
WHERE type_name = %(type_name)s
    AND field_name = %(field_name)s
LIMIT 1;
"""

DECODE_VALUES_FOR_FIELDS_SQL = """
SELECT
    type_name,
    field_name,
    code,
    label,
    source
FROM catalog_decode_values
WHERE type_name = %(type_name)s
    AND field_name = ANY(%(field_names)s)
ORDER BY field_name, code;
"""


def _row_to_dict(row, columns) -> Dict[str, Any]:
    d = dict(zip(columns, row))
    for field in ("entry_points", "query_types", "key_fields"):
        if isinstance(d.get(field), str):
            d[field] = json.loads(d[field])
    return d


def _to_or_query(query: str) -> str:
    """
    Convert a natural language query to a websearch_to_tsquery OR expression.

    websearch_to_tsquery treats space as AND (like plainto_tsquery), so a broad
    multi-topic query like "flood wildfire crime neighborhood" returns 0 results.
    Inserting OR between each word enables any-match semantics while still
    ranking higher matches first via ts_rank.

    Quoted phrases are preserved (passed through unchanged).
    """
    # If the query already contains OR/AND operators, leave it as-is
    if re.search(r"\bOR\b|\bAND\b", query):
        return query
    # Split on whitespace, rejoin with OR for broad multi-term queries
    tokens = query.split()
    if len(tokens) <= 1:
        return query
    return " OR ".join(tokens)


_SEMANTIC_STOP_WORDS = {
    "a",
    "an",
    "and",
    "are",
    "by",
    "for",
    "from",
    "in",
    "is",
    "of",
    "on",
    "or",
    "the",
    "to",
    "with",
}


def _semantic_tokens(text: str) -> List[str]:
    tokens = re.findall(r"[a-z0-9]+", str(text).lower())
    return [t for t in tokens if len(t) > 1 and t not in _SEMANTIC_STOP_WORDS]


def _semantic_text(entry: Dict[str, Any]) -> str:
    parts: List[str] = [
        str(entry.get("type_name") or ""),
        str(entry.get("description") or ""),
        str(entry.get("category") or ""),
        str(entry.get("graphql_field") or ""),
    ]
    for list_field in ("synonyms", "use_cases", "entry_points", "key_fields"):
        value = entry.get(list_field)
        if isinstance(value, list):
            parts.append(" ".join(str(item) for item in value))
    return " ".join(parts)


def _cosine_similarity(counter_a: Counter, counter_b: Counter) -> float:
    if not counter_a or not counter_b:
        return 0.0
    dot = sum(
        counter_a[token] * counter_b[token] for token in set(counter_a) & set(counter_b)
    )
    norm_a = math.sqrt(sum(value * value for value in counter_a.values()))
    norm_b = math.sqrt(sum(value * value for value in counter_b.values()))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def _semantic_rank(
    query: str, candidates: List[Dict[str, Any]], limit: int
) -> List[Dict[str, Any]]:
    query_counter = Counter(_semantic_tokens(query))
    if not query_counter:
        return []

    scored: List[Dict[str, Any]] = []
    for entry in candidates:
        text_counter = Counter(_semantic_tokens(_semantic_text(entry)))
        score = _cosine_similarity(query_counter, text_counter)
        if score <= 0:
            continue
        enriched = dict(entry)
        enriched["semantic_score"] = round(score, 6)
        scored.append(enriched)

    scored.sort(key=lambda row: row.get("semantic_score", 0.0), reverse=True)
    return scored[:limit]


def search_pg(
    query: str,
    category: Optional[str] = None,
    limit: int = 5,
) -> List[Dict[str, Any]]:
    """Search catalog in postgres. Raises on connection failure."""
    from catalog.db import get_connection

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            if not query.strip() and category:
                cur.execute(
                    SEARCH_BY_CATEGORY_SQL, {"category": category, "limit": limit}
                )
            else:
                cat_filter = "AND category = %(category)s" if category else ""
                sql = SEARCH_SQL.format(category_filter=cat_filter)
                or_query = _to_or_query(query)
                params: Dict[str, Any] = {"query": or_query, "limit": limit}
                if category:
                    params["category"] = category
                cur.execute(sql, params)

            columns = [desc[0] for desc in cur.description]
            rows = cur.fetchall()
            fts_results = [_row_to_dict(r, columns) for r in rows]

            # Semantic fallback: pgvector nearest neighbors from catalog embeddings.
            if query.strip() and len(fts_results) < limit:
                from catalog.embeddings import embed_text, to_pgvector_literal

                cur.execute(
                    SEMANTIC_SEARCH_SQL,
                    {
                        "embedding": to_pgvector_literal(embed_text(query)),
                        "category": category,
                        "limit": limit,
                    },
                )
                semantic_cols = [desc[0] for desc in cur.description]
                semantic_rows = cur.fetchall()
                semantic_results = [
                    _row_to_dict(r, semantic_cols) for r in semantic_rows
                ]

                # Final lexical fallback for environments with sparse vectors.
                if not semantic_results:
                    cur.execute(
                        SEMANTIC_CANDIDATES_SQL,
                        {"category": category, "limit": max(limit * 20, 100)},
                    )
                    semantic_cols = [desc[0] for desc in cur.description]
                    semantic_rows = cur.fetchall()
                    semantic_candidates = [
                        _row_to_dict(r, semantic_cols) for r in semantic_rows
                    ]
                    semantic_results = _semantic_rank(
                        query=query,
                        candidates=semantic_candidates,
                        limit=limit,
                    )
                existing = {str(row.get("type_name") or "") for row in fts_results}
                for entry in semantic_results:
                    type_name = str(entry.get("type_name") or "")
                    if type_name in existing:
                        continue
                    fts_results.append(entry)
                    existing.add(type_name)
                    if len(fts_results) >= limit:
                        break

            return fts_results[:limit]
    finally:
        conn.close()


def list_types_pg(
    include_nested: bool = True,
    include_deprecated: bool = False,
    limit: int = 100,
) -> List[Dict[str, Any]]:
    """List catalog types with field counts from postgres."""
    from catalog.db import get_connection

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                LIST_TYPES_SQL,
                {
                    "include_nested": include_nested,
                    "include_deprecated": include_deprecated,
                    "limit": limit,
                },
            )
            columns = [desc[0] for desc in cur.description]
            rows = cur.fetchall()
            return [dict(zip(columns, r)) for r in rows]
    finally:
        conn.close()


def type_fields_pg(
    type_name: str,
    key_only: bool = False,
    include_nested: bool = True,
    include_deprecated: bool = False,
    limit: int = 200,
) -> List[Dict[str, Any]]:
    """Get fields for one type from postgres."""
    from catalog.db import get_connection

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                TYPE_FIELDS_SQL,
                {
                    "type_name": type_name,
                    "key_only": key_only,
                    "include_nested": include_nested,
                    "include_deprecated": include_deprecated,
                    "limit": limit,
                },
            )
            columns = [desc[0] for desc in cur.description]
            rows = cur.fetchall()
            return [dict(zip(columns, r)) for r in rows]
    finally:
        conn.close()


def field_details_pg(type_name: str, field_name: str) -> Optional[Dict[str, Any]]:
    """Get one exact field detail from postgres."""
    from catalog.db import get_connection

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                FIELD_DETAILS_SQL,
                {"type_name": type_name, "field_name": field_name},
            )
            row = cur.fetchone()
            if not row:
                return None
            columns = [desc[0] for desc in cur.description]
            return dict(zip(columns, row))
    finally:
        conn.close()


def decode_mappings_for_type_pg(
    type_name: str,
    field_names: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Get decode mappings for a type, optionally restricted to specific fields."""
    from catalog.db import get_connection

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            if field_names:
                cur.execute(
                    DECODE_MAPPINGS_FOR_FIELDS_SQL,
                    {"type_name": type_name, "field_names": field_names},
                )
            else:
                cur.execute(
                    DECODE_MAPPINGS_FOR_TYPE_SQL,
                    {"type_name": type_name},
                )
            columns = [desc[0] for desc in cur.description]
            rows = cur.fetchall()
            return [dict(zip(columns, r)) for r in rows]
    finally:
        conn.close()


def decode_mapping_pg(type_name: str, field_name: str) -> Optional[Dict[str, Any]]:
    """Get one decode mapping for a type + field."""
    from catalog.db import get_connection

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                DECODE_MAPPING_SQL,
                {"type_name": type_name, "field_name": field_name},
            )
            row = cur.fetchone()
            if not row:
                return None
            columns = [desc[0] for desc in cur.description]
            return dict(zip(columns, row))
    finally:
        conn.close()


def decode_values_for_fields_pg(
    type_name: str,
    field_names: List[str],
) -> List[Dict[str, Any]]:
    """Get normalized decode code-label rows for selected fields."""
    if not field_names:
        return []

    from catalog.db import get_connection

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                DECODE_VALUES_FOR_FIELDS_SQL,
                {"type_name": type_name, "field_names": field_names},
            )
            columns = [desc[0] for desc in cur.description]
            rows = cur.fetchall()
            return [dict(zip(columns, r)) for r in rows]
    finally:
        conn.close()


def catalog_stats_pg(
    include_nested: bool = True,
    include_deprecated: bool = True,
    top_types_limit: int = 10,
) -> Dict[str, Any]:
    """Get catalog-level field ingestion stats from postgres."""
    from catalog.db import get_connection

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(CATALOG_STATS_SQL)
            stats_cols = [desc[0] for desc in cur.description]
            stats_row = cur.fetchone()
            stats = dict(zip(stats_cols, stats_row)) if stats_row else {}

            cur.execute(
                TOP_TYPES_SQL,
                {
                    "include_nested": include_nested,
                    "include_deprecated": include_deprecated,
                    "limit": top_types_limit,
                },
            )
            top_cols = [desc[0] for desc in cur.description]
            top_rows = cur.fetchall()
            top_types = [dict(zip(top_cols, r)) for r in top_rows]
            return {"stats": stats, "top_types": top_types}
    finally:
        conn.close()


# ----------------------------------------------------------------- Fields search

SEARCH_FIELDS_SQL = """
SELECT
    type_name,
    field_name,
    graphql_type,
    description,
    synonyms,
    is_key,
    is_deprecated,
    ts_rank(fts_doc, query) AS rank
FROM catalog_fields, to_tsquery('english', %(tsquery)s) query
WHERE fts_doc @@ query
  {type_filter}
  AND (%(key_only)s = false OR is_key = true)
ORDER BY is_key DESC, rank DESC
LIMIT %(limit)s;
"""

SEMANTIC_SEARCH_FIELDS_SQL = """
SELECT
        type_name,
        field_name,
        graphql_type,
        description,
        synonyms,
        is_key,
        is_deprecated,
        (1 - (embedding <=> %(embedding)s::vector)) AS semantic_score
FROM catalog_fields
WHERE embedding IS NOT NULL
    {type_filter}
    AND (%(key_only)s = false OR is_key = true)
ORDER BY embedding <=> %(embedding)s::vector
LIMIT %(limit)s;
"""

FIELDS_BY_TYPE_SQL = """
SELECT
    type_name, field_name, graphql_type, description, synonyms, is_key, is_deprecated
FROM catalog_fields
WHERE type_name = %(type_name)s
  AND is_deprecated = false
  AND (%(key_only)s = false OR is_key = true)
ORDER BY is_key DESC, field_name
LIMIT %(limit)s;
"""


def _to_or_tsquery(query: str) -> str:
    """Convert a free-text query into a Postgres OR tsquery (word1 | word2 | ...)."""
    import re

    tokens = [t for t in re.split(r"\W+", query.lower()) if len(t) > 1]
    return " | ".join(tokens) if tokens else query


def search_fields_pg(
    query: str,
    type_name: Optional[str] = None,
    key_only: bool = False,
    limit: int = 10,
) -> List[Dict[str, Any]]:
    """Search catalog_fields in postgres. Raises on failure."""
    from catalog.db import get_connection

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            if not query.strip() and type_name:
                cur.execute(
                    FIELDS_BY_TYPE_SQL,
                    {"type_name": type_name, "key_only": key_only, "limit": limit},
                )
            else:
                type_filter = "AND type_name = %(type_name)s" if type_name else ""
                sql = SEARCH_FIELDS_SQL.format(type_filter=type_filter)
                params: Dict[str, Any] = {
                    "tsquery": _to_or_tsquery(query),
                    "key_only": key_only,
                    "limit": limit,
                }
                if type_name:
                    params["type_name"] = type_name
                cur.execute(sql, params)

            columns = [desc[0] for desc in cur.description]
            rows = cur.fetchall()
            results = [dict(zip(columns, r)) for r in rows]

            if query.strip() and len(results) < limit:
                from catalog.embeddings import embed_text, to_pgvector_literal

                type_filter = "AND type_name = %(type_name)s" if type_name else ""
                semantic_sql = SEMANTIC_SEARCH_FIELDS_SQL.format(
                    type_filter=type_filter
                )
                semantic_params: Dict[str, Any] = {
                    "embedding": to_pgvector_literal(embed_text(query)),
                    "key_only": key_only,
                    "limit": limit,
                }
                if type_name:
                    semantic_params["type_name"] = type_name

                cur.execute(semantic_sql, semantic_params)
                semantic_columns = [desc[0] for desc in cur.description]
                semantic_rows = cur.fetchall()
                semantic_results = [
                    dict(zip(semantic_columns, r)) for r in semantic_rows
                ]

                existing = {
                    (str(row.get("type_name") or ""), str(row.get("field_name") or ""))
                    for row in results
                }
                for row in semantic_results:
                    key = (
                        str(row.get("type_name") or ""),
                        str(row.get("field_name") or ""),
                    )
                    if key in existing:
                        continue
                    results.append(row)
                    existing.add(key)
                    if len(results) >= limit:
                        break

            return results[:limit]
    finally:
        conn.close()


def search_catalog_fields(
    query: str,
    type_name: Optional[str] = None,
    key_only: bool = False,
    limit: int = 10,
) -> Dict[str, Any]:
    """
    Search fields within the Precisely catalog.
    Returns matching field entries with type_name, field_name, type, description, synonyms.
    """
    results = search_fields_pg(
        query=query, type_name=type_name, key_only=key_only, limit=limit
    )
    source = "postgres"

    clean = []
    has_rank = False
    has_semantic_score = False
    for r in results:
        if r.get("rank") is not None:
            has_rank = True
        if r.get("semantic_score") is not None:
            has_semantic_score = True
        clean.append({k: v for k, v in r.items() if k not in ("rank", "fts_doc")})

    retrieval_mode = "fts"
    if not clean:
        retrieval_mode = "none"
    elif has_rank and has_semantic_score:
        retrieval_mode = "hybrid"
    elif (not has_rank) and has_semantic_score:
        retrieval_mode = "semantic"

    return {
        "results": clean,
        "source": source,
        "count": len(clean),
        "retrieval_mode": retrieval_mode,
    }


def get_catalog_types(
    include_nested: bool = True,
    include_deprecated: bool = False,
    limit: int = 100,
) -> Dict[str, Any]:
    """List available types in the field catalog with counts."""
    results = list_types_pg(
        include_nested=include_nested,
        include_deprecated=include_deprecated,
        limit=limit,
    )
    source = "postgres"

    return {"results": results, "source": source, "count": len(results)}


def get_catalog_type_fields(
    type_name: str,
    key_only: bool = False,
    include_nested: bool = True,
    include_deprecated: bool = False,
    limit: int = 200,
) -> Dict[str, Any]:
    """Return fields for one type from the field catalog."""
    results = type_fields_pg(
        type_name=type_name,
        key_only=key_only,
        include_nested=include_nested,
        include_deprecated=include_deprecated,
        limit=limit,
    )
    source = "postgres"

    return {
        "type_name": type_name,
        "results": results,
        "source": source,
        "count": len(results),
    }


def get_catalog_field(
    type_name: str,
    field_name: str,
) -> Dict[str, Any]:
    """Return one exact field metadata record by type + field path."""
    result = field_details_pg(type_name=type_name, field_name=field_name)
    source = "postgres"

    if not result:
        return {
            "error": f"Field not found: {type_name}.{field_name}",
            "type_name": type_name,
            "field_name": field_name,
            "source": source,
        }

    return {"result": result, "source": source}


def get_catalog_stats(
    include_nested: bool = True,
    include_deprecated: bool = True,
    top_types_limit: int = 10,
) -> Dict[str, Any]:
    """Return ingestion/coverage stats for the field catalog."""
    result = catalog_stats_pg(
        include_nested=include_nested,
        include_deprecated=include_deprecated,
        top_types_limit=top_types_limit,
    )
    source = "postgres"

    return {**result, "source": source}


def get_catalog_decode_mappings(
    type_name: str,
    field_names: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Return decode mappings for a type, optionally scoped to field names."""
    results = decode_mappings_for_type_pg(type_name=type_name, field_names=field_names)
    source = "postgres"
    return {
        "type_name": type_name,
        "field_names": field_names or [],
        "results": results,
        "count": len(results),
        "source": source,
    }


def get_catalog_decode_mapping(
    type_name: str,
    field_name: str,
) -> Dict[str, Any]:
    """Return one decode mapping record for a field."""
    result = decode_mapping_pg(type_name=type_name, field_name=field_name)
    source = "postgres"
    if not result:
        return {
            "error": f"Decode mapping not found: {type_name}.{field_name}",
            "type_name": type_name,
            "field_name": field_name,
            "source": source,
        }
    return {"result": result, "source": source}


# ----------------------------------------------------------------- Public API


def search_catalog(
    query: str,
    category: Optional[str] = None,
    limit: int = 5,
) -> Dict[str, Any]:
    """
    Search the Precisely dataset catalog.

    Uses postgres only.
    Returns a dict with 'results' list and 'source' ('postgres').
    """
    results = search_pg(query=query, category=category, limit=limit)
    source = "postgres"

    # Normalize key_fields/entry_points to lists if they came back as JSON strings
    clean = []
    has_rank = False
    has_semantic_score = False
    for r in results:
        entry = {k: v for k, v in r.items() if k not in ("rank", "fts_doc")}
        if r.get("rank") is not None:
            has_rank = True
        if r.get("semantic_score") is not None:
            has_semantic_score = True
        for field in ("entry_points", "query_types", "key_fields"):
            if isinstance(entry.get(field), str):
                try:
                    entry[field] = json.loads(entry[field])
                except Exception:
                    pass
        clean.append(entry)

    retrieval_mode = "fts"
    if not clean:
        retrieval_mode = "none"
    elif has_rank and has_semantic_score:
        retrieval_mode = "hybrid"
    elif (not has_rank) and has_semantic_score:
        retrieval_mode = "semantic"
    elif not has_rank:
        retrieval_mode = "catalog_scan"

    return {
        "results": clean,
        "source": source,
        "count": len(clean),
        "retrieval_mode": retrieval_mode,
    }
