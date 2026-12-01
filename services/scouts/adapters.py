"""Source-specific scouts: which M5 requests to make and how to normalize each item.

Adapters never touch the network. They yield ``FetchRequest`` objects for M5 and turn the
sanitized JSON M5 returns into ``ScoutRecord`` objects. Items that fail validation are rejected
and counted, never repaired with invented values.
"""

import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from pydantic import ValidationError

from shared.schemas.kb import FetchRequest, ScoutRecord, Source


@dataclass
class Cursor:
    """Where incremental collection resumes. ``since`` is the newest publication already held."""

    since: datetime | None = None
    query: str | None = None


class Page(Protocol):
    def __call__(self, data: object) -> tuple[list[Any], bool]: ...


class Scout(Protocol):
    source: Source

    def requests(self, cursor: Cursor) -> Iterator[FetchRequest]: ...
    def items(self, data: object) -> list[Any]: ...
    def normalize(self, item: Any, fetched_at: datetime) -> ScoutRecord | None: ...
    def older_than_cursor(self, record: ScoutRecord, cursor: Cursor) -> bool: ...


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _build(**fields: Any) -> ScoutRecord | None:
    try:
        return ScoutRecord(**fields)
    except ValidationError:
        return None


def _older(record: ScoutRecord, cursor: Cursor) -> bool:
    return bool(cursor.since and record.published_at and record.published_at <= cursor.since)


_TAG = re.compile(r"[^a-z0-9_.:-]+")


def _tags(values: object) -> list[str]:
    if not isinstance(values, list):
        return []
    tags = []
    for value in values[:20]:
        if isinstance(value, str):
            tag = _TAG.sub("-", value.lower()).strip("-")[:64]
            if tag and tag[0].isalnum():
                tags.append(tag)
    return sorted(set(tags))


_SHOW_HN = re.compile(r"^\s*show\s+hn\s*[:\-–]\s*", re.IGNORECASE)


class HackerNewsScout:
    """Show HN posts via the official Algolia HN API, newest first, paged by timestamp."""

    source: Source = "hackernews"

    def __init__(self, page_size: int = 100, min_points: int = 2, max_pages: int = 40) -> None:
        self.page_size = page_size
        self.min_points = min_points
        self.max_pages = max_pages
        self._oldest: int | None = None

    def requests(self, cursor: Cursor) -> Iterator[FetchRequest]:
        if cursor.query:
            yield FetchRequest(
                source="hackernews",
                endpoint="search_show_hn",
                params={"query": cursor.query, "hitsPerPage": min(self.page_size, 50)},
            )
            return
        self._oldest = None
        floor = int(cursor.since.timestamp()) if cursor.since else None
        for _ in range(self.max_pages):
            filters = []
            if self._oldest is not None:
                filters.append(f"created_at_i<{self._oldest}")
            if floor is not None:
                filters.append(f"created_at_i>{floor}")
            params: dict[str, str | int] = {"hitsPerPage": self.page_size, "page": 0}
            if filters:
                params["numericFilters"] = ",".join(filters)
            yield FetchRequest(source="hackernews", endpoint="show_hn_by_date", params=params)

    def items(self, data: object) -> list[Any]:
        hits = data.get("hits") if isinstance(data, Mapping) else None
        if not isinstance(hits, list):
            raise ValueError("unexpected Hacker News payload")
        stamps = [
            h["created_at_i"]
            for h in hits
            if isinstance(h, Mapping) and isinstance(h.get("created_at_i"), int)
        ]
        if stamps:
            self._oldest = min(stamps)
        return hits

    def normalize(self, item: Any, fetched_at: datetime) -> ScoutRecord | None:
        if not isinstance(item, Mapping):
            return None
        points = item.get("points")
        if not isinstance(points, int) or points < self.min_points:
            return None
        object_id = str(item.get("objectID", ""))
        title = _SHOW_HN.sub("", str(item.get("title") or "")).strip()
        project = item.get("url") or None
        return _build(
            source="hackernews",
            source_record_id=f"hn_{object_id}",
            url=f"https://news.ycombinator.com/item?id={object_id}",
            project_url=project,
            title=title,
            summary=str(item.get("story_text") or "")[:4096],
            tags=[],
            published_at=_parse_time(item.get("created_at")),
            fetched_at=fetched_at,
            score=points,
        )

    def older_than_cursor(self, record: ScoutRecord, cursor: Cursor) -> bool:
        return _older(record, cursor)


# Topic queries spread the collection across project domains. Each query returns at most
# 1,000 repositories (GitHub search limit); stars and recency filters keep them meaningful.
GITHUB_TOPICS = (
    "education", "productivity", "developer-tools", "health", "finance", "game",
    "machine-learning", "self-hosted", "accessibility", "sustainability", "e-commerce",
    "social-network", "note-taking", "cli", "iot", "security", "chatbot", "data-visualization",
)  # fmt: skip


