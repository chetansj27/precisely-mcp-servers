"""Catalog query templates for plan reuse.

Templates are lightweight intent signatures that map common requests to known
GraphQL dataset fields. The planner can reuse these before generic discovery.
"""

from typing import Any, Dict, List, Optional

QUERY_TEMPLATES: List[Dict[str, Any]] = [
    {
        "id": "flood_risk_by_address",
        "intent": "flood_risk",
        "mode": "by_address",
        "category": "risk",
        "catalog_query": "flood risk",
        "keywords": ["flood", "fema", "flood zone"],
        "graphql_fields": ["floodRisk"],
    },
    {
        "id": "wildfire_risk_by_address",
        "intent": "wildfire_risk",
        "mode": "by_address",
        "category": "risk",
        "catalog_query": "wildfire risk",
        "keywords": ["wildfire", "fire risk", "burn probability"],
        "graphql_fields": ["wildfireRisk"],
    },
    {
        "id": "property_attributes_by_address",
        "intent": "property_attributes",
        "mode": "by_address",
        "category": "property",
        "catalog_query": "property attributes",
        "keywords": ["property", "owner", "bedroom", "assessment"],
        "graphql_fields": ["propertyAttributes"],
    },
    {
        "id": "historical_sales_by_address",
        "intent": "historical_sales",
        "mode": "by_address",
        "category": "property",
        "catalog_query": "historical sales",
        "keywords": ["sales history", "deed", "mortgage", "transaction"],
        "graphql_fields": ["historicalSales"],
    },
]


def match_query_template(
    query: str,
    mode: str,
    category: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Return best matching template for a query, or None."""
    q = (query or "").lower()
    best: Optional[Dict[str, Any]] = None
    best_score = 0

    for template in QUERY_TEMPLATES:
        template_mode = template.get("mode")
        template_category = template.get("category")
        if template_mode and template_mode != mode:
            continue
        if category and template_category and category != template_category:
            continue

        keywords = template.get("keywords", [])
        score = sum(1 for kw in keywords if kw.lower() in q)
        if score > best_score:
            best = template
            best_score = score

    return best if best_score > 0 else None
