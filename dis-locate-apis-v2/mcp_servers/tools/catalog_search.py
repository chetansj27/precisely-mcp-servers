"""
Catalog Search Tools
Exposes dataset/field catalog exploration as MCP tools.
"""

from mcp.types import Tool
from mcp_servers.tools.base_tool import handle_tool_call  # noqa: F401


def get_tools() -> list[Tool]:
    return [
        Tool(
            name="build_catalog_query_plan",
            description=(
                "Build a generic catalog-driven query plan for GraphQL-backed tools. "
                "This tool discovers datasets from the catalog and maps them to executable tool calls."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Natural-language dataset query for catalog discovery.",
                    },
                    "category": {
                        "type": "string",
                        "description": "Optional dataset category filter.",
                        "enum": [
                            "core",
                            "property",
                            "risk",
                            "demographics",
                            "neighborhood",
                            "education",
                            "datalink",
                            "utility",
                            "poi",
                        ],
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Maximum catalog dataset candidates to inspect (1-20, default 10).",
                        "default": 10,
                        "minimum": 1,
                        "maximum": 20,
                    },
                    "mode": {
                        "type": "string",
                        "description": "Planning mode: by_address, by_id, or custom.",
                        "enum": ["by_address", "by_id", "custom"],
                        "default": "by_address",
                    },
                    "address": {
                        "type": "string",
                        "description": "Optional address used to prefill by_address tool arguments.",
                    },
                    "country": {
                        "type": "string",
                        "description": "Country code used with address-prefilled steps.",
                        "default": "US",
                    },
                    "include_unmapped": {
                        "type": "boolean",
                        "description": "Include catalog hits that could not be mapped to a tool.",
                        "default": False,
                    },
                },
                "required": ["query"],
            },
        ),
        Tool(
            name="execute_catalog_query_plan",
            description=(
                "Execute a query_plan returned by build_catalog_query_plan. "
                "Runs each mapped tool step and returns consolidated success/failure results."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "query_plan": {
                        "type": "object",
                        "description": "Execution plan object returned by build_catalog_query_plan.",
                    },
                    "fail_fast": {
                        "type": "boolean",
                        "description": "Stop execution on first failed step.",
                        "default": False,
                    },
                    "default_address": {
                        "type": "string",
                        "description": "Optional fallback address used when a step does not provide one.",
                    },
                    "default_country": {
                        "type": "string",
                        "description": "Fallback country for steps when country is not provided.",
                        "default": "US",
                    },
                },
                "required": ["query_plan"],
            },
        ),
        Tool(
            name="search_catalog",
            description=(
                "Search dataset-level catalog entries to find relevant datasets, categories, "
                "entry points, and join paths before building GraphQL queries."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Natural language dataset search query.",
                    },
                    "category": {
                        "type": "string",
                        "description": "Optional category filter.",
                        "enum": [
                            "core",
                            "property",
                            "risk",
                            "demographics",
                            "neighborhood",
                            "education",
                            "datalink",
                            "utility",
                            "poi",
                        ],
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Maximum number of results (1-20, default 5).",
                        "default": 5,
                        "minimum": 1,
                        "maximum": 20,
                    },
                },
                "required": ["query"],
            },
        ),
        Tool(
            name="search_catalog_fields",
            description=(
                "Search field-level catalog entries to map user concepts to exact GraphQL fields."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Natural language field search query.",
                    },
                    "type_name": {
                        "type": "string",
                        "description": "Optional GraphQL type name filter.",
                    },
                    "key_only": {
                        "type": "boolean",
                        "description": "When true, return only key fields.",
                        "default": False,
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Maximum number of field results (1-30, default 10).",
                        "default": 10,
                        "minimum": 1,
                        "maximum": 30,
                    },
                },
                "required": ["query"],
            },
        ),
        Tool(
            name="assess_catalog_coverage",
            description=(
                "Assess whether the Precisely catalog can answer a natural-language use case. "
                "Splits the request into concepts, matches each against catalog datasets and "
                "fields, and returns an answerable / partial / not_answerable verdict with a "
                "confidence score. Call this before telling a customer their use case is "
                "covered — it is the guardrail against confidently asserting coverage that "
                "doesn't actually exist in the catalog."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Natural language use case to check coverage for.",
                    },
                    "category": {
                        "type": "string",
                        "description": "Optional category filter.",
                        "enum": [
                            "core",
                            "property",
                            "risk",
                            "demographics",
                            "neighborhood",
                            "education",
                            "datalink",
                            "utility",
                            "poi",
                        ],
                    },
                    "dataset_limit": {
                        "type": "integer",
                        "description": "Max dataset candidates inspected per concept (1-10, default 3).",
                        "default": 3,
                        "minimum": 1,
                        "maximum": 10,
                    },
                    "field_limit": {
                        "type": "integer",
                        "description": "Max field candidates inspected per concept (1-10, default 3).",
                        "default": 3,
                        "minimum": 1,
                        "maximum": 10,
                    },
                },
                "required": ["query"],
            },
        ),
        Tool(
            name="get_catalog_types",
            description=(
                "List all ingested schema types with field counts to inspect catalog coverage."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "include_nested": {
                        "type": "boolean",
                        "description": "Include expanded nested path fields (contains dots).",
                        "default": True,
                    },
                    "include_deprecated": {
                        "type": "boolean",
                        "description": "Include deprecated fields in counts.",
                        "default": False,
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Maximum number of types to return (1-500, default 100).",
                        "default": 100,
                        "minimum": 1,
                        "maximum": 500,
                    },
                },
            },
        ),
        Tool(
            name="get_catalog_type_fields",
            description=(
                "Get all fields for a specific GraphQL type, including optional nested paths."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "type_name": {
                        "type": "string",
                        "description": "GraphQL type name, e.g. PlaceIQMetrics.",
                    },
                    "key_only": {
                        "type": "boolean",
                        "description": "Return only key fields.",
                        "default": False,
                    },
                    "include_nested": {
                        "type": "boolean",
                        "description": "Include expanded nested path fields.",
                        "default": True,
                    },
                    "include_deprecated": {
                        "type": "boolean",
                        "description": "Include deprecated fields.",
                        "default": False,
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Maximum number of fields (1-1000, default 200).",
                        "default": 200,
                        "minimum": 1,
                        "maximum": 1000,
                    },
                },
                "required": ["type_name"],
            },
        ),
        Tool(
            name="get_catalog_field",
            description=(
                "Get exact metadata for a specific field path under a type, e.g. "
                "PlaceIQMetrics.hourlyVisitation.morning."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "type_name": {
                        "type": "string",
                        "description": "GraphQL type name.",
                    },
                    "field_name": {
                        "type": "string",
                        "description": "Exact field name or nested field path.",
                    },
                },
                "required": ["type_name", "field_name"],
            },
        ),
        Tool(
            name="get_catalog_decode_mappings",
            description=(
                "Get decode mappings for encoded fields under a specific GraphQL type. "
                "Use this to inspect which fields have deterministic code-to-label mappings."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "type_name": {
                        "type": "string",
                        "description": "GraphQL type name.",
                    },
                    "field_names": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional exact field names to filter mappings.",
                    },
                },
                "required": ["type_name"],
            },
        ),
        Tool(
            name="get_catalog_decode_mapping",
            description=(
                "Get decode mapping metadata for one exact encoded field under a GraphQL type."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "type_name": {
                        "type": "string",
                        "description": "GraphQL type name.",
                    },
                    "field_name": {
                        "type": "string",
                        "description": "Exact encoded field name.",
                    },
                },
                "required": ["type_name", "field_name"],
            },
        ),
        Tool(
            name="get_catalog_stats",
            description=(
                "Get catalog ingestion and coverage statistics (total fields/types, nested, deprecated, top types)."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "include_nested": {
                        "type": "boolean",
                        "description": "Include nested path fields in top type calculations.",
                        "default": True,
                    },
                    "include_deprecated": {
                        "type": "boolean",
                        "description": "Include deprecated fields in top type calculations.",
                        "default": True,
                    },
                    "top_types_limit": {
                        "type": "integer",
                        "description": "How many top types to include (1-50, default 10).",
                        "default": 10,
                        "minimum": 1,
                        "maximum": 50,
                    },
                },
            },
        ),
    ]
