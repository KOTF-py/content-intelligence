"""HTML content parser — extracts structured content from web pages."""

import hashlib
import logging
import re
from dataclasses import dataclass
from typing import Any

from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)


@dataclass
class ParsedPage:
    url: str
    title: str
    content: str
    headings: list[dict[str, Any]]
    word_count: int
    content_hash: str
    published_at: str | None = None
    meta_description: str | None = None
    author: str | None = None


REMOVE_TAGS = {"script", "style", "nav", "footer", "header", "aside", "form", "iframe", "noscript"}


def parse_html(html: str, url: str = "") -> ParsedPage:
    """Parse raw HTML into structured content preserving heading hierarchy."""
    soup = BeautifulSoup(html, "lxml")

    for tag in soup.find_all(REMOVE_TAGS):
        tag.decompose()

    title = ""
    title_tag = soup.find("title")
    if title_tag:
        title = title_tag.get_text(strip=True)
    og_title = soup.find("meta", attrs={"property": "og:title"})
    if og_title and og_title.get("content"):
        title = og_title["content"]

    meta_desc = None
    desc_tag = soup.find("meta", attrs={"name": "description"})
    if desc_tag and desc_tag.get("content"):
        meta_desc = desc_tag["content"]

    author = None
    author_tag = soup.find("meta", attrs={"name": "author"})
    if author_tag and author_tag.get("content"):
        author = author_tag["content"]

    published_at = None
    for attr in ["article:published_time", "datePublished", "date"]:
        date_tag = soup.find("meta", attrs={"property": attr}) or soup.find("meta", attrs={"name": attr})
        if date_tag and date_tag.get("content"):
            published_at = date_tag["content"]
            break
    if not published_at:
        time_tag = soup.find("time", attrs={"datetime": True})
        if time_tag:
            published_at = time_tag["datetime"]

    main = soup.find("main") or soup.find("article") or soup.find("body")
    heading_root = main or soup

    headings: list[dict[str, Any]] = []
    for position, tag in enumerate(heading_root.find_all(["h1", "h2", "h3", "h4", "h5", "h6"])):
        level = int(tag.name[1])
        text = tag.get_text(strip=True)
        if text:
            headings.append({"level": level, "text": text, "position": position})

    content = main.get_text(separator="\n", strip=True) if main else ""
    content = re.sub(r"\n{3,}", "\n\n", content)

    word_count = len(content.split())
    content_hash = hashlib.sha256(content.encode()).hexdigest()

    return ParsedPage(
        url=url,
        title=title,
        content=content,
        headings=headings,
        word_count=word_count,
        content_hash=content_hash,
        published_at=published_at,
        meta_description=meta_desc,
        author=author,
    )
