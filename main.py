"""Daily job: re-scrape the help center and upload only new or changed articles."""
import logging
import sys

from dotenv import load_dotenv

from scraper import scrape
from uploader import sync


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    load_dotenv()
    articles = scrape()
    stats = sync(articles)
    logging.info(
        "Done: added=%d updated=%d skipped=%d failed=%d files_uploaded=%d chunks_embedded~%d",
        stats.added, stats.updated, stats.skipped, stats.failed,
        stats.added + stats.updated, stats.chunks,
    )
    # A non-zero exit marks the scheduled run as failed so it shows up in the logs
    return 1 if stats.failed else 0


if __name__ == "__main__":
    sys.exit(main())