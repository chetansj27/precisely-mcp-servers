"""
CatalogMixin — adds search_catalog() and search_catalog_fields() to PreciselyAPI.

These are local catalog searches; they do NOT call the Precisely API.
They query the pgvector catalog database or fall back to in-memory data.
"""

import logging
import os
from typing import Any, Dict, List, Optional
import re

logger = logging.getLogger(__name__)


_GRAPHQL_TOOL_OVERRIDES: Dict[str, str] = {}

_SCALAR_GRAPHQL_TYPES = {
    "String",
    "Int",
    "Float",
    "Boolean",
    "ID",
    "BigDecimal",
    "BigInteger",
    "Long",
    "Short",
    "LocalDate",
    "LocalDateTime",
    "Date",
    "DateTime",
    "GeoJSON",
}

_DECODE_FIELD_SUFFIXES = ("code",)


def _planner_route_metadata() -> Dict[str, str]:
    """Return planner routing metadata for tiered model orchestration."""
    return {
        "route": os.getenv("CATALOG_PLANNER_ROUTE", "deterministic"),
        "preferred_model_tier": os.getenv("CATALOG_PLANNER_MODEL_TIER", "slm"),
    }


def _strict_validation_enabled() -> bool:
    raw = os.getenv("CATALOG_STRICT_EXECUTION_VALIDATION", "false").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def _execution_route(query_plan: Dict[str, Any]) -> Dict[str, str]:
    """Resolve executable route from plan metadata and environment policy."""
    routing = query_plan.get("routing") if isinstance(query_plan, dict) else {}
    if not isinstance(routing, dict):
        routing = {}

    route = str(routing.get("route") or "deterministic").strip().lower()
    model_tier = str(routing.get("preferred_model_tier") or "slm").strip().lower()

    if route not in {"deterministic", "slm", "llm"}:
        route = "deterministic"

    llm_enabled = os.getenv("CATALOG_ENABLE_LLM_ROUTE", "false").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }

    fallback_reason = ""
    if route == "llm" and not llm_enabled:
        route = "slm"
        fallback_reason = "llm route disabled; downgraded to slm"

    return {
        "requested_route": str(routing.get("route") or "deterministic"),
        "applied_route": route,
        "preferred_model_tier": model_tier,
        "fallback_reason": fallback_reason,
    }


def _prioritize_steps(
    steps: List[Dict[str, Any]],
    query: str,
    applied_route: str,
) -> List[Dict[str, Any]]:
    """Apply route-specific ranking and cap to execution steps."""
    if applied_route == "deterministic":
        return list(steps)

    query_tokens = {
        token
        for token in re.findall(r"[a-z0-9]+", str(query).lower())
        if len(token) > 1
    }

    scored_steps: List[Dict[str, Any]] = []
    for step in steps:
        if not isinstance(step, dict):
            continue
        text = " ".join(
            [
                str(step.get("type_name") or ""),
                str(step.get("category") or ""),
                str(step.get("graphql_field") or ""),
            ]
        ).lower()
        score = sum(1 for token in query_tokens if token in text)
        enriched = dict(step)
        enriched["route_score"] = score
        scored_steps.append(enriched)

    scored_steps.sort(
        key=lambda row: (
            row.get("route_score", 0),
            str(row.get("type_name") or ""),
        ),
        reverse=True,
    )

    default_cap = 8 if applied_route == "slm" else 6
    env_cap = os.getenv("CATALOG_EXECUTION_MAX_STEPS", "").strip()
    max_steps = default_cap
    if env_cap.isdigit():
        max_steps = max(1, int(env_cap))

    return scored_steps[:max_steps]


def _camel_to_snake(name: str) -> str:
    """Convert lowerCamel/Pascal names to snake_case."""
    s1 = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s1).lower()


def _resolve_tool_name(graphql_field: str, mode: str) -> List[str]:
    """Return candidate PreciselyAPI method names for a GraphQL field."""
    if graphql_field in _GRAPHQL_TOOL_OVERRIDES:
        return [_GRAPHQL_TOOL_OVERRIDES[graphql_field]]

    snake = _camel_to_snake(graphql_field)
    if mode == "by_id":
        return [f"get_{snake}_by_id", f"get_{snake}"]
    if mode == "custom":
        return [f"get_{snake}", f"get_{snake}_by_address", f"get_{snake}_by_id"]
    return [f"get_{snake}_by_address", f"get_{snake}"]


