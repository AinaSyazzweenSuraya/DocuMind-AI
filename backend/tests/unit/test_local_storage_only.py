"""Req 18.2: originals, derived data and vectors are stored only on local storage."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CLOUD_SDK = re.compile(
    r"^(boto3|botocore|s3fs|google-cloud|azure-storage|azure-cosmos|pinecone|weaviate|"
    r"qdrant-cloud|supabase|firebase|pymongo|psycopg|asyncpg|mysql)",
    re.IGNORECASE,
)


def _env_values() -> dict[str, str]:
    values: dict[str, str] = {}
    for line in (ROOT / "backend" / ".env.example").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
    return values


def test_no_cloud_storage_or_remote_database_client_is_a_dependency() -> None:
    names = [
        ln.strip()
        for ln in (ROOT / "backend" / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.startswith(("#", "-"))
    ]
    assert names
    assert [n for n in names if CLOUD_SDK.match(n)] == []


def test_default_storage_locations_are_local_paths() -> None:
    env = _env_values()
    assert env["DATABASE_URL"].startswith("sqlite:///")
    assert env["DATA_DIR"].startswith("./")
    assert env["QDRANT_URL"] == ""  # no remote vector database by default
    assert env["QDRANT_LOCAL_PATH"].startswith("./")


def test_compose_stores_data_in_local_named_volumes_and_qdrant_is_internal() -> None:
    compose = (ROOT / "deployment" / "docker-compose.yml").read_text(encoding="utf-8")
    assert "QDRANT_URL: http://qdrant:6333" in compose
    assert "documind_data:/app/data" in compose
    assert "qdrant_storage:/qdrant/storage" in compose
    assert not re.search(r"(s3|gcs|azure|https://[a-z0-9.-]*cloud)", compose, re.IGNORECASE)
