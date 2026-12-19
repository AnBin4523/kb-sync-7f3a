"""Delta sync against an in-memory fake of the Gemini File Search store."""
from types import SimpleNamespace

import pytest
from google.genai import errors

import uploader
from scraper import Article

STORE = "fileSearchStores/test"


def make_article(article_id: str, text: str = "text") -> Article:
    return Article(article_id, f"Title {article_id}", f"https://example.com/{article_id}", article_id, text)


class FakeStore:
    """Stands in for genai.Client and records the order of uploads and deletes."""

    def __init__(self):
        self.docs = {}  # document name -> custom metadata
        self.calls = []
        self.next_id = 0
        self.upload_errors = []  # raised one per upload attempt, in order
        self.file_search_stores = SimpleNamespace(
            documents=SimpleNamespace(list=self._list, delete=self._delete),
            upload_to_file_search_store=self._upload,
        )

    def _list(self, parent):
        return [
            SimpleNamespace(
                name=name,
                custom_metadata=[SimpleNamespace(key=k, string_value=v) for k, v in meta.items()],
            )
            for name, meta in self.docs.items()
        ]

    def _upload(self, file_search_store_name, file, config):
        meta = {m["key"]: m["string_value"] for m in config["custom_metadata"]}
        self.calls.append(("upload", meta["article_id"]))
        if self.upload_errors:
            raise self.upload_errors.pop(0)
        self.next_id += 1
        self.docs[f"doc-{self.next_id}"] = meta
        return SimpleNamespace(done=True, error=None)

    def _delete(self, name, config):
        self.calls.append(("delete", self.docs.pop(name)["article_id"]))


def api_error(code: int) -> errors.APIError:
    return errors.APIError(code, {"error": {"message": "test error"}})


@pytest.fixture
def store(monkeypatch):
    fake = FakeStore()
    monkeypatch.setattr(uploader.genai, "Client", lambda **kwargs: fake)
    monkeypatch.setattr(uploader.time, "sleep", lambda seconds: None)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("FILE_SEARCH_STORE", STORE)
    return fake


def counts(stats):
    return stats.added, stats.updated, stats.skipped, stats.failed


def test_first_run_adds_and_second_run_skips(store):
    articles = [make_article("1"), make_article("2")]
    assert counts(uploader.sync(articles)) == (2, 0, 0, 0)
    store.calls.clear()
    assert counts(uploader.sync(articles)) == (0, 0, 2, 0)
    assert store.calls == []


def test_only_the_delta_is_uploaded(store):
    uploader.sync([make_article("1"), make_article("2")])
    store.calls.clear()
    stats = uploader.sync([make_article("1"), make_article("2", "changed"), make_article("3")])
    assert counts(stats) == (1, 1, 1, 0)
    # The new version goes up before the old one is deleted
    assert store.calls == [("upload", "2"), ("delete", "2"), ("upload", "3")]
    assert sorted(meta["article_id"] for meta in store.docs.values()) == ["1", "2", "3"]


def test_transient_error_is_retried(store):
    store.upload_errors = [api_error(503), api_error(429)]
    assert counts(uploader.sync([make_article("1")])) == (1, 0, 0, 0)
    assert len(store.calls) == 3


def test_failed_update_keeps_old_version_and_continues(store):
    uploader.sync([make_article("1")])
    store.calls.clear()
    store.upload_errors = [api_error(400)]  # not retryable
    stats = uploader.sync([make_article("1", "changed"), make_article("2")])
    assert counts(stats) == (1, 0, 0, 1)
    assert store.calls == [("upload", "1"), ("upload", "2")]
    hashes = {meta["article_id"]: meta["content_hash"] for meta in store.docs.values()}
    assert hashes["1"] == make_article("1").content_hash


def test_retries_stop_after_max_attempts(store):
    store.upload_errors = [api_error(503)] * uploader.MAX_ATTEMPTS
    assert counts(uploader.sync([make_article("1")])) == (0, 0, 0, 1)
    assert len(store.calls) == uploader.MAX_ATTEMPTS


def test_missing_store_name_stops_the_run(store, monkeypatch):
    monkeypatch.setenv("FILE_SEARCH_STORE", "")
    with pytest.raises(SystemExit):
        uploader.sync([make_article("1")])


@pytest.mark.parametrize("tokens, chunks", [(0, 1), (400, 1), (401, 2), (740, 2), (741, 3)])
def test_estimate_chunks(tokens, chunks):
    assert uploader.estimate_chunks("x" * tokens * 4) == chunks