def _resolve_entry_point(entry_points: List[str], mode: str) -> Optional[str]:
    """Pick the best GraphQL entry point for this query mode."""
    if not entry_points:
        return None

    if mode == "by_id":
        if "getById" in entry_points:
            return "getById"
        if "getByAddress" in entry_points:
            return "getByAddress"
        return entry_points[0]

    if "getByAddress" in entry_points:
        return "getByAddress"
    if "getById" in entry_points:
        return "getById"
    return entry_points[0]


# Nested type expansions - subfields to select for complex GraphQL types
_NESTED_TYPE_EXPANSIONS: Dict[str, str] = {
    "ExtendedDetails": "{ value description }",
    "ExtendedDetailsFloat": "{ value description }",
    "ExtremeDetails": "{ baseLineModel extremeModel }",
    "ExtremeDetailsString": "{ baseLineModel extremeModel }",
    "ExtremeDetailsFloat": "{ baseLineModel extremeModel }",
}

# Relationship field types that should be excluded from selection
_RELATIONSHIP_TYPES = {
    "AddressPage",
    "ParcelPage",
    "BuildingPage",
    "PlacePage",
    "PropertyAttributePage",
    "FloodRiskPage",
    "WildfireRiskPage",
    "CoastalRiskPage",
    "EarthRiskPage",
    "HistoricalWeatherRiskPage",
    "PropertyFireRiskPage",
    "CrimeIndexPage",
    "GroundViewPage",
    "PsyteGeodemographicsPage",
    "ServiceabilityPage",
    "ReplacementCostPage",
    "HistoricalSalesPage",
    "NeighborhoodPage",
    "SchoolDistrictPage",
    "CollegePage",
    "SchoolAttendanceZonePage",
    "DataLinkDunAndBradstreetPage",
    "DatalinkOverturePage",
    "DatalinkGeoXRoofPage",
    "DatalinkGeoXPropertyPage",
    "DatalinkGeoXVegetationPage",
    "PlaceIQMetricsPage",
    "Neighborhoods",
    "Schools",
}


def _is_relationship_type(graphql_type: Optional[str]) -> bool:
    """Return True if field type is a relationship/page type that requires arguments."""
    if not graphql_type:
        return False
    raw = graphql_type.strip("[]!")
    return raw in _RELATIONSHIP_TYPES


def _expand_field(field_name: str, graphql_type: Optional[str]) -> Optional[str]:
    """Expand a field into its GraphQL selection string, including nested subfields if needed."""
    if not graphql_type:
        return field_name

    raw = graphql_type.strip("[]!")

    # Skip relationship types
    if raw in _RELATIONSHIP_TYPES:
        return None

    # Check if this is a nested type that needs expansion
    for nested_type, expansion in _NESTED_TYPE_EXPANSIONS.items():
        if raw == nested_type or raw.startswith(nested_type):
            return f"{field_name} {expansion}"

    # Scalar or other simple type - just return the field name
    return field_name


def _get_all_type_fields(
    type_name: str, include_deprecated: bool = False
) -> List[Dict[str, Any]]:
    """Get all fields for a type from the catalog database, excluding relationship fields."""
    from catalog.search import type_fields_pg

    all_fields = type_fields_pg(
        type_name=type_name,
        key_only=False,
        include_nested=True,
        include_deprecated=include_deprecated,
        limit=1000,
    )

    fields = []
    for f in all_fields:
        if f.get("type_name") != type_name:
            continue
        # Skip nested path fields (e.g., "address.city")
        if "." in f.get("field_name", ""):
            continue
        # Skip deprecated unless requested
        if f.get("is_deprecated") and not include_deprecated:
            continue
        # Skip relationship types
        if _is_relationship_type(f.get("graphql_type")):
            continue
        fields.append(f)
    return fields


