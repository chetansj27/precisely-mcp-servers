"""
Output schemas for catalog MCP tools.
Each schema describes the JSON structure returned by the tool on success.
Used as `outputSchema` on Tool definitions per MCP spec 2025-11-25.
"""

# ============================================================
# Catalog (9 tools)
# ============================================================

SEARCH_CATALOG = {
    "type": "object",
    "properties": {
        "results": {"type": "array", "items": {"type": "object"}},
        "count": {"type": "integer"},
        "source": {
            "type": "string",
            "description": "Data source used (postgres or memory).",
        },
        "retrieval_mode": {
            "type": "string",
            "description": "Retrieval strategy used: fts, semantic, hybrid, catalog_scan, none.",
        },
    },
    "required": ["results", "count", "source"],
}

SEARCH_CATALOG_FIELDS = {
    "type": "object",
    "properties": {
        "results": {"type": "array", "items": {"type": "object"}},
        "count": {"type": "integer"},
        "source": {
            "type": "string",
            "description": "Data source used (postgres or memory).",
        },
        "retrieval_mode": {
            "type": "string",
            "description": "Retrieval strategy used: fts, semantic, hybrid, none.",
        },
    },
    "required": ["results", "count", "source"],
}

ASSESS_CATALOG_COVERAGE = {
    "type": "object",
    "properties": {
        "query": {"type": "string"},
        "intent": {"type": "object"},
        "verdict": {
            "type": "string",
            "enum": ["answerable", "partial", "not_answerable", "unknown"],
        },
        "confidence": {
            "type": "number",
            "description": "Weakest-concept confidence score (0-1).",
        },
        "concepts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "concept": {"type": "string"},
                    "status": {
                        "type": "string",
                        "enum": ["covered", "partial", "uncovered"],
                    },
                    "confidence": {"type": "number"},
                    "matched_datasets": {"type": "array", "items": {"type": "object"}},
                    "matched_fields": {"type": "array", "items": {"type": "object"}},
                },
            },
        },
        "statement": {
            "type": "string",
            "description": "Human-readable summary of what is and isn't covered.",
        },
        "policy": {
            "type": "object",
            "properties": {
                "decision": {
                    "type": "string",
                    "enum": [
                        "auto_answer",
                        "partial_with_warning",
                        "human_review_required",
                    ],
                },
                "requires_human_review": {"type": "boolean"},
                "reason": {"type": "string"},
                "thresholds": {"type": "object"},
            },
        },
        "source": {"type": "string"},
    },
    "required": ["verdict", "confidence", "concepts", "statement", "policy"],
}

GET_CATALOG_TYPES = {
    "type": "object",
    "properties": {
        "results": {"type": "array", "items": {"type": "object"}},
        "count": {"type": "integer"},
        "source": {"type": "string"},
    },
    "required": ["results", "count", "source"],
}

GET_CATALOG_TYPE_FIELDS = {
    "type": "object",
    "properties": {
        "type_name": {"type": "string"},
        "results": {"type": "array", "items": {"type": "object"}},
        "count": {"type": "integer"},
        "source": {"type": "string"},
    },
    "required": ["type_name", "results", "count", "source"],
}

GET_CATALOG_FIELD = {
    "type": "object",
    "properties": {
        "result": {"type": "object"},
        "source": {"type": "string"},
        "error": {"type": "string"},
        "type_name": {"type": "string"},
        "field_name": {"type": "string"},
    },
}

GET_CATALOG_DECODE_MAPPINGS = {
    "type": "object",
    "properties": {
        "type_name": {"type": "string"},
        "field_names": {"type": "array", "items": {"type": "string"}},
        "results": {"type": "array", "items": {"type": "object"}},
        "count": {"type": "integer"},
        "source": {"type": "string"},
    },
    "required": ["type_name", "results", "count", "source"],
}

GET_CATALOG_DECODE_MAPPING = {
    "type": "object",
    "properties": {
        "result": {"type": "object"},
        "source": {"type": "string"},
        "error": {"type": "string"},
        "type_name": {"type": "string"},
        "field_name": {"type": "string"},
    },
}

GET_CATALOG_STATS = {
    "type": "object",
    "properties": {
        "stats": {"type": "object"},
        "top_types": {"type": "array", "items": {"type": "object"}},
        "source": {"type": "string"},
    },
    "required": ["stats", "top_types", "source"],
}

BUILD_CATALOG_QUERY_PLAN = {
    "type": "object",
    "properties": {
        "query_plan": {
            "type": "object",
            "description": "Execution plan with steps to run against the Precisely data graph.",
            "properties": {
                "plan_version": {"type": "string"},
                "intent": {"type": "string"},
                "mode": {"type": "string"},
                "query": {"type": "string"},
                "routing": {"type": "object"},
                "template": {"type": "object"},
                "steps": {"type": "array", "items": {"type": "object"}},
            },
        },
        "catalog": {
            "type": "object",
            "properties": {
                "count": {"type": "integer"},
                "source": {"type": "string"},
            },
        },
    },
    "required": ["query_plan"],
}

EXECUTE_CATALOG_QUERY_PLAN = {
    "type": "object",
    "properties": {
        "plan": {"type": "object"},
        "results": {
            "type": "array",
            "description": "Per-step execution results.",
            "items": {
                "type": "object",
                "properties": {
                    "step": {"type": "object"},
                    "ok": {"type": "boolean"},
                    "result": {"type": "object"},
                    "decode": {"type": "object"},
                    "validation": {"type": "object"},
                    "error": {"type": "string"},
                },
            },
        },
        "summary": {
            "type": "object",
            "properties": {
                "total_steps": {"type": "integer"},
                "original_total_steps": {"type": "integer"},
                "successful_steps": {"type": "integer"},
                "failed_steps": {"type": "integer"},
                "warning_steps": {"type": "integer"},
                "strict_validation": {"type": "boolean"},
                "route": {"type": "object"},
            },
        },
    },
    "required": ["plan", "results", "summary"],
}

# ============================================================
# Tool name → outputSchema mapping
# ============================================================

TOOL_OUTPUT_SCHEMAS = {
    "search_catalog": SEARCH_CATALOG,
    "search_catalog_fields": SEARCH_CATALOG_FIELDS,
    "assess_catalog_coverage": ASSESS_CATALOG_COVERAGE,
    "get_catalog_types": GET_CATALOG_TYPES,
    "get_catalog_type_fields": GET_CATALOG_TYPE_FIELDS,
    "get_catalog_field": GET_CATALOG_FIELD,
    "get_catalog_decode_mappings": GET_CATALOG_DECODE_MAPPINGS,
    "get_catalog_decode_mapping": GET_CATALOG_DECODE_MAPPING,
    "get_catalog_stats": GET_CATALOG_STATS,
    "build_catalog_query_plan": BUILD_CATALOG_QUERY_PLAN,
    "execute_catalog_query_plan": EXECUTE_CATALOG_QUERY_PLAN,
}
