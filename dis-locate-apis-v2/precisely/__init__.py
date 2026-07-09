"""
Precisely API package.

PreciselyAPI is composed from:

    precisely/client.py           — BaseClient: session, auth, shared helpers
    precisely/graphql_advanced.py — GraphQLAdvancedMixin (execute_graphql_query)
    precisely/catalog.py          — CatalogMixin (catalog search, query planning + execution)
"""

from .client import BaseClient
from .graphql_advanced import GraphQLAdvancedMixin
from .catalog import CatalogMixin


class PreciselyAPI(
    GraphQLAdvancedMixin,
    CatalogMixin,
    BaseClient,
):
    """Precisely API client — catalog search and GraphQL query execution."""


__all__ = ["PreciselyAPI"]
