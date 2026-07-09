"""Generic GraphQL API execution."""

import json
import logging
from typing import Any, Dict

logger = logging.getLogger(__name__)


class GraphQLAdvancedMixin:
    def execute_graphql_query(
        self,
        query: str,
        variables: Dict[str, Any] | None = None,
        operation_name: str | None = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Execute an arbitrary GraphQL query against the Precisely data graph."""
        try:
            url = f"{self.base_url}/data-graph/graphql"
            json_data: Dict[str, Any] = {"query": query}
            if variables is not None:
                json_data["variables"] = variables
            if operation_name:
                json_data["operationName"] = operation_name

            logger.debug(
                f"[execute_graphql_query] Request payload: {json.dumps(json_data, indent=2)}"
            )
            response = self.session.post(url, json=json_data)
            logger.debug(f"[execute_graphql_query] Raw response: {response.text}")
            response.raise_for_status()
            return self._validate_graphql_response(
                response.json(), "execute_graphql_query"
            )
        except Exception as e:
            logger.error(f"Generic GraphQL execution error: {e}")
            return self._build_error("Generic GraphQL execution", e)
