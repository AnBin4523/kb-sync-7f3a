"""Fetch help-center articles from the Zendesk API and save them as clean Markdown."""
import hashlib
import logging
import re
from dataclasses import dataclass
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from markdownify import markdownify
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

API_URL = "https://support.optisigns.com/api/v2/help_center/en-us/articles.json"
OUTPUT_DIR = Path("articles")
PAGE_SIZE = 100
TIMEOUT_SECONDS = 30

NOISE_TAGS = ["script", "style", "nav", "header", "footer", "aside", "form", "button", "noscript"]
PRUNE_IF_EMPTY = ["h1", "h2", "h3", "h4", "h5", "h6", "strong", "b", "em", "i", "a"]

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Article:
    id: str
    title: str
    url: str
    slug: str
    markdown: str

    @property
    def content_hash(self) -> str:
        """Hash the rendered Markdown, so metadata-only edits do not count as changes."""
        return hashlib.sha256(self.markdown.encode("utf-8")).hexdigest()


def build_session() -> requests.Session:
    """Create an HTTP session that retries on rate limits and server errors."""
    retry = Retry(total=5, backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504])
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def fetch_raw_articles(api_url: str = API_URL) -> list[dict]:
    """Follow pagination and return every published article."""
    session = build_session()
    url, params = api_url, {"per_page": PAGE_SIZE}
    articles: dict[int, dict] = {}
    while url:
        response = session.get(url, params=params, timeout=TIMEOUT_SECONDS)
        response.raise_for_status()
        data = response.json()
        for item in data["articles"]:
            if not item.get("draft") and item.get("body"):
                articles[item["id"]] = item
        log.info("Fetched page %s/%s", data.get("page"), data.get("page_count"))
        # next_page already contains the query string
        url, params = data.get("next_page"), None
    return list(articles.values())


def clean_html(html: str) -> BeautifulSoup:
    """Remove page noise and turn embedded videos into plain links."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(NOISE_TAGS):
        tag.decompose()

    for frame in soup("iframe"):
        src = frame.get("src")
        if not src:
            frame.decompose()
            continue
        paragraph = soup.new_tag("p")
        link = soup.new_tag("a", href=f"https:{src}" if src.startswith("//") else src)
        link.string = frame.get("title") or "Embedded video"
        paragraph.append(link)
        frame.replace_with(paragraph)

    # Inline base64 images would bloat the files and the embeddings
    for image in soup("img", src=re.compile(r"^data:")):
        image.decompose()

    for tag in soup(PRUNE_IF_EMPTY):
        if not tag.get_text(strip=True) and not tag.find("img"):
            tag.unwrap()
    return soup


def tidy_markdown(text: str) -> str:
    """Trim trailing spaces and repeated blank lines, leaving code blocks untouched."""
    lines: list[str] = []
    in_code = False
    for line in text.replace("\u00a0", " ").replace("\u200b", "").splitlines():
        if line.lstrip().startswith("```"):
            in_code = not in_code
        elif not in_code:
            line = line.rstrip()
            if not line and lines and not lines[-1]:
                continue
        lines.append(line)
    return "\n".join(lines).strip()


def to_article(raw: dict) -> Article:
    """Convert one Zendesk article into an Article with Markdown content."""
    body = markdownify(
        str(clean_html(raw["body"])),
        heading_style="ATX",
        bullets="-",
        escape_underscores=False,
        table_infer_header=True,
    )
    title, url = raw["title"].strip(), raw["html_url"]
    return Article(
        id=str(raw["id"]),
        title=title,
        url=url,
        slug=url.rstrip("/").split("/")[-1].lower(),
        markdown=f"# {title}\n\nArticle URL: {url}\n\n{tidy_markdown(body)}\n",
    )


def scrape(output_dir: Path = OUTPUT_DIR) -> list[Article]:
    """Fetch all articles, write one .md file per article, and return them."""
    articles = [to_article(raw) for raw in fetch_raw_articles()]
    output_dir.mkdir(parents=True, exist_ok=True)
    # Drop files from earlier runs so removed articles do not linger
    for old_file in output_dir.glob("*.md"):
        old_file.unlink()
    for article in articles:
        (output_dir / f"{article.slug}.md").write_text(article.markdown, encoding="utf-8")
    log.info("Saved %d articles to %s/", len(articles), output_dir)
    return articles


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    scrape()