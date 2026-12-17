"""Daily job: re-scrape the help center and upload only new or changed articles."""
import io
import json
import logging
import os
import sys
from datetime import datetime, timezone

from dotenv import load_dotenv

from scraper import scrape
from uploader import sync

LOG_FORMAT = "%(asctime)s %(levelname)s %(message)s"

log = logging.getLogger("kb-sync")


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def setup_logging() -> io.StringIO:
    """Log to stdout (CloudWatch) and keep a copy in memory for the public run log."""
    buffer = io.StringIO()
    handlers = [logging.StreamHandler(sys.stdout), logging.StreamHandler(buffer)]
    logging.basicConfig(level=logging.INFO, format=LOG_FORMAT, handlers=handlers)
    # google-genai logs every HTTP call through "httpx2"; keep only warnings and errors
    for noisy in ("httpx", "httpx2", "botocore", "boto3", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return buffer


def publish_run(bucket: str, summary: dict, log_text: str) -> None:
    """Write the run summary and full log to the public/ prefix of an S3 bucket."""
    import boto3  # only needed when publishing, so local runs work without AWS

    s3 = boto3.client("s3")
    log_body = log_text.encode("utf-8")
    run_name = summary["started_at"].replace(":", "-")
    objects = [
        ("public/last_run.json", json.dumps(summary, indent=2).encode("utf-8"), "application/json"),
        ("public/last_run.log", log_body, "text/plain; charset=utf-8"),
        (f"public/runs/{run_name}.log", log_body, "text/plain; charset=utf-8"),
    ]
    for key, body, content_type in objects:
        s3.put_object(
            Bucket=bucket, Key=key, Body=body, ContentType=content_type, CacheControl="no-cache"
        )
    log.info("Published run log to s3://%s/public/", bucket)


def main() -> int:
    buffer = setup_logging()
    load_dotenv()
    summary: dict = {"status": "failed", "started_at": utc_now()}
    exit_code = 1
    try:
        articles = scrape()
        stats = sync(articles)
        summary.update(
            articles_scraped=len(articles),
            added=stats.added,
            updated=stats.updated,
            skipped=stats.skipped,
            failed=stats.failed,
            chunks_embedded_estimate=stats.chunks,
        )
        log.info(
            "Done: added=%d updated=%d skipped=%d failed=%d files_uploaded=%d chunks_embedded~%d",
            stats.added, stats.updated, stats.skipped, stats.failed,
            stats.added + stats.updated, stats.chunks,
        )
        summary["status"] = "partial" if stats.failed else "success"
        # A non-zero exit marks the scheduled run as failed so it shows up in the logs
        exit_code = 1 if stats.failed else 0
    except Exception:
        log.exception("Run failed")
    finally:
        summary["finished_at"] = utc_now()
        bucket = os.getenv("LOG_BUCKET")
        if bucket:
            try:
                publish_run(bucket, summary, buffer.getvalue())
            except Exception:
                # Losing the public log must not hide the real outcome of the run
                log.exception("Could not publish run log to S3")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
