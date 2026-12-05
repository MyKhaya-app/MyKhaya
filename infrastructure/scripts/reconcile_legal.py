#!/usr/bin/env python3
"""Read-only legal-document reconciliation report.

This script deliberately does not import the application or use an ORM session.
It connects to exactly one PostgreSQL database, opens a repeatable read-only
transaction, and emits a JSON report. No SQL statement in this file can mutate
database state. It never selects user email, display name, IP address, user
agent, session reference, or acceptance content.

Run it separately for DEV and PROD. The caller must supply the environment
label explicitly so reports cannot be confused during review.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit, urlunsplit

import asyncpg


CANONICAL_TERMS_KEY = "terms"
LEGACY_TERMS_KEY = "terms_and_conditions"
PUBLIC_SLUGS = {
    "terms": "terms",
    "privacy": "privacy",
    "children_privacy": "children",
    "cookies": "cookies",
    "founding_beta_terms": "founding-beta-terms",
}
STORAGE_KEY_RE = re.compile(r"^[^/\\]+$")
DATABASE_PASSWORD_FILE_MAX_BYTES = 4096


def sha256_text(value: str | None) -> str | None:
    if value is None:
        return None
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def json_value(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def row_dict(row: asyncpg.Record) -> dict[str, Any]:
    return {key: json_value(value) for key, value in dict(row).items()}


def resolve_database_url(database_url: str) -> str:
    """Resolve a file-backed DB password without exposing it in the report."""
    password_file = os.environ.get("MYKHAYA_DATABASE_PASSWORD_FILE")
    if not password_file:
        return database_url

    password = Path(password_file).read_bytes()
    if len(password) > DATABASE_PASSWORD_FILE_MAX_BYTES:
        raise ValueError("database password file is unexpectedly large")
    password_text = password.decode("utf-8").rstrip("\r\n")
    if not password_text:
        raise ValueError("database password file is empty")

    parsed = urlsplit(database_url)
    if parsed.password is not None:
        raise ValueError("database URL must not contain a password when password file is set")
    if parsed.username is None or parsed.hostname is None:
        raise ValueError("database URL must include a username and host")
    netloc = quote(parsed.username, safe="") + ":" + quote(password_text, safe="")
    if parsed.port is not None:
        netloc += f":{parsed.port}"
    return urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, parsed.fragment))


def pdf_integrity(
    storage_root: Path | None,
    storage_key: str | None,
    expected_sha256: str | None,
) -> dict[str, Any]:
    """Check only the referenced PDF path; never create, modify, or delete it."""
    if not storage_key:
        return {"state": "missing_storage_key"}
    if storage_key in {".", ".."} or not STORAGE_KEY_RE.fullmatch(storage_key):
        return {"state": "invalid_storage_key"}
    if storage_root is None:
        return {"state": "not_checked_storage_root_not_supplied"}

    root = storage_root.resolve()
    path = (root / storage_key).resolve()
    if path.parent != root:
        return {"state": "invalid_storage_key"}
    if not path.is_file():
        return {"state": "file_missing"}
    if expected_sha256 is None:
        return {"state": "file_present_hash_not_recorded"}

    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return {
        "state": "hash_match" if digest == expected_sha256 else "hash_mismatch",
        "recorded_pdf_sha256": expected_sha256,
        "actual_pdf_sha256": digest,
    }


async def collect_report(
    database_url: str,
    environment: str,
    *,
    as_of: date,
    evidence_dir: Path | None,
    statement_timeout_ms: int,
) -> dict[str, Any]:
    connection = await asyncpg.connect(
        database_url,
        server_settings={
            "application_name": f"mykhaya-legal-reconciliation-{environment}",
        },
    )
    try:
        async with connection.transaction(
            isolation="repeatable_read", readonly=True, deferrable=True
        ):
            # Defense in depth: readonly=True makes the transaction read-only;
            # this timeout also bounds an accidental plan regression.
            await connection.execute(f"SET LOCAL statement_timeout = {statement_timeout_ms}")

            document_rows = await connection.fetch(
                """
                SELECT id::text, key, display_name, audience::text, scope::text,
                       action_verb::text, acceptance_required, archived_at,
                       created_at, updated_at
                  FROM legal_documents
                 ORDER BY key, id
                """
            )
            version_rows = await connection.fetch(
                """
                SELECT id::text, document_id::text, version_sequence, version,
                       status::text, content_markdown, effective_date, is_test,
                       published_at, superseded_at, superseded_by_version_id::text
                  FROM legal_document_versions
                 ORDER BY document_id, version_sequence, id
                """
            )
            acceptance_rows = await connection.fetch(
                """
                SELECT document_version_id::text, is_test, count(*)::bigint AS count
                  FROM legal_acceptances
                 GROUP BY document_version_id, is_test
                 ORDER BY document_version_id, is_test
                """
            )
            evidence_rows = await connection.fetch(
                """
                SELECT e.id::text AS evidence_id,
                       e.acceptance_id::text AS acceptance_id,
                       a.document_version_id::text AS document_version_id,
                       e.document_name, e.document_version,
                       e.content_sha256, e.status::text AS status,
                       e.email_status, e.pdf_storage_key, e.pdf_sha256,
                       e.generated_at, a.id IS NOT NULL AS acceptance_exists,
                       v.id IS NOT NULL AS version_exists,
                       v.content_markdown AS version_content_markdown
                  FROM legal_acceptance_evidence AS e
                  LEFT JOIN legal_acceptances AS a ON a.id = e.acceptance_id
                  LEFT JOIN legal_document_versions AS v
                    ON v.id = a.document_version_id
                 ORDER BY e.created_at, e.id
                """
            )
            duplicate_identity_rows = await connection.fetch(
                """
                SELECT lower(trim(key)) AS normalized_key,
                       count(*)::bigint AS document_count,
                       array_agg(id::text ORDER BY id) AS document_ids,
                       array_agg(key ORDER BY key) AS keys
                  FROM legal_documents
                 GROUP BY lower(trim(key))
                HAVING count(*) > 1
                 ORDER BY normalized_key
                """
            )
            duplicate_name_rows = await connection.fetch(
                """
                SELECT lower(trim(display_name)) AS normalized_display_name,
                       audience::text, scope::text,
                       count(*)::bigint AS document_count,
                       array_agg(id::text ORDER BY id) AS document_ids,
                       array_agg(key ORDER BY key) AS keys
                  FROM legal_documents
                 GROUP BY lower(trim(display_name)), audience, scope
                HAVING count(*) > 1
                 ORDER BY normalized_display_name, audience::text, scope::text
                """
            )
            duplicate_published_rows = await connection.fetch(
                """
                SELECT document_id::text, is_test,
                       count(*)::bigint AS published_count,
                       array_agg(id::text ORDER BY id) AS version_ids,
                       array_agg(version ORDER BY version_sequence, id) AS versions
                  FROM legal_document_versions
                 WHERE status = 'published'
                 GROUP BY document_id, is_test
                HAVING count(*) > 1
                 ORDER BY document_id, is_test
                """
            )
            duplicate_version_label_rows = await connection.fetch(
                """
                SELECT document_id::text, version,
                       count(*)::bigint AS version_count,
                       array_agg(id::text ORDER BY id) AS version_ids
                  FROM legal_document_versions
                 GROUP BY document_id, version
                HAVING count(*) > 1
                 ORDER BY document_id, version
                """
            )

    finally:
        await connection.close()

    documents = [row_dict(row) for row in document_rows]
    versions: list[dict[str, Any]] = []
    versions_by_document: dict[str, list[dict[str, Any]]] = {}
    for row in version_rows:
        item = row_dict(row)
        content = item.pop("content_markdown")
        item["content_sha256"] = sha256_text(content)
        item["effective_date_state"] = (
            "missing"
            if item["effective_date"] is None
            else "future"
            if item["effective_date"] > as_of.isoformat()
            else "effective"
        )
        versions.append(item)
        versions_by_document.setdefault(item["document_id"], []).append(item)

    acceptance_counts = [row_dict(row) for row in acceptance_rows]
    counts_by_version: dict[tuple[str, bool], int] = {
        (row["document_version_id"], row["is_test"]): row["count"]
        for row in acceptance_counts
    }

    evidence = []
    for row in evidence_rows:
        item = row_dict(row)
        version_content = item.pop("version_content_markdown")
        item["snapshot_content_hash_matches_version"] = (
            sha256_text(version_content) == item["content_sha256"]
            if version_content is not None
            else False
        )
        item["pdf_reference_integrity"] = pdf_integrity(
            evidence_dir, item["pdf_storage_key"], item["pdf_sha256"]
        )
        # Keep only opaque references and integrity metadata; never emit
        # registered email, account name, IP, user agent, or legal content.
        evidence.append(item)

    public_resolution = []
    for document in documents:
        doc_versions = versions_by_document.get(document["id"], [])
        candidates = [
            item
            for item in doc_versions
            if item["status"] == "published" and not item["is_test"]
        ]
        if document["archived_at"] is not None:
            state = "unavailable_archived"
        elif len(candidates) == 0:
            state = "unavailable_not_published"
        elif len(candidates) > 1:
            state = "ambiguous_duplicate_published_versions"
        else:
            state = "available"
        public_resolution.append(
            {
                "document_id": document["id"],
                "key": document["key"],
                "public_slug": PUBLIC_SLUGS.get(document["key"]),
                "resolver_rule": "non_archived + published + non_test",
                "state": state,
                "candidate_versions": [
                    {
                        "version_id": item["id"],
                        "version": item["version"],
                        "effective_date": item["effective_date"],
                        "effective_date_state": item["effective_date_state"],
                        "acceptance_counts": {
                            "production": counts_by_version.get((item["id"], False), 0),
                            "test": counts_by_version.get((item["id"], True), 0),
                        },
                    }
                    for item in candidates
                ],
            }
        )

    documents_by_key = {item["key"]: item for item in documents}
    terms_comparison: dict[str, Any] = {
        "canonical_key": CANONICAL_TERMS_KEY,
        "legacy_key": LEGACY_TERMS_KEY,
        "canonical_present": CANONICAL_TERMS_KEY in documents_by_key,
        "legacy_present": LEGACY_TERMS_KEY in documents_by_key,
    }
    for label, key in (("canonical", CANONICAL_TERMS_KEY), ("legacy", LEGACY_TERMS_KEY)):
        document = documents_by_key.get(key)
        if document is None:
            terms_comparison[f"{label}_document"] = None
            continue
        terms_comparison[f"{label}_document"] = {
            "id": document["id"],
            "display_name": document["display_name"],
            "audience": document["audience"],
            "scope": document["scope"],
            "archived_at": document["archived_at"],
            "versions": [item for item in versions_by_document.get(document["id"], [])],
        }
    if terms_comparison["canonical_present"] and terms_comparison["legacy_present"]:
        canonical_versions = terms_comparison["canonical_document"]["versions"]
        legacy_versions = terms_comparison["legacy_document"]["versions"]
        canonical_by_label = {item["version"]: item for item in canonical_versions}
        legacy_by_label = {item["version"]: item for item in legacy_versions}
        labels = sorted(set(canonical_by_label) | set(legacy_by_label))
        terms_comparison["version_comparison"] = [
            {
                "version": version,
                "canonical_version_id": canonical_by_label.get(version, {}).get("id"),
                "legacy_version_id": legacy_by_label.get(version, {}).get("id"),
                "canonical_content_sha256": canonical_by_label.get(version, {}).get(
                    "content_sha256"
                ),
                "legacy_content_sha256": legacy_by_label.get(version, {}).get(
                    "content_sha256"
                ),
                "content_identical": (
                    canonical_by_label.get(version, {}).get("content_sha256")
                    == legacy_by_label.get(version, {}).get("content_sha256")
                    if version in canonical_by_label and version in legacy_by_label
                    else None
                ),
            }
            for version in labels
        ]

    return {
        "report_schema_version": 1,
        "environment": environment,
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "as_of_date": as_of.isoformat(),
        "privacy": {
            "personal_identity_fields_selected": False,
            "legal_content_emitted": False,
            "content_representation": "SHA-256 only",
        },
        "documents": documents,
        "versions": versions,
        "acceptance_counts_by_immutable_version": acceptance_counts,
        "evidence": evidence,
        "duplicate_or_conflicting_identities": {
            "case_or_whitespace_key_collisions": [row_dict(row) for row in duplicate_identity_rows],
            "same_display_name_audience_scope": [row_dict(row) for row in duplicate_name_rows],
            "duplicate_published_versions": [row_dict(row) for row in duplicate_published_rows],
            "duplicate_version_labels": [row_dict(row) for row in duplicate_version_label_rows],
        },
        "public_document_resolution": public_resolution,
        "terms_identity_comparison": terms_comparison,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--environment", choices=("dev", "prod"), required=True)
    parser.add_argument(
        "--database-url",
        default=os.environ.get("MYKHAYA_DATABASE_URL"),
        help="PostgreSQL URL; defaults to MYKHAYA_DATABASE_URL and is never printed.",
    )
    parser.add_argument(
        "--as-of",
        type=date.fromisoformat,
        default=datetime.now(UTC).date(),
        help="UTC date used only to label future effective dates (YYYY-MM-DD).",
    )
    parser.add_argument(
        "--evidence-dir",
        type=Path,
        help="Optional read-only legal evidence directory for PDF hash checks.",
    )
    def timeout_value(value: str) -> int:
        timeout = int(value)
        if not 1_000 <= timeout <= 300_000:
            raise argparse.ArgumentTypeError("must be between 1000 and 300000 milliseconds")
        return timeout

    parser.add_argument("--statement-timeout-ms", type=timeout_value, default=30_000)
    parser.add_argument("--output", type=Path, help="Optional JSON output path.")
    args = parser.parse_args()
    if not args.database_url:
        parser.error("--database-url or MYKHAYA_DATABASE_URL is required")
    return args


async def main() -> int:
    args = parse_args()
    report = await collect_report(
        resolve_database_url(args.database_url),
        args.environment,
        as_of=args.as_of,
        evidence_dir=args.evidence_dir,
        statement_timeout_ms=args.statement_timeout_ms,
    )
    encoded = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.write_text(encoded, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(encoded)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
