"""
Database connection and schema setup for the Precisely semantic catalog.

Tables:
  catalog_datasets  — one row per GraphQL dataset type
  catalog_fields    — one row per field, linked to a dataset
    catalog_decode_mappings — encoded field to decode strategy/mapping
    catalog_decode_values — normalized code-to-label rows for decode lookups

Requires: psycopg2-binary, pgvector extension in Postgres.
Connection URL: CATALOG_DATABASE_URL env var, defaults to localhost:5432.
"""

import json
import logging
import os

logger = logging.getLogger(__name__)

DEFAULT_DATABASE_URL = "postgresql://catalog:catalog@localhost:5432/catalog"


def get_database_url() -> str:
    return os.getenv("CATALOG_DATABASE_URL", DEFAULT_DATABASE_URL)


def get_connection():
    """Return a new psycopg2 connection. Caller is responsible for closing it."""
    try:
        import psycopg2
    except ImportError as e:
        raise ImportError(
            "psycopg2-binary is required for catalog features. "
            "Run: pip install psycopg2-binary"
        ) from e

    url = get_database_url()
    return psycopg2.connect(url)


CREATE_EXTENSION_SQL = """
CREATE EXTENSION IF NOT EXISTS vector;
"""

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS catalog_datasets (
    id              SERIAL PRIMARY KEY,
    type_name       VARCHAR(255) UNIQUE NOT NULL,
    description     TEXT NOT NULL,
    category        VARCHAR(100) NOT NULL,
    graphql_field   VARCHAR(255),
    entry_points    JSONB DEFAULT '[]'::jsonb,
    query_types     JSONB DEFAULT '[]'::jsonb,
    join_path       TEXT,
    key_fields      JSONB DEFAULT '[]'::jsonb,
    synonyms        TEXT[] DEFAULT '{}',
    use_cases       TEXT[] DEFAULT '{}',
    embedding       vector(384)
);
"""

CREATE_FTS_COLUMN_SQL = """
ALTER TABLE catalog_datasets
    ADD COLUMN IF NOT EXISTS fts_doc tsvector;
"""

UPDATE_FTS_SQL = """
UPDATE catalog_datasets
SET fts_doc = to_tsvector('english',
    type_name || ' ' ||
    description || ' ' ||
    COALESCE(array_to_string(synonyms, ' '), '') || ' ' ||
    COALESCE(array_to_string(use_cases, ' '), '')
);
"""

CREATE_FTS_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS catalog_datasets_fts_idx
    ON catalog_datasets USING gin(fts_doc);
"""

CREATE_CATEGORY_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS catalog_datasets_category_idx
    ON catalog_datasets(category);
"""

ALTER_DATASETS_EMBEDDING_COLUMN_SQL = """
ALTER TABLE catalog_datasets
    ADD COLUMN IF NOT EXISTS embedding vector(384);
"""

CREATE_DATASETS_EMBEDDING_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS catalog_datasets_embedding_idx
    ON catalog_datasets USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = 50);
"""


CREATE_FIELDS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS catalog_fields (
    id              SERIAL PRIMARY KEY,
    type_name       VARCHAR(255) NOT NULL,
    field_name      VARCHAR(255) NOT NULL,
    graphql_type    VARCHAR(255),
    description     TEXT,
    synonyms        TEXT[] DEFAULT '{}',
    is_key          BOOLEAN DEFAULT FALSE,
    is_deprecated   BOOLEAN DEFAULT FALSE,
    embedding       vector(384),
    UNIQUE (type_name, field_name)
);
"""

ALTER_FIELDS_EMBEDDING_COLUMN_SQL = """
ALTER TABLE catalog_fields
    ADD COLUMN IF NOT EXISTS embedding vector(384);
"""

CREATE_FIELDS_FTS_COLUMN_SQL = """
ALTER TABLE catalog_fields
    ADD COLUMN IF NOT EXISTS fts_doc tsvector;
"""

UPDATE_FIELDS_FTS_SQL = """
UPDATE catalog_fields
SET fts_doc = to_tsvector('english',
    type_name || ' ' ||
    field_name || ' ' ||
    COALESCE(description, '') || ' ' ||
    COALESCE(array_to_string(synonyms, ' '), '')
);
"""

CREATE_FIELDS_FTS_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS catalog_fields_fts_idx
    ON catalog_fields USING gin(fts_doc);
"""

CREATE_FIELDS_TYPE_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS catalog_fields_type_idx
    ON catalog_fields(type_name);
"""

CREATE_FIELDS_EMBEDDING_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS catalog_fields_embedding_idx
    ON catalog_fields USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = 100);
"""

CREATE_DECODE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS catalog_decode_mappings (
    id                  SERIAL PRIMARY KEY,
    type_name           VARCHAR(255) NOT NULL,
    field_name          VARCHAR(255) NOT NULL,
    lookup_table        VARCHAR(255),
    lookup_key_column   VARCHAR(255),
    lookup_value_column VARCHAR(255),
    mapping_json        JSONB DEFAULT '{}'::jsonb,
    notes               TEXT,
    UNIQUE (type_name, field_name)
);
"""

CREATE_DECODE_TYPE_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS catalog_decode_mappings_type_idx
    ON catalog_decode_mappings(type_name);
"""

CREATE_DECODE_VALUES_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS catalog_decode_values (
    id          SERIAL PRIMARY KEY,
    type_name   VARCHAR(255) NOT NULL,
    field_name  VARCHAR(255) NOT NULL,
    code        VARCHAR(255) NOT NULL,
    label       TEXT NOT NULL,
    source      VARCHAR(100) DEFAULT 'seed',
    UNIQUE (type_name, field_name, code)
);
"""

CREATE_DECODE_VALUES_TYPE_FIELD_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS catalog_decode_values_type_field_idx
    ON catalog_decode_values(type_name, field_name);
"""


def setup_schema(conn) -> None:
    """Create the catalog tables and indexes if they do not exist."""
    with conn.cursor() as cur:
        cur.execute(CREATE_EXTENSION_SQL)
        cur.execute(CREATE_TABLE_SQL)
        cur.execute(ALTER_DATASETS_EMBEDDING_COLUMN_SQL)
        cur.execute(CREATE_FTS_COLUMN_SQL)
        cur.execute(CREATE_FTS_INDEX_SQL)
        cur.execute(CREATE_CATEGORY_INDEX_SQL)
        cur.execute(CREATE_DATASETS_EMBEDDING_INDEX_SQL)
        cur.execute(CREATE_FIELDS_TABLE_SQL)
        cur.execute(ALTER_FIELDS_EMBEDDING_COLUMN_SQL)
        cur.execute(CREATE_FIELDS_FTS_COLUMN_SQL)
        cur.execute(CREATE_FIELDS_FTS_INDEX_SQL)
        cur.execute(CREATE_FIELDS_TYPE_INDEX_SQL)
        cur.execute(CREATE_FIELDS_EMBEDDING_INDEX_SQL)
        cur.execute(CREATE_DECODE_TABLE_SQL)
        cur.execute(CREATE_DECODE_TYPE_INDEX_SQL)
        cur.execute(CREATE_DECODE_VALUES_TABLE_SQL)
        cur.execute(CREATE_DECODE_VALUES_TYPE_FIELD_INDEX_SQL)
    conn.commit()
    logger.info("Catalog schema ready.")