def _build_selection_fields(type_name: str, key_fields: List[str]) -> List[str]:
    """Build GraphQL selection list for a type, expanding nested types as needed.

    If key_fields is provided, uses those as the basis. Otherwise fetches all
    non-deprecated, non-relationship fields from the catalog database.
    """
    all_fields = _get_all_type_fields(type_name, include_deprecated=True)

    # Build field metadata map
    fields_for_type = {
        f["field_name"]: f
        for f in all_fields
        if f.get("type_name") == type_name and "." not in f.get("field_name", "")
    }

    # If no key_fields provided or empty, get all available non-deprecated fields
    if not key_fields:
        key_fields = [
            f["field_name"] for f in all_fields if not f.get("is_deprecated", False)
        ]

    selected: List[str] = []
    seen_fields = set()

    for field_name in key_fields:
        if field_name in seen_fields:
            continue

        field_meta = fields_for_type.get(field_name)
        if not field_meta:
            # Field not in catalog, include as-is (might be valid but not cataloged)
            selected.append(field_name)
            seen_fields.add(field_name)
            continue

        # Skip deprecated fields
        if field_meta.get("is_deprecated"):
            continue

        graphql_type = field_meta.get("graphql_type")
        expanded = _expand_field(field_name, graphql_type)

        if expanded:
            selected.append(expanded)
            seen_fields.add(field_name)

    # Always ensure preciselyID is included first if available
    if "preciselyID" in fields_for_type and "preciselyID" not in seen_fields:
        preciselyID_expanded = _expand_field(
            "preciselyID", fields_for_type["preciselyID"].get("graphql_type")
        )
        if preciselyID_expanded:
            selected.insert(0, preciselyID_expanded)

    return selected or ["preciselyID"]


def _selection_field_names(selection_fields: List[str]) -> List[str]:
    """Convert GraphQL selections to top-level field names."""
    names: List[str] = []
    seen = set()
    for selection in selection_fields:
        field_name = str(selection).strip().split(" ", 1)[0]
        if not field_name or field_name in seen:
            continue
        seen.add(field_name)
        names.append(field_name)
    return names


def _encoded_field_candidates(type_name: str, field_names: List[str]) -> List[str]:
    """Heuristic for fields that likely require decode mapping."""
    if not field_names:
        return []

    candidates = []
    seen = set()
    for name in field_names:
        lowered = str(name).lower()
        if lowered.endswith(_DECODE_FIELD_SUFFIXES) and lowered not in seen:
            candidates.append(name)
            seen.add(lowered)
    return candidates


def _resolve_decode_plan(type_name: str, field_names: List[str]) -> Dict[str, Any]:
    """Resolve decode mappings for selected fields and report unresolved ones."""
    from catalog.search import decode_mappings_for_type_pg, decode_values_for_fields_pg

    selected_fields = list(field_names)
    candidate_fields = _encoded_field_candidates(type_name, selected_fields)
    mappings = decode_mappings_for_type_pg(
        type_name=type_name, field_names=selected_fields
    )
    decode_values = decode_values_for_fields_pg(
        type_name=type_name,
        field_names=selected_fields,
    )

    values_by_field: Dict[str, Dict[str, str]] = {}
    for row in decode_values:
        field_name = str(row.get("field_name") or "")
        code = row.get("code")
        label = row.get("label")
        if not field_name or code is None or label is None:
            continue
        values_by_field.setdefault(field_name, {})[str(code)] = str(label)

    resolved_mappings: List[Dict[str, Any]] = []
    for mapping in mappings:
        field_name = str(mapping.get("field_name") or "")
        mapping_json = mapping.get("mapping_json") or {}
        effective_mapping: Dict[str, str] = {}
        if isinstance(mapping_json, dict):
            effective_mapping.update({str(k): str(v) for k, v in mapping_json.items()})
        effective_mapping.update(values_by_field.get(field_name, {}))

        resolved_entry = dict(mapping)
        resolved_entry["effective_mapping"] = effective_mapping
        resolved_entry["effective_mapping_size"] = len(effective_mapping)
        resolved_entry["mapping_sources"] = {
            "mapping_json": len(mapping_json) if isinstance(mapping_json, dict) else 0,
            "decode_values": len(values_by_field.get(field_name, {})),
        }
        resolved_mappings.append(resolved_entry)
    mapped_fields = {
        str(mapping.get("field_name"))
        for mapping in resolved_mappings
        if mapping.get("field_name")
    }
    unresolved_fields = [
        field_name for field_name in candidate_fields if field_name not in mapped_fields
    ]

    return {
        "type_name": type_name,
        "selected_fields": selected_fields,
        "candidate_encoded_fields": candidate_fields,
        "resolved_mappings": resolved_mappings,
        "unresolved_fields": unresolved_fields,
    }


