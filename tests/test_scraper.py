"""Markdown conversion: content is kept, page noise is dropped."""
import pytest

import scraper
from scraper import to_article

URL = "https://support.optisigns.com/hc/en-us/articles/123-Add-a-Video"


def convert(body: str, title: str = "Add a Video") -> str:
    raw = {"id": 123, "title": title, "html_url": URL, "body": body}
    return to_article(raw).markdown


def test_article_starts_with_title_and_citable_url():
    article = to_article({"id": 123, "title": " Add a Video ", "html_url": URL, "body": "<p>Hi</p>"})
    assert article.id == "123"
    assert article.slug == "123-add-a-video"
    assert article.markdown == f"# Add a Video\n\nArticle URL: {URL}\n\nHi\n"


def test_headings_lists_and_relative_links_are_kept():
    markdown = convert('<h2>Steps</h2><ul><li>Open <a href="/hc/en-us/articles/9">Apps</a></li></ul>')
    assert "## Steps" in markdown
    assert "- Open [Apps](/hc/en-us/articles/9)" in markdown


def test_code_block_keeps_blank_lines_and_indentation():
    markdown = convert("<pre>first\n\n\n    second</pre>")
    assert "```\nfirst\n\n\n    second\n```" in markdown


@pytest.mark.parametrize("tag", ["nav", "script", "style", "footer", "aside"])
def test_page_noise_is_removed(tag):
    markdown = convert(f"<{tag}>noise</{tag}><p>content</p>")
    assert "noise" not in markdown
    assert "content" in markdown


def test_embedded_video_becomes_a_link():
    markdown = convert('<iframe src="//www.youtube.com/embed/abc" title="Demo"></iframe>')
    assert "[Demo](https://www.youtube.com/embed/abc)" in markdown


def test_base64_images_are_dropped_but_hosted_images_stay():
    markdown = convert('<p><img src="data:image/png;base64,AAAA"><img src="/pic.png" alt="Pic"></p>')
    assert "base64" not in markdown
    assert "![Pic](/pic.png)" in markdown


def test_hash_changes_only_when_content_changes():
    raw = {"id": 1, "title": "T", "html_url": URL, "body": "<p>one</p>", "updated_at": "2026-01-01"}
    original = to_article(raw).content_hash
    assert to_article({**raw, "updated_at": "2026-02-02"}).content_hash == original
    assert to_article({**raw, "body": "<p>two</p>"}).content_hash != original


def test_fetch_follows_pagination_and_ignores_drafts_and_empty_bodies(monkeypatch):
    pages = {
        "page1": {"articles": [{"id": 1, "body": "a"}, {"id": 2, "body": "b", "draft": True}],
                  "next_page": "page2"},
        "page2": {"articles": [{"id": 3, "body": ""}, {"id": 4, "body": "d"}], "next_page": None},
    }

    class FakeResponse:
        def __init__(self, data):
            self.data = data

        def raise_for_status(self):
            pass

        def json(self):
            return self.data

    class FakeSession:
        def get(self, url, **kwargs):
            return FakeResponse(pages[url])

    monkeypatch.setattr(scraper, "build_session", FakeSession)
    assert [item["id"] for item in scraper.fetch_raw_articles("page1")] == [1, 4]
