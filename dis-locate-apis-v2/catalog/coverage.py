"""
Coverage assessment: judges whether the catalog can answer a natural-language
use case, instead of just returning ranked search hits.

A use case is split into concepts (its distinct asks). Each concept is matched
against the dataset and field catalogs and scored by how much of its wording
is actually grounded in a catalog description/synonym/use-case — not just
whether Postgres FTS returned a row. The overall verdict is bottlenecked by
the weakest concept, so a strong match on one part of a compound request
can't paper over a part that has no catalog support.
"""

import re
import os
from typing import Any, Dict, List, Optional

_STOPWORDS = {
    "a",
    "an",
    "the",
    "of",
    "for",
    "and",
    "or",
    "to",
    "in",
    "on",
    "at",
    "is",
    "are",
    "with",
    "by",
    "this",
    "that",
    "get",
    "find",
    "give",
    "me",
    "show",
    "what",
    "whats",
    "i",
    "want",
    "need",
    "please",
    "can",
    "you",
    "us",
}

_SPLIT_RE = re.compile(r",|;|&|\band\b|\bplus\b|\bas well as\b", re.IGNORECASE)
_WORD_RE = re.compile(r"[a-z0-9]+")

_COVERED_THRESHOLD = 0.75


def _float_env(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return max(0.0, min(1.0, value))


_AUTO_ANSWER_THRESHOLD = _float_env("CATALOG_AUTO_ANSWER_CONFIDENCE", 0.8)
_HUMAN_REVIEW_THRESHOLD = _float_env("CATALOG_HUMAN_REVIEW_CONFIDENCE", 0.45)


def _extract_intent(query: str) -> Dict[str, Any]:
    """Extract a lightweight structured intent from natural language."""
    text = (query or "").strip()
    lower = text.lower()
    tokens = _tokenize(text)

    entity_keywords = {
        "address": ["address", "location", "zip", "postal"],
        "property": ["property", "parcel", "building", "home", "house"],
        "place": ["place", "poi", "business", "store", "restaurant"],
        "risk": ["risk", "flood", "wildfire", "earthquake", "coastal", "crime"],
        "demographics": ["demographic", "population", "income", "psyte"],
        "sales": ["sale", "sales", "transaction", "mortgage", "deed"],
    }
    metric_keywords = {
        "ownership": ["owner", "ownership", "assessee"],
        "valuation": ["value", "valuation", "assessed", "market", "price", "cost"],
        "classification": ["code", "category", "classification", "type", "segment"],
        "distance": ["distance", "nearest", "proximity"],
        "count": ["count", "number", "total"],
    }

    entities = [
        entity
        for entity, words in entity_keywords.items()
        if any(w in lower for w in words)
    ]
    metrics = [
        metric
        for metric, words in metric_keywords.items()
        if any(w in lower for w in words)
    ]

    filters = []
    for pattern in (r"\bwith\s+([^,;]+)", r"\bwhere\s+([^,;]+)", r"\bfor\s+([^,;]+)"):
        for match in re.finditer(pattern, lower):
            fragment = match.group(1).strip()
            if fragment and fragment not in filters:
                filters.append(fragment)

    timeframe = []
    for pattern in (
        r"\blast\s+\d+\s+(?:day|days|month|months|year|years)\b",
        r"\bafter\s+\d{4}-\d{2}-\d{2}\b",
        r"\bbefore\s+\d{4}-\d{2}-\d{2}\b",
        r"\b\d{4}\b",
    ):
        for match in re.finditer(pattern, lower):
            value = match.group(0).strip()
            if value not in timeframe:
                timeframe.append(value)

    geography = []
    for pattern in (
        r"\b\d{5}(?:-\d{4})?\b",  # postal code
        r"\busa\b|\bus\b|\bunited states\b",
    ):
        for match in re.finditer(pattern, lower):
            geo = match.group(0).strip()
            if geo not in geography:
                geography.append(geo)

    return {
        "raw_query": text,
        "concepts": _split_concepts(text),
        "entities": entities,
        "metrics": metrics,
        "filters": filters,
        "timeframe": timeframe,
        "geography": geography,
        "tokens": tokens,
    }


def _coverage_policy(verdict: str, confidence: float) -> Dict[str, Any]:
    """Decide whether to auto-answer, warn, or escalate to human review."""
    thresholds = {
        "auto_answer": _AUTO_ANSWER_THRESHOLD,
        "human_review": _HUMAN_REVIEW_THRESHOLD,
    }

    if verdict == "answerable" and confidence >= _AUTO_ANSWER_THRESHOLD:
        return {
            "decision": "auto_answer",
            "requires_human_review": False,
            "reason": "Answerable with confidence above auto-answer threshold.",
            "thresholds": thresholds,
        }

    if confidence < _HUMAN_REVIEW_THRESHOLD:
        return {
            "decision": "human_review_required",
            "requires_human_review": True,
            "reason": "Confidence below human-review threshold.",
            "thresholds": thresholds,
        }

    return {
        "decision": "partial_with_warning",
        "requires_human_review": verdict != "answerable",
        "reason": "Coverage is not fully confident for automatic finalization.",
        "thresholds": thresholds,
    }


def _tokenize(text: str) -> List[str]:
    words = _WORD_RE.findall((text or "").lower())
    return [w for w in words if w not in _STOPWORDS and len(w) > 1]


def _split_concepts(query: str) -> List[str]:
    parts = [p.strip() for p in _SPLIT_RE.split(query or "") if p.strip()]
    seen = set()
    concepts = []
    for p in parts:
        key = p.lower()
        if key in seen:
            continue
        seen.add(key)
        concepts.append(p)
    return concepts or ([query.strip()] if query and query.strip() else [])


def _dataset_text(row: Dict[str, Any]) -> str:
    return " ".join(
        [
            str(row.get("type_name") or ""),
            str(row.get("description") or ""),
            str(row.get("category") or ""),
            " ".join(row.get("synonyms") or []),
            " ".join(row.get("use_cases") or []),
        ]
    )


def _field_text(row: Dict[str, Any]) -> str:
    return " ".join(
        [
            str(row.get("type_name") or ""),
            str(row.get("field_name") or ""),
            str(row.get("description") or ""),
            " ".join(row.get("synonyms") or []),
        ]
    )


def _overlap_ratio(tokens: List[str], text: str) -> float:
    if not tokens:
        return 0.0
    text_tokens = set(_tokenize(text))
    matched = sum(1 for t in tokens if t in text_tokens)
    return matched / len(tokens)


def _best_matches(
    rows: List[Dict[str, Any]],
    tokens: List[str],
    text_fn,
) -> List[Dict[str, Any]]:
    scored = []
    for row in rows:
        ratio = _overlap_ratio(tokens, text_fn(row))
        if ratio > 0:
            scored.append((ratio, row))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [row for _, row in scored]


def assess_concept(
    concept: str,
    category: Optional[str] = None,
    dataset_limit: int = 3,
    field_limit: int = 3,
) -> Dict[str, Any]:
    """Match one concept against the catalog and classify how well it's covered."""
    from catalog.search import search_pg, search_fields_pg

    tokens = _tokenize(concept)
    if not tokens:
        return {
            "concept": concept,
            "status": "uncovered",
            "confidence": 0.0,
            "matched_datasets": [],
            "matched_fields": [],
        }

    dataset_rows = search_pg(query=concept, category=category, limit=dataset_limit)
    field_rows = search_fields_pg(query=concept, limit=field_limit)

    matched_datasets = _best_matches(dataset_rows, tokens, _dataset_text)
    matched_fields = _best_matches(field_rows, tokens, _field_text)

    best_ratio = 0.0
    if matched_datasets:
        best_ratio = max(
            best_ratio, _overlap_ratio(tokens, _dataset_text(matched_datasets[0]))
        )
    if matched_fields:
        best_ratio = max(
            best_ratio, _overlap_ratio(tokens, _field_text(matched_fields[0]))
        )

    if not matched_datasets and not matched_fields:
        status = "uncovered"
    elif best_ratio >= _COVERED_THRESHOLD:
        status = "covered"
    else:
        status = "partial"

    return {
        "concept": concept,
        "status": status,
        "confidence": round(best_ratio, 2),
        "matched_datasets": [
            {
                "type_name": r.get("type_name"),
                "category": r.get("category"),
                "graphql_field": r.get("graphql_field"),
            }
            for r in matched_datasets[:dataset_limit]
        ],
        "matched_fields": [
            {"type_name": r.get("type_name"), "field_name": r.get("field_name")}
            for r in matched_fields[:field_limit]
        ],
    }


def _build_statement(concepts: List[Dict[str, Any]], verdict: str) -> str:
    covered = [c["concept"] for c in concepts if c["status"] == "covered"]
    partial = [c["concept"] for c in concepts if c["status"] == "partial"]
    uncovered = [c["concept"] for c in concepts if c["status"] == "uncovered"]

    detail_parts = []
    if covered:
        detail_parts.append(f"covered: {', '.join(covered)}")
    if partial:
        detail_parts.append(f"partially covered: {', '.join(partial)}")
    if uncovered:
        detail_parts.append(f"not covered: {', '.join(uncovered)}")
    detail = "; ".join(detail_parts)

    if verdict == "answerable":
        return f"Answerable — every part of the request is grounded in the catalog ({detail})."
    if verdict == "partial":
        return f"Partially answerable — {detail}."
    return f"Not answerable — no catalog match for: {', '.join(uncovered)}."


def assess_coverage(
    query: str,
    category: Optional[str] = None,
    dataset_limit: int = 3,
    field_limit: int = 3,
) -> Dict[str, Any]:
    """
    Assess whether the catalog can answer a natural-language use case.

    Splits the query into concepts, matches each independently, and returns
    an answerable/partial/not_answerable verdict. Confidence is the weakest
    concept's score, not an average, so one ungrounded part of a compound
    request can't be hidden behind a strong match on another part.
    """
    intent = _extract_intent(query)
    concepts = [
        assess_concept(
            c, category=category, dataset_limit=dataset_limit, field_limit=field_limit
        )
        for c in intent["concepts"]
    ]

    if not concepts:
        return {
            "query": query,
            "intent": intent,
            "verdict": "not_answerable",
            "confidence": 0.0,
            "concepts": [],
            "statement": "Not answerable — no concept could be extracted from the query.",
            "policy": _coverage_policy("not_answerable", 0.0),
            "source": "postgres",
        }

    covered = sum(1 for c in concepts if c["status"] == "covered")
    uncovered = sum(1 for c in concepts if c["status"] == "uncovered")

    if covered == len(concepts):
        verdict = "answerable"
    elif uncovered == len(concepts):
        verdict = "not_answerable"
    else:
        verdict = "partial"

    confidence = min(c["confidence"] for c in concepts)
    policy = _coverage_policy(verdict, confidence)

    return {
        "query": query,
        "intent": intent,
        "verdict": verdict,
        "confidence": round(confidence, 2),
        "concepts": concepts,
        "statement": _build_statement(concepts, verdict),
        "policy": policy,
        "source": "postgres",
    }