def _apply_decode_mappings(
    payload: Dict[str, Any],
    decode_plan: Dict[str, Any],
) -> Dict[str, Any]:
    """Apply inline decode mappings to data rows and return decode diagnostics."""
    if not isinstance(payload, dict):
        return {
            "payload": payload,
            "decode": {
                "applied_fields": [],
                "unresolved_fields": decode_plan.get("unresolved_fields", []),
                "unmapped_values": [],
            },
        }

    data_rows = payload.get("data")
    if not isinstance(data_rows, list):
        return {
            "payload": payload,
            "decode": {
                "applied_fields": [],
                "unresolved_fields": decode_plan.get("unresolved_fields", []),
                "unmapped_values": [],
            },
        }

    resolved = decode_plan.get("resolved_mappings", [])
    mapping_by_field: Dict[str, Dict[str, str]] = {}
    for entry in resolved:
        field_name = entry.get("field_name")
        effective_mapping = entry.get("effective_mapping")
        if (
            not field_name
            or not isinstance(effective_mapping, dict)
            or not effective_mapping
        ):
            continue
        mapping_by_field[str(field_name)] = {
            str(k): str(v) for k, v in effective_mapping.items()
        }

    transformed_rows: List[Dict[str, Any]] = []
    unmapped_values: List[Dict[str, Any]] = []

    for row in data_rows:
        if not isinstance(row, dict):
            transformed_rows.append(row)
            continue

        updated = dict(row)
        for field_name, value_map in mapping_by_field.items():
            raw_value = row.get(field_name)
            if raw_value is None:
                continue

            mapped_value = value_map.get(str(raw_value))
            label_field = f"{field_name}Label"
            if mapped_value is None:
                unmapped_values.append(
                    {
                        "field": field_name,
                        "value": raw_value,
                    }
                )
                continue

            updated[label_field] = mapped_value
        transformed_rows.append(updated)

    transformed_payload = dict(payload)
    transformed_payload["data"] = transformed_rows

    return {
        "payload": transformed_payload,
        "decode": {
            "applied_fields": sorted(mapping_by_field.keys()),
            "unresolved_fields": decode_plan.get("unresolved_fields", []),
            "unmapped_values": unmapped_values,
        },
    }


def _validate_step_payload(payload: Any) -> Dict[str, Any]:
    """Validate one dataset payload for shape and minimal data expectations."""
    errors: List[str] = []
    warnings: List[str] = []

    if not isinstance(payload, dict):
        errors.append("Payload is not an object")
        return {"errors": errors, "warnings": warnings}

    metadata = payload.get("metadata")
    data = payload.get("data")

    if metadata is None:
        warnings.append("Missing metadata block")
    elif not isinstance(metadata, dict):
        warnings.append("Metadata block is not an object")

    if data is None:
        errors.append("Missing data array")
        return {"errors": errors, "warnings": warnings}

    if not isinstance(data, list):
        errors.append("Data field is not an array")
        return {"errors": errors, "warnings": warnings}

    if len(data) == 0:
        warnings.append("Data array is empty")

    non_object_rows = sum(1 for row in data if not isinstance(row, dict))
    if non_object_rows > 0:
        warnings.append(f"{non_object_rows} row(s) are not objects")

    return {"errors": errors, "warnings": warnings}


def _build_dataset_query(
    entry_point: str,
    graphql_field: str,
    selection_fields: List[str],
) -> str:
    """Build one dataset query using getByAddress/getById."""
    selection = " ".join(selection_fields)

    if entry_point == "getById":
        return (
            "query CatalogById($id: String!, $queryType: QueryType!) "
            "{ getById(id: $id, queryType: $queryType) "
            f"{{ {graphql_field} {{ metadata {{ count vintage }} data {{ {selection} }} }} }} }}"
        )

    return (
        "query CatalogByAddress($address: String!, $country: String!) "
        "{ getByAddress(address: $address, country: $country) "
        f"{{ {graphql_field} {{ metadata {{ count vintage }} data {{ {selection} }} }} }} }}"
    )


def _build_combined_dataset_query(
    entry_point: str,
    dataset_specs: List[Dict[str, Any]],
) -> str:
    """Build a single GraphQL query containing multiple dataset blocks."""
    blocks = []
    for spec in dataset_specs:
        field = spec["graphql_field"]
        selection = " ".join(spec["selection_fields"])
        blocks.append(
            f"{field} {{ metadata {{ count vintage }} data {{ {selection} }} }}"
        )
    blocks_str = " ".join(blocks)

    if entry_point == "getById":
        return (
            "query CatalogMultiById($id: String!, $queryType: QueryType!) "
            "{ getById(id: $id, queryType: $queryType) "
            f"{{ {blocks_str} }} }}"
        )

    return (
        "query CatalogMultiByAddress($address: String!, $country: String!) "
        "{ getByAddress(address: $address, country: $country) "
        f"{{ {blocks_str} }} }}"
    )


