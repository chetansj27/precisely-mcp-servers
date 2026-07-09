"""
Test Suite for Precisely MCP Catalog Server.
Tests catalog search, field lookup, type listing, stats, and query plan tools.
"""

import os
import sys
import json
import logging
from datetime import datetime
from typing import Dict, List, Any, Optional
from dataclasses import dataclass, asdict
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from dotenv import load_dotenv

    load_dotenv(override=True)
except ImportError:
    pass

from precisely_api_core import PreciselyAPI
from catalog.eval_harness import run_eval, EVAL_CASES

# Configure logging
log_dir = Path("test_logs")
log_dir.mkdir(exist_ok=True)
timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
log_file = log_dir / f"catalog_test_{timestamp}.log"

logger = logging.getLogger("catalog_test")
logger.setLevel(logging.DEBUG)

fh = logging.FileHandler(log_file, encoding="utf-8")
fh.setLevel(logging.DEBUG)
fh.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s"))
logger.addHandler(fh)

ch = logging.StreamHandler(sys.stdout)
ch.setLevel(logging.INFO)
ch.setFormatter(logging.Formatter("%(message)s"))
logger.addHandler(ch)


@dataclass
class TestResult:
    test_name: str
    method_name: str
    status: str  # PASSED, FAILED, SKIPPED
    duration_ms: float
    error: Optional[str] = None
    response_summary: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class CatalogTestSuite:
    def __init__(self):
        self.api: Optional[PreciselyAPI] = None
        self.results: List[TestResult] = []

    def _run(self, test_name: str, method_name: str, fn) -> TestResult:
        import time

        start = time.time()
        try:
            result = fn()
            elapsed = (time.time() - start) * 1000
            if isinstance(result, dict) and result.get("error"):
                tr = TestResult(
                    test_name,
                    method_name,
                    "FAILED",
                    elapsed,
                    error=str(result["error"]),
                )
            else:
                summary = None
                if isinstance(result, dict):
                    count = result.get("count") or result.get("stats") or ""
                    summary = f"count={count}" if count else json.dumps(result)[:120]
                tr = TestResult(
                    test_name, method_name, "PASSED", elapsed, response_summary=summary
                )
        except Exception as e:
            elapsed = (time.time() - start) * 1000
            tr = TestResult(test_name, method_name, "FAILED", elapsed, error=str(e))
        self.results.append(tr)
        icon = "[PASS]" if tr.status == "PASSED" else "[FAIL]"
        detail = tr.response_summary or tr.error or ""
        logger.info(f"  {icon} {test_name} ({elapsed:.0f}ms) {detail}")
        return tr

    def setup(self) -> bool:
        logger.info("=" * 70)
        logger.info("Catalog MCP Test Suite".center(70))
        logger.info("=" * 70)
        api_key = os.getenv("PRECISELY_API_KEY") or os.getenv("API_KEY")
        api_secret = os.getenv("PRECISELY_API_SECRET") or os.getenv("API_SECRET")
        if not api_key or not api_secret:
            logger.error(
                "[FAIL] Missing PRECISELY_API_KEY / PRECISELY_API_SECRET in environment"
            )
            return False
        try:
            self.api = PreciselyAPI(api_key, api_secret)
            logger.info("[PASS] API initialised")
            return True
        except Exception as e:
            logger.error(f"[FAIL] API init error: {e}")
            return False

    def test_catalog_methods_present(self):
        logger.info("\n--- Method presence check ---")
        expected = [
            "search_catalog",
            "search_catalog_fields",
            "assess_catalog_coverage",
            "get_catalog_types",
            "get_catalog_type_fields",
            "get_catalog_field",
            "get_catalog_decode_mappings",
            "get_catalog_decode_mapping",
            "get_catalog_stats",
            "build_catalog_query_plan",
            "execute_catalog_query_plan",
            "execute_graphql_query",
        ]
        missing = [m for m in expected if not hasattr(self.api, m)]
        if missing:
            logger.warning(f"  [WARN] Missing methods: {missing}")
        else:
            logger.info(f"  [PASS] All {len(expected)} catalog methods present")

    def test_search_catalog(self):
        logger.info("\n--- search_catalog ---")
        self._run(
            "flood risk query",
            "search_catalog",
            lambda: self.api.search_catalog(query="flood risk", limit=5),
        )
        self._run(
            "property owner query",
            "search_catalog",
            lambda: self.api.search_catalog(query="property owner", limit=3),
        )
        self._run(
            "demographics filter",
            "search_catalog",
            lambda: self.api.search_catalog(
                query="demographics", category="demographics", limit=3
            ),
        )

    def test_search_catalog_fields(self):
        logger.info("\n--- search_catalog_fields ---")
        self._run(
            "bedrooms field",
            "search_catalog_fields",
            lambda: self.api.search_catalog_fields(query="bedrooms", limit=5),
        )
        self._run(
            "flood depth key_only",
            "search_catalog_fields",
            lambda: self.api.search_catalog_fields(
                query="flood depth", key_only=True, limit=5
            ),
        )
        self._run(
            "type_name filter",
            "search_catalog_fields",
            lambda: self.api.search_catalog_fields(
                query="risk", type_name="FloodRisk", limit=5
            ),
        )

    def test_assess_catalog_coverage(self):
        logger.info("\n--- assess_catalog_coverage ---")
        self._run(
            "flood risk (answerable)",
            "assess_catalog_coverage",
            lambda: self.api.assess_catalog_coverage(query="flood risk"),
        )
        self._run(
            "flood risk and property owner (compound)",
            "assess_catalog_coverage",
            lambda: self.api.assess_catalog_coverage(
                query="flood risk and property owner"
            ),
        )
        self._run(
            "nonsense use case (low confidence)",
            "assess_catalog_coverage",
            lambda: self.api.assess_catalog_coverage(
                query="astrology compatibility forecast"
            ),
        )

    def test_get_catalog_types(self):
        logger.info("\n--- get_catalog_types ---")
        self._run(
            "all types",
            "get_catalog_types",
            lambda: self.api.get_catalog_types(limit=20),
        )
        self._run(
            "exclude nested",
            "get_catalog_types",
            lambda: self.api.get_catalog_types(include_nested=False, limit=20),
        )

    def test_get_catalog_type_fields(self):
        logger.info("\n--- get_catalog_type_fields ---")
        self._run(
            "FloodRisk fields",
            "get_catalog_type_fields",
            lambda: self.api.get_catalog_type_fields(type_name="FloodRisk", limit=30),
        )
        self._run(
            "Address key fields",
            "get_catalog_type_fields",
            lambda: self.api.get_catalog_type_fields(
                type_name="Address", key_only=True, limit=10
            ),
        )

    def test_get_catalog_field(self):
        logger.info("\n--- get_catalog_field ---")
        self._run(
            "floodZone field",
            "get_catalog_field",
            lambda: self.api.get_catalog_field(
                type_name="FloodRisk", field_name="floodZone"
            ),
        )

    def test_get_catalog_decode_mappings(self):
        logger.info("\n--- get_catalog_decode_mappings ---")
        self._run(
            "property attribute decode mappings",
            "get_catalog_decode_mappings",
            lambda: self.api.get_catalog_decode_mappings(
                type_name="PropertyAttribute",
                field_names=["standardizedLandUseCode", "saleCode"],
            ),
        )

    def test_get_catalog_decode_mapping(self):
        logger.info("\n--- get_catalog_decode_mapping ---")
        self._run(
            "replacement cost confidence decode mapping",
            "get_catalog_decode_mapping",
            lambda: self.api.get_catalog_decode_mapping(
                type_name="ReplacementCost",
                field_name="replacementCostConfidenceCode",
            ),
        )

    def test_get_catalog_stats(self):
        logger.info("\n--- get_catalog_stats ---")
        self._run(
            "catalog stats", "get_catalog_stats", lambda: self.api.get_catalog_stats()
        )

    def test_build_catalog_query_plan(self):
        logger.info("\n--- build_catalog_query_plan ---")
        self._run(
            "flood plan by_address",
            "build_catalog_query_plan",
            lambda: self.api.build_catalog_query_plan(
                query="flood risk",
                mode="by_address",
                address="1600 Pennsylvania Ave NW, Washington DC",
                country="US",
                limit=5,
            ),
        )
        self._run(
            "property plan by_id",
            "build_catalog_query_plan",
            lambda: self.api.build_catalog_query_plan(
                query="property attributes",
                mode="by_id",
                limit=5,
            ),
        )
        self._run(
            "template reuse flood plan",
            "build_catalog_query_plan",
            lambda: self.api.build_catalog_query_plan(
                query="flood zone and FEMA risk",
                mode="by_address",
                address="1600 Pennsylvania Ave NW, Washington DC",
                country="US",
                limit=5,
            ),
        )

    def test_eval_guardrail_cases(self):
        logger.info("\n--- eval guardrail cases ---")
        eval_cases = [
            ("answerable", "flood risk"),
            ("partial", "flood risk and astrological compatibility"),
            ("not_answerable", "astrology compatibility forecast"),
        ]
        false_positive = 0
        for expected, query in eval_cases:
            result = self.api.assess_catalog_coverage(query=query)
            if isinstance(result, dict) and not result.get("error"):
                verdict = result.get("verdict")
                decision = (result.get("policy") or {}).get("decision") or ""
                logger.info(
                    "  [EVAL] query=%r expected=%s got=%s decision=%s",
                    query,
                    expected,
                    verdict,
                    decision,
                )
                if expected == "not_answerable" and verdict == "answerable":
                    false_positive += 1
            else:
                logger.warning("  [EVAL] Could not score query=%r", query)
        logger.info("  [EVAL] false_positive_not_answerable=%d", false_positive)

    def test_eval_harness_metrics(self):
        logger.info("\n--- eval harness metrics ---")
        report = run_eval(EVAL_CASES)
        summary = report.get("summary", {}) if isinstance(report, dict) else {}
        logger.info(
            "  [EVAL] accuracy=%s fp_not_answerable=%s fp_rate=%s",
            summary.get("verdict_accuracy"),
            summary.get("false_positive_not_answerable"),
            summary.get("false_positive_rate_not_answerable"),
        )

    def test_execute_catalog_query_plan(self):
        logger.info("\n--- execute_catalog_query_plan ---")
        plan_result = self.api.build_catalog_query_plan(
            query="flood risk",
            mode="by_address",
            address="1600 Pennsylvania Ave NW, Washington DC",
            country="US",
            limit=3,
        )
        if isinstance(plan_result, dict) and plan_result.get("query_plan"):
            self._run(
                "execute flood plan",
                "execute_catalog_query_plan",
                lambda: self.api.execute_catalog_query_plan(
                    query_plan=plan_result["query_plan"],
                    fail_fast=False,
                ),
            )
        else:
            logger.warning("  [SKIP] Could not obtain a query plan to execute")

    def print_summary(self):
        logger.info("\n" + "=" * 70)
        logger.info("SUMMARY".center(70))
        logger.info("=" * 70)
        passed = sum(1 for r in self.results if r.status == "PASSED")
        failed = sum(1 for r in self.results if r.status == "FAILED")
        total = len(self.results)
        logger.info(f"  Passed: {passed}/{total}")
        if failed:
            logger.info(f"  Failed: {failed}/{total}")
            for r in self.results:
                if r.status == "FAILED":
                    logger.info(f"    - {r.test_name}: {r.error}")
        logger.info(f"\nLog written to: {log_file}")
        return failed == 0


def main():
    suite = CatalogTestSuite()
    if not suite.setup():
        sys.exit(1)

    suite.test_catalog_methods_present()
    suite.test_search_catalog()
    suite.test_search_catalog_fields()
    suite.test_assess_catalog_coverage()
    suite.test_get_catalog_types()
    suite.test_get_catalog_type_fields()
    suite.test_get_catalog_field()
    suite.test_get_catalog_decode_mappings()
    suite.test_get_catalog_decode_mapping()
    suite.test_get_catalog_stats()
    suite.test_build_catalog_query_plan()
    suite.test_eval_guardrail_cases()
    suite.test_eval_harness_metrics()
    suite.test_execute_catalog_query_plan()

    ok = suite.print_summary()
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
