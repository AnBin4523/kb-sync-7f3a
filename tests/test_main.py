"""Exit codes of the daily job, which the scheduler uses to tell success from failure."""
import pytest

import main
from uploader import SyncStats


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """Never read the real .env or publish to the real bucket."""
    monkeypatch.setattr(main, "load_dotenv", lambda: None)
    monkeypatch.delenv("LOG_BUCKET", raising=False)
    monkeypatch.setattr(main, "scrape", lambda: [])


def test_success_exits_0(monkeypatch):
    monkeypatch.setattr(main, "sync", lambda articles: SyncStats(skipped=3))
    assert main.main() == 0


def test_failed_article_exits_1(monkeypatch):
    monkeypatch.setattr(main, "sync", lambda articles: SyncStats(added=2, failed=1))
    assert main.main() == 1


def test_crash_exits_1_and_still_publishes_the_summary(monkeypatch):
    def crash(articles):
        raise RuntimeError("boom")

    published = []
    monkeypatch.setattr(main, "sync", crash)
    monkeypatch.setenv("LOG_BUCKET", "test-bucket")
    monkeypatch.setattr(main, "publish_run", lambda bucket, summary, text: published.append(summary))
    assert main.main() == 1
    assert published[0]["status"] == "failed"