class CatalogMixin:
    """Mixin that adds catalog search to PreciselyAPI."""

    def search_catalog(
        self,
        query: str,
        category: Optional[str] = None,
        limit: int = 5,
    ) -> Dict[str, Any]:
        """
        Search the Precisely dataset catalog by natural language query.

        Args:
            query:    Natural language search string (e.g. "flood risk", "property owner").
            category: Optional filter — one of: core, property, risk, demographics,
                      neighborhood, education, datalink, utility, poi.
            limit:    Maximum number of results (default 5, max 20).

        Returns:
            Dict with 'results' (list of matching datasets), 'count', and 'source'.
        """
        from catalog.search import search_catalog

        limit = max(1, min(int(limit), 20))
        try:
            return search_catalog(query=query, category=category, limit=limit)
        except Exception as e:
            logger.error("Catalog search error: %s", e)
            return {"error": str(e), "results": [], "count": 0}

    def search_catalog_fields(
        self,
        query: str,
        type_name: Optional[str] = None,
        key_only: bool = False,
        limit: int = 10,
    ) -> Dict[str, Any]:
        """
        Search the Precisely field catalog by natural language query.

        Args:
            query:     Natural language search for a field concept (e.g. "bedrooms", "sale price").
            type_name: Optional GraphQL type name to restrict results (e.g. "FloodRisk").
            key_only:  When True, return only the most important fields.
            limit:     Maximum number of results (default 10, max 30).

        Returns:
            Dict with 'results' (list of matching fields), 'count', and 'source'.
        """
        from catalog.search import search_catalog_fields

        limit = max(1, min(int(limit), 30))
        try:
            return search_catalog_fields(
                query=query, type_name=type_name, key_only=key_only, limit=limit
            )
        except Exception as e:
            logger.error("Catalog fields search error: %s", e)
            return {"error": str(e), "results": [], "count": 0}

    def get_catalog_types(
        self,
        include_nested: bool = True,
        include_deprecated: bool = False,
        limit: int = 100,
    ) -> Dict[str, Any]:
        """List available schema types in the catalog with field counts."""
        from catalog.search import get_catalog_types

        limit = max(1, min(int(limit), 500))
        try:
            return get_catalog_types(
                include_nested=include_nested,
                include_deprecated=include_deprecated,
                limit=limit,
            )
        except Exception as e:
            logger.error("Catalog types error: %s", e)
            return {"error": str(e), "results": [], "count": 0}

    def get_catalog_type_fields(
        self,
        type_name: str,
        key_only: bool = False,
        include_nested: bool = True,
        include_deprecated: bool = False,
        limit: int = 200,
    ) -> Dict[str, Any]:
        """Get all fields for a given GraphQL type from the catalog."""
        from catalog.search import get_catalog_type_fields

        limit = max(1, min(int(limit), 1000))
        try:
            return get_catalog_type_fields(
                type_name=type_name,
                key_only=key_only,
                include_nested=include_nested,
                include_deprecated=include_deprecated,
                limit=limit,
            )
        except Exception as e:
            logger.error("Catalog type fields error: %s", e)
            return {"error": str(e), "results": [], "count": 0}

    def get_catalog_field(
        self,
        type_name: str,
        field_name: str,
    ) -> Dict[str, Any]:
        """Get one exact field metadata record from the catalog."""
        from catalog.search import get_catalog_field

        try:
            return get_catalog_field(type_name=type_name, field_name=field_name)
        except Exception as e:
            logger.error("Catalog field details error: %s", e)
            return {"error": str(e)}

    def get_catalog_decode_mappings(
        self,
        type_name: str,
        field_names: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Get decode mappings for one type, optionally scoped to specific fields."""
        from catalog.search import get_catalog_decode_mappings

        try:
            return get_catalog_decode_mappings(
                type_name=type_name,
                field_names=field_names,
            )
        except Exception as e:
            logger.error("Catalog decode mappings error: %s", e)
            return {"error": str(e), "results": [], "count": 0}

    def get_catalog_decode_mapping(
        self,
        type_name: str,
        field_name: str,
    ) -> Dict[str, Any]:
        """Get decode mapping metadata for one exact type + field."""
        from catalog.search import get_catalog_decode_mapping

        try:
            return get_catalog_decode_mapping(
                type_name=type_name, field_name=field_name
            )
        except Exception as e:
            logger.error("Catalog decode mapping error: %s", e)
            return {"error": str(e)}

    def get_catalog_stats(
        self,
        include_nested: bool = True,
        include_deprecated: bool = True,
        top_types_limit: int = 10,
    ) -> Dict[str, Any]:
        """Get ingestion/coverage stats for the catalog."""
        from catalog.search import get_catalog_stats

        top_types_limit = max(1, min(int(top_types_limit), 50))
        try:
            return get_catalog_stats(
                include_nested=include_nested,
                include_deprecated=include_deprecated,
                top_types_limit=top_types_limit,
            )
        except Exception as e:
            logger.error("Catalog stats error: %s", e)
            return {"error": str(e)}

    def assess_catalog_coverage(
        self,
        query: str,
        category: Optional[str] = None,
        dataset_limit: int = 3,
        field_limit: int = 3,
    ) -> Dict[str, Any]:
        """
        Assess whether the catalog can answer a natural-language use case.

        Splits the query into concepts, matches each against the dataset and
        field catalogs, and returns an answerable / partial / not_answerable
        verdict with a confidence score. Use this before asserting coverage —
        it exists to catch the false-positive case where a use case sounds
        plausible but has no grounded catalog match.
        """
        from catalog.coverage import assess_coverage

        dataset_limit = max(1, min(int(dataset_limit), 10))
        field_limit = max(1, min(int(field_limit), 10))
        try:
            return assess_coverage(
                query=query,
                category=category,
                dataset_limit=dataset_limit,
                field_limit=field_limit,
            )
        except Exception as e:
            logger.error("Catalog coverage assessment error: %s", e)
            return {"error": str(e), "verdict": "unknown", "concepts": []}

    def build_catalog_query_plan(
        self,
        query: str,
        category: Optional[str] = None,
        limit: int = 10,
        mode: str = "by_address",
        address: Optional[str] = None,
        country: str = "US",
        include_unmapped: bool = False,
    ) -> Dict[str, Any]:
        """
        Build a generic catalog-driven execution plan for GraphQL-backed data tools.

        mode values:
          - by_address: prioritize tools that accept address/country
          - by_id: prioritize tools that accept id/queryType
          - custom: include broad candidates, caller fills arguments
        """
        if mode not in {"by_address", "by_id", "custom"}:
            return {
                "error": "mode must be one of: by_address, by_id, custom",
                "query_plan": None,
            }

        from catalog.query_templates import match_query_template

        planner_route = _planner_route_metadata()
        template = match_query_template(query=query, mode=mode, category=category)
        template_catalog_query = (
            template.get("catalog_query") if isinstance(template, dict) else query
        )
        requested_graphql_fields = set(
            template.get("graphql_fields", []) if isinstance(template, dict) else []
        )

        limit = max(1, min(int(limit), 20))
        catalog_result = self.search_catalog(
            query=template_catalog_query,
            category=category
            or (template.get("category") if isinstance(template, dict) else None),
            limit=limit,
        )
        if isinstance(catalog_result, dict) and catalog_result.get("error"):
            return {
                "error": catalog_result["error"],
                "query_plan": None,
            }

        datasets = (
            catalog_result.get("results", [])
            if isinstance(catalog_result, dict)
            else []
        )
        steps: List[Dict[str, Any]] = []
        seen_fields = set()

        for dataset in datasets:
            graphql_field = dataset.get("graphql_field")
            if not graphql_field:
                continue

            if (
                requested_graphql_fields
                and graphql_field not in requested_graphql_fields
            ):
                continue

            candidates = _resolve_tool_name(graphql_field, mode)
            tool_name = candidates[0] if candidates else None
            entry_points = dataset.get("entry_points", [])
            preferred_entry_point = _resolve_entry_point(entry_points, mode)

            if not preferred_entry_point:
                if include_unmapped:
                    steps.append(
                        {
                            "type_name": dataset.get("type_name"),
                            "category": dataset.get("category"),
                            "graphql_field": graphql_field,
                            "tool_name": tool_name,
                            "candidate_tool_names": candidates,
                            "preferred_entry_point": None,
                            "mapped": False,
                            "source": "catalog",
                        }
                    )
                continue

            if graphql_field in seen_fields:
                continue

            arguments: Dict[str, Any] = {}
            if preferred_entry_point == "getByAddress":
                if address:
                    arguments["address"] = address
                arguments["country"] = country

            key_fields = dataset.get("key_fields", [])
            if not isinstance(key_fields, list):
                key_fields = []

            decode_plan = _resolve_decode_plan(
                type_name=dataset.get("type_name", ""), field_names=key_fields
            )

            steps.append(
                {
                    "type_name": dataset.get("type_name"),
                    "category": dataset.get("category"),
                    "graphql_field": graphql_field,
                    "tool_name": tool_name,
                    "candidate_tool_names": candidates,
                    "preferred_entry_point": preferred_entry_point,
                    "key_fields": key_fields,
                    "decode": {
                        "resolved_mappings": decode_plan.get("resolved_mappings", []),
                        "unresolved_fields": decode_plan.get("unresolved_fields", []),
                    },
                    "mapped": True,
                    "arguments": arguments,
                    "source": "catalog",
                }
            )
            seen_fields.add(graphql_field)

        query_plan = {
            "plan_version": "1.0",
            "intent": "catalog_graphql_query",
            "mode": mode,
            "category": category,
            "address": address,
            "country": country,
            "query": query,
            "routing": planner_route,
            "template": {
                "used": bool(template),
                "id": template.get("id") if isinstance(template, dict) else None,
                "intent": (
                    template.get("intent") if isinstance(template, dict) else None
                ),
                "catalog_query": template_catalog_query,
            },
            "steps": steps,
        }

        return {
            "query_plan": query_plan,
            "catalog": {
                "count": (
                    catalog_result.get("count", len(datasets))
                    if isinstance(catalog_result, dict)
                    else 0
                ),
                "source": (
                    catalog_result.get("source")
                    if isinstance(catalog_result, dict)
                    else None
                ),
            },
        }

    def execute_catalog_query_plan(
        self,
        query_plan: Dict[str, Any],
        fail_fast: bool = False,
        default_address: Optional[str] = None,
        default_country: str = "US",
    ) -> Dict[str, Any]:
        """Execute a query plan produced by build_catalog_query_plan."""
        if not isinstance(query_plan, dict):
            return {
                "error": "query_plan must be an object returned by build_catalog_query_plan"
            }

        route_meta = _execution_route(query_plan)

        address = query_plan.get("address") or default_address
        country = query_plan.get("country", default_country)
        plan_id = query_plan.get("id")
        plan_query_type = query_plan.get("queryType", "PRECISELY_ID")
        steps = query_plan.get("steps", [])

        if not isinstance(steps, list) or not steps:
            return {"error": "query_plan.steps must be a non-empty list"}

        routed_steps = _prioritize_steps(
            steps=steps,
            query=str(query_plan.get("query") or ""),
            applied_route=route_meta["applied_route"],
        )
        if not routed_steps:
            return {
                "error": "query_plan.steps produced no executable steps after route filtering"
            }

        execution_results: List[Dict[str, Any]] = []
        successful = 0
        failed = 0
        warning_steps = 0
        grouped_steps: Dict[str, Dict[str, Any]] = {}
        early_stop = False
        strict_validation = _strict_validation_enabled()

        for step in routed_steps:
            graphql_field = step.get("graphql_field")
            entry_point = step.get("preferred_entry_point")
            if not graphql_field or not entry_point:
                failed += 1
                execution_results.append(
                    {
                        "step": step,
                        "ok": False,
                        "error": "Step must include graphql_field and preferred_entry_point",
                    }
                )
                if fail_fast:
                    early_stop = True
                    break
                continue

            arguments = step.get("arguments", {})
            if not isinstance(arguments, dict):
                arguments = {}

            call_args = dict(arguments)
            if "address" not in call_args and address:
                call_args["address"] = address
            if "country" not in call_args:
                call_args["country"] = country
            if "id" not in call_args and plan_id:
                call_args["id"] = plan_id
            if "queryType" not in call_args:
                call_args["queryType"] = plan_query_type

            type_name = step.get("type_name", "")
            key_fields = step.get("key_fields", [])
            if not isinstance(key_fields, list):
                key_fields = []

            selection_fields = _build_selection_fields(type_name, key_fields)
            selected_field_names = _selection_field_names(selection_fields)
            decode_plan = _resolve_decode_plan(type_name, selected_field_names)

            if entry_point == "getById":
                if not call_args.get("id"):
                    failed += 1
                    execution_results.append(
                        {
                            "step": step,
                            "ok": False,
                            "error": "id is required for getById entry point",
                        }
                    )
                    if fail_fast:
                        early_stop = True
                        break
                    continue
                variables = {
                    "id": call_args["id"],
                    "queryType": call_args.get("queryType", "PRECISELY_ID"),
                }
            else:
                if not call_args.get("address"):
                    failed += 1
                    execution_results.append(
                        {
                            "step": step,
                            "ok": False,
                            "error": "address is required for getByAddress entry point",
                        }
                    )
                    if fail_fast:
                        early_stop = True
                        break
                    continue
                variables = {
                    "address": call_args["address"],
                    "country": call_args.get("country", country),
                }

            group_key = f"{entry_point}|{variables}"
            if group_key not in grouped_steps:
                grouped_steps[group_key] = {
                    "entry_point": entry_point,
                    "variables": variables,
                    "steps": [],
                }
            grouped_steps[group_key]["steps"].append(
                {
                    "step": step,
                    "call_args": call_args,
                    "graphql_field": graphql_field,
                    "selection_fields": selection_fields,
                    "decode_plan": decode_plan,
                }
            )

        if not early_stop:
            for group in grouped_steps.values():
                entry_point = group["entry_point"]
                variables = group["variables"]
                step_items = group["steps"]

                try:
                    gql_query = _build_combined_dataset_query(
                        entry_point=entry_point,
                        dataset_specs=step_items,
                    )
                    group_result = self.execute_graphql_query(
                        query=gql_query,
                        variables=variables,
                    )
                except Exception as e:
                    for item in step_items:
                        failed += 1
                        execution_results.append(
                            {
                                "step": item["step"],
                                "ok": False,
                                "error": str(e),
                            }
                        )
                    if fail_fast:
                        break
                    continue

                if isinstance(group_result, dict) and group_result.get("error"):
                    for item in step_items:
                        failed += 1
                        execution_results.append(
                            {
                                "step": item["step"],
                                "ok": False,
                                "error": group_result["error"],
                                "result": group_result,
                            }
                        )
                    if fail_fast:
                        break
                    continue

                root_key = "getById" if entry_point == "getById" else "getByAddress"
                root_data = (
                    group_result.get("data", {}).get(root_key, {})
                    if isinstance(group_result, dict)
                    else {}
                )

                for item in step_items:
                    field_name = item["graphql_field"]
                    step_payload = root_data.get(field_name)
                    if step_payload is None:
                        failed += 1
                        execution_results.append(
                            {
                                "step": item["step"],
                                "ok": False,
                                "error": f"Missing field '{field_name}' in GraphQL response",
                                "result": group_result,
                            }
                        )
                        if fail_fast:
                            break
                        continue

                    decode_info = _apply_decode_mappings(
                        payload=step_payload,
                        decode_plan=item.get("decode_plan", {}),
                    )

                    validation = _validate_step_payload(decode_info["payload"])
                    has_validation_errors = bool(validation["errors"])
                    has_validation_warnings = bool(validation["warnings"])

                    if has_validation_errors and strict_validation:
                        failed += 1
                        execution_results.append(
                            {
                                "step": item["step"],
                                "ok": False,
                                "arguments": item["call_args"],
                                "decode": decode_info["decode"],
                                "validation": validation,
                                "error": "Strict validation failed for payload",
                                "result": {
                                    "data": {
                                        root_key: {
                                            field_name: decode_info["payload"],
                                        }
                                    }
                                },
                            }
                        )
                        if fail_fast:
                            break
                        continue

                    if has_validation_warnings:
                        warning_steps += 1

                    successful += 1
                    execution_results.append(
                        {
                            "step": item["step"],
                            "ok": True,
                            "arguments": item["call_args"],
                            "decode": decode_info["decode"],
                            "validation": validation,
                            "result": {
                                "data": {
                                    root_key: {
                                        field_name: decode_info["payload"],
                                    }
                                }
                            },
                        }
                    )

                if fail_fast and failed > 0:
                    break

        return {
            "plan": {
                "plan_version": query_plan.get("plan_version"),
                "intent": query_plan.get("intent"),
                "mode": query_plan.get("mode"),
                "category": query_plan.get("category"),
                "address": address,
                "country": country,
                "query": query_plan.get("query"),
            },
            "summary": {
                "total_steps": len(routed_steps),
                "original_total_steps": len(steps),
                "successful_steps": successful,
                "failed_steps": failed,
                "warning_steps": warning_steps,
                "strict_validation": strict_validation,
                "route": route_meta,
            },
            "results": execution_results,
        }