class GitHubScout:
    """Public repository metadata via the official REST search API."""

    source: Source = "github"

    def __init__(
        self,
        topics: tuple[str, ...] = GITHUB_TOPICS,
        pages_per_topic: int = 1,
        per_page: int = 60,
        min_stars: int = 20,
        pushed_after: str = "2024-01-01",
    ) -> None:
        self.topics = topics
        self.pages_per_topic = pages_per_topic
        self.per_page = per_page
        self.min_stars = min_stars
        self.pushed_after = pushed_after

    def requests(self, cursor: Cursor) -> Iterator[FetchRequest]:
        if cursor.query:
            yield FetchRequest(
                source="github",
                endpoint="search_repositories",
                params={
                    "q": f"{cursor.query} in:name,description,topics stars:>={self.min_stars}",
                    "sort": "stars",
                    "order": "desc",
                    "per_page": 30,
                },
            )
            return
        since = cursor.since.date().isoformat() if cursor.since else None
        for topic in self.topics:
            qualifier = f"created:>{since}" if since else f"pushed:>{self.pushed_after}"
            for page in range(1, self.pages_per_topic + 1):
                yield FetchRequest(
                    source="github",
                    endpoint="search_repositories",
                    params={
                        "q": f"topic:{topic} stars:>={self.min_stars} {qualifier} fork:false",
                        "sort": "stars",
                        "order": "desc",
                        "per_page": self.per_page,
                        "page": page,
                    },
                )

    def items(self, data: object) -> list[Any]:
        items = data.get("items") if isinstance(data, Mapping) else None
        if not isinstance(items, list):
            raise ValueError("unexpected GitHub payload")
        return items

    def normalize(self, item: Any, fetched_at: datetime) -> ScoutRecord | None:
        if not isinstance(item, Mapping) or item.get("fork") or item.get("archived"):
            return None
        description = str(item.get("description") or "").strip()
        if not description:
            return None  # nothing to describe the idea with
        license_info = item.get("license")
        spdx = license_info.get("spdx_id") if isinstance(license_info, Mapping) else None
        return _build(
            source="github",
            source_record_id=f"gh_{item.get('id')}",
            url=item.get("html_url"),
            project_url=item.get("homepage") or item.get("html_url"),
            title=str(item.get("name") or ""),
            summary=description,
            tags=_tags(item.get("topics")),
            published_at=_parse_time(item.get("created_at")),
            fetched_at=fetched_at,
            score=item.get("stargazers_count")
            if isinstance(item.get("stargazers_count"), int)
            else None,
            license=spdx if isinstance(spdx, str) and spdx != "NOASSERTION" else None,
        )

    def older_than_cursor(self, record: ScoutRecord, cursor: Cursor) -> bool:
        return False  # the created:> qualifier already restricts results


DEVTO_TAGS = ("showdev", "buildinpublic", "sideprojects")


class DevtoScout:
    """DEV.to articles about projects people built, via the official Forem API."""

    source: Source = "devto"

    def __init__(self, tags: tuple[str, ...] = DEVTO_TAGS, pages_per_tag: int = 4) -> None:
        self.tags = tags
        self.pages_per_tag = pages_per_tag

    def requests(self, cursor: Cursor) -> Iterator[FetchRequest]:
        for tag in self.tags:
            for page in range(1, self.pages_per_tag + 1):
                yield FetchRequest(
                    source="devto",
                    endpoint="articles",
                    params={"tag": tag, "per_page": 100, "page": page},
                )

    def items(self, data: object) -> list[Any]:
        if not isinstance(data, list):
            raise ValueError("unexpected DEV.to payload")
        return data

    def normalize(self, item: Any, fetched_at: datetime) -> ScoutRecord | None:
        if not isinstance(item, Mapping) or item.get("type_of") != "article":
            return None
        return _build(
            source="devto",
            source_record_id=f"devto_{item.get('id')}",
            url=item.get("url"),
            project_url=None,
            title=str(item.get("title") or ""),
            summary=str(item.get("description") or "")[:4096],
            tags=_tags(item.get("tag_list")),
            published_at=_parse_time(item.get("published_at")),
            fetched_at=fetched_at,
            score=item.get("public_reactions_count")
            if isinstance(item.get("public_reactions_count"), int)
            else None,
        )

    def older_than_cursor(self, record: ScoutRecord, cursor: Cursor) -> bool:
        return _older(record, cursor)


def build_scout(source: Source) -> Scout:
    scouts: dict[Source, Scout] = {
        "hackernews": HackerNewsScout(),
        "github": GitHubScout(),
        "devto": DevtoScout(),
    }
    return scouts[source]
