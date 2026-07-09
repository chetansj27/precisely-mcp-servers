# Harness Layer — Architecture Design

## Purpose

A layer that takes a customer's use case, expressed in natural language, and fulfills it from our datasets. The customer describes what they want to achieve; the harness finds the relevant data, decodes it into meaningful values, runs the right query, and returns a usable result.

The LLM is the reasoning engine inside this layer. The harness is everything around it that supplies our schema, our encodings, and our query execution — context the LLM does not have on its own. That is why an LLM alone is not enough, and why a harness is needed.

## What "done" looks like

A customer says, in their own words, what they want. The system responds with either a correct, decoded result drawn from our data, or an honest statement of what we can and cannot cover for that use case. The answer is grounded in our actual schema — never in invented tables or columns.

## Core principle: ground everything in the catalog

The metadata table (tables, columns, descriptions, and the encoded-column → lookup-table mappings) is the single source of truth. The LLM is constrained to reason only over what the catalog declares. It may not reference a table or column that the catalog does not list, and it may not assert coverage of a use case unless it can point to specific catalog fields that satisfy it. This constraint is what keeps the layer honest and is the most important design decision in the system.

## Components

**1. Catalog service.** Loads and serves the metadata table: every table, its columns, their descriptions, and the encoded-column → lookup-table mappings. All other components read from here. Because the mappings already exist in the metadata, decoding can be fully automated rather than hand-maintained.

**2. Intent understanding.** The LLM converts the customer's natural-language use case into a structured statement of need — the entities involved, the metrics or facts wanted, the filters, and any time range. This turns a vague request into something that can be matched against the catalog.

**3. Retrieval and matching.** Searches the catalog descriptions (semantic search over the column/table descriptions) to find candidate tables and columns for the structured need. Returns a coverage assessment: which fields satisfy the use case, what is partially covered, and what is missing.

**4. Decode resolver.** For every matched column that is encoded, looks up its lookup-table mapping from the catalog and plans the join and value translation. This ensures encoded values (for example, a status code) appear as their human-meaningful labels in both the query logic and the final output.

**5. Query planner.** Builds the query from the matched schema plus the decode joins. Where an existing query already covers the need, it reuses or adapts it rather than generating from scratch; otherwise it generates a new query constrained to the matched schema.

**6. Execution and validation.** Runs the query against the database (or a sample for a fast preview), checks the result is well-formed and non-empty where expected, and catches obvious errors before anything reaches the customer.

**7. Response assembly.** Returns the result with decoded, labeled values and a short statement of how the use case maps onto our data — so the customer sees not just numbers but that their intent was understood and met.

## Data flow

```
Customer use case (natural language)
        │
        ▼
[2] Intent understanding ──→ structured need
        │
        ▼
[3] Retrieval & matching ──(reads)──→ [1] Catalog service
        │                                     ▲
        ▼                                     │
  coverage assessment                         │
        │                                     │
        ▼                                     │
[4] Decode resolver ──────(reads mappings)────┘
        │
        ▼
[5] Query planner ──(reuse existing query or generate)
        │
        ▼
[6] Execution & validation ──→ database
        │
        ▼
[7] Response assembly ──→ decoded, labeled result + coverage statement
```

## Model tiering (where small language models fit)

Not every step needs a large model. The layer should be a tiered/router setup: small language models (SLMs) and plain code handle the cheap, well-defined, high-volume sub-tasks, and a stronger model is reserved only for the steps where a mistake is expensive. The principle is to match model size to how narrow and how risky each task is.

**Best fits for an SLM:**

- *Retrieval and matching* — the semantic search over catalog descriptions runs on an embeddings model, which is already small. This is where most of the request volume sits, so it is the highest-value place to keep the model small.
- *Intent understanding* — turning a use case into structured entities, metrics, filters, and time range is a bounded extraction task that an SLM handles well, especially when fine-tuned on our own use-case phrasing.
- *Classification and routing* — judging answerable / partial / not answerable, confidence gating, and choosing which existing query to reuse are constrained classification tasks well suited to an SLM.

**Needs no model at all:**

- *Decode resolver* — this is a deterministic lookup against the catalog mappings. It should be plain code, never an LLM call.

**Keep a stronger model (or constrain the SLM tightly):**

- *Query planning and generation* — this is the hard reasoning step and the exact place a wrong "yes, we can do that" is produced. Use a stronger model here, or constrain the SLM to generate only from the already-matched schema and always validate the query before running it.

**Why SLMs are a good fit here, beyond cost:**

- A small model fine-tuned on our own schema and catalog can outperform a general large model on this narrow domain, because our table and column vocabulary is fixed and learnable.
- On-prem or private deployment. Since the business involves selling datasets and handling customer data, an SLM we can run inside our own environment avoids sending schema or data to an external API. This privacy benefit is often more important than the cost saving.
- Lower latency and cost at the per-request volume a customer-facing layer implies.

The eval harness is what makes this safe to tune: it shows, task by task, where the SLM is already good enough to take over from the larger model and where it is not, so model choice is driven by measured accuracy rather than assumption.

## Evaluation harness

Before this layer is exposed to customers, it needs a test rig that measures whether it is right. This is the second sense of "harness": a fixed set of example use cases, each paired with the expected outcome (fully answerable, partial, or not answerable — and where applicable, the expected result), run repeatedly against the system to measure accuracy and catch regressions when prompts, the catalog, or the model change.

This matters most for false positives. In an enablement context, confidently telling a customer their use case is covered when it is not is the expensive failure mode, so the eval should track that case specifically.

## Guardrails

The layer should refuse to assert coverage it cannot ground in the catalog, attach a confidence level to each coverage judgment, and route low-confidence cases to human review rather than guessing. Generated queries run with read-only access against the data. Decode correctness is verified as part of the eval set, since a wrong lookup silently produces a plausible-but-wrong answer.

## Suggested build order

Start with the catalog service and decode resolver, since correct, decoded grounding is the foundation everything else depends on. Add intent understanding and retrieval next so use cases can be matched to fields. Then add the query planner and execution, reusing the existing queries where possible. Build the eval harness in parallel from the first real component onward, so accuracy is measured continuously rather than assessed once at the end.

## Open questions to resolve with the team

How is "answerable" defined precisely — exact-field match, or close-enough semantic coverage? What confidence threshold separates an automatic answer from human review? How fresh must results be (live query versus cached sample)? And how are existing queries catalogued so the planner can discover and reuse them?
```