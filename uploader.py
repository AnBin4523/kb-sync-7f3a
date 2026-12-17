"""Sync scraped articles to a Gemini File Search store, uploading only what changed."""
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path

from google import genai
from google.genai import errors

from scraper import OUTPUT_DIR, Article

# Chunking: each support article covers one topic and is short; 400-token chunks keep
# one or two steps of a how-to together, and 60 tokens of overlap keep context at the edges.
MAX_TOKENS_PER_CHUNK = 400
OVERLAP_TOKENS = 60
POLL_SECONDS = 2
MAX_ATTEMPTS = 5
# The resumable upload endpoint sometimes answers 404 when its upload session expires
RETRYABLE_CODES = {404, 408, 429, 500, 502, 503, 504}

log = logging.getLogger(__name__)


@dataclass
class SyncStats:
    added: int = 0
    updated: int = 0
    skipped: int = 0
    failed: int = 0
    chunks: int = 0


def estimate_chunks(text: str) -> int:
    """Approximate the chunk count (about 4 characters per token)."""
    tokens = max(1, len(text) // 4)
    step = MAX_TOKENS_PER_CHUNK - OVERLAP_TOKENS
    return max(1, -(-(tokens - OVERLAP_TOKENS) // step))


def existing_documents(client: genai.Client, store: str) -> dict[str, tuple[str, str]]:
    """Map article_id -> (document name, content_hash) for what is already in the store."""
    found = {}
    for doc in client.file_search_stores.documents.list(parent=store):
        meta = {m.key: m.string_value for m in (doc.custom_metadata or [])}
        if "article_id" in meta:
            found[meta["article_id"]] = (doc.name, meta.get("content_hash", ""))
    return found


def upload_with_retry(client: genai.Client, store: str, article: Article) -> None:
    """Upload one article, retrying transient API errors with exponential backoff."""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            upload(client, store, article)
            return
        except errors.APIError as exc:
            if exc.code not in RETRYABLE_CODES or attempt == MAX_ATTEMPTS:
                raise
            wait = 2**attempt
            log.warning("Upload of %s got %s, retry %d in %ds", article.slug, exc.code, attempt, wait)
            time.sleep(wait)


def upload(client: genai.Client, store: str, article: Article) -> None:
    """Upload one article and wait until Gemini has chunked and embedded it."""
    operation = client.file_search_stores.upload_to_file_search_store(
        file_search_store_name=store,
        file=OUTPUT_DIR / f"{article.slug}.md",
        config={
            "display_name": article.slug,
            "mime_type": "text/markdown",
            "custom_metadata": [
                {"key": "article_id", "string_value": article.id},
                {"key": "content_hash", "string_value": article.content_hash},
                {"key": "url", "string_value": article.url},
            ],
            "chunking_config": {
                "white_space_config": {
                    "max_tokens_per_chunk": MAX_TOKENS_PER_CHUNK,
                    "max_overlap_tokens": OVERLAP_TOKENS,
                }
            },
        },
    )
    while not operation.done:
        time.sleep(POLL_SECONDS)
        operation = client.operations.get(operation)
    if operation.error:
        raise RuntimeError(f"Upload failed for {article.slug}: {operation.error}")


def sync(articles: list[Article]) -> SyncStats:
    """Upload new and changed articles; leave unchanged ones alone."""
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    store = os.environ.get("FILE_SEARCH_STORE", "").strip()
    if not store.startswith("fileSearchStores/"):
        raise SystemExit("FILE_SEARCH_STORE is not set; expected fileSearchStores/...")
    existing = existing_documents(client, store)
    stats = SyncStats()

    for article in articles:
        current = existing.get(article.id)
        if current and current[1] == article.content_hash:
            stats.skipped += 1
            continue
        try:
            # Upload the new version before deleting the old one, so a failed
            # upload never leaves the article missing from the store
            upload_with_retry(client, store, article)
            if current:
                client.file_search_stores.documents.delete(name=current[0], config={"force": True})
        except (errors.APIError, RuntimeError) as exc:
            stats.failed += 1
            log.error("Failed %s: %s", article.slug, exc)
            continue
        if current:
            stats.updated += 1
        else:
            stats.added += 1
        stats.chunks += estimate_chunks(article.markdown)
        log.info("%s %s", "Updated" if current else "Added", article.slug)

    return stats