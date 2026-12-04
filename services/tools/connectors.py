"""Allow-listed connectors. Every outbound request M5 can make is described here.

Callers name a source and an endpoint and pass parameters. M5 builds the URL itself from a fixed
scheme, host and path, so no caller can make it fetch an arbitrary address.
"""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from urllib.parse import urlencode

from shared.schemas.kb import Source


class InvalidParams(Exception):
    pass


Validator = Callable[[object], str]


def integer(low: int, high: int) -> Validator:
    def check(value: object) -> str:
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise InvalidParams(f"expected an integer in [{low}, {high}]")
        return str(value)

    return check


def pattern(regex: str) -> Validator:
    compiled = re.compile(regex)

    def check(value: object) -> str:
        if not isinstance(value, str) or not compiled.fullmatch(value):
            raise InvalidParams("value has an unexpected format")
        return value

    return check


def choice(*options: str) -> Validator:
    def check(value: object) -> str:
        if value not in options:
            raise InvalidParams(f"expected one of {', '.join(options)}")
        return str(value)

    return check


SEARCH_TEXT = r"[\w .,:+#'\"/()-]{1,200}"


@dataclass(frozen=True)
class Endpoint:
    path: str
    params: Mapping[str, Validator]
    fixed: Mapping[str, str] = field(default_factory=dict)
    required: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Connector:
    source: Source
    host: str
    endpoints: Mapping[str, Endpoint]
    min_interval_seconds: float  # spacing between requests to this host
    daily_quota: int
    cache_ttl_seconds: int
    headers: Mapping[str, str] = field(default_factory=dict)
    token_env: str | None = None  # optional credential, read from the environment only

    def url(self, endpoint: str, params: Mapping[str, object]) -> str:
        spec = self.endpoints.get(endpoint)
        if spec is None:
            raise KeyError(endpoint)
        unknown = set(params) - set(spec.params)
        if unknown:
            raise InvalidParams(f"unsupported parameter(s): {', '.join(sorted(unknown))}")
        missing = spec.required - set(params)
        if missing:
            raise InvalidParams(f"missing parameter(s): {', '.join(sorted(missing))}")
        query = dict(spec.fixed)
        for name, value in sorted(params.items()):
            query[name] = spec.params[name](value)
        suffix = f"?{urlencode(query)}" if query else ""
        return f"https://{self.host}{spec.path}{suffix}"


CONNECTORS: dict[Source, Connector] = {
    # Official Hacker News search API (Algolia). Show HN posts describe real projects.
    "hackernews": Connector(
        source="hackernews",
        host="hn.algolia.com",
        endpoints={
            "show_hn_by_date": Endpoint(
                "/api/v1/search_by_date",
                {
                    "hitsPerPage": integer(1, 100),
                    "page": integer(0, 50),
                    "numericFilters": pattern(
                        r"created_at_i[<>]=?\d{1,12}(,created_at_i[<>]=?\d{1,12})?"
                    ),
                },
                fixed={"tags": "show_hn"},
            ),
            "search_show_hn": Endpoint(
                "/api/v1/search",
                {"query": pattern(SEARCH_TEXT), "hitsPerPage": integer(1, 50)},
                fixed={"tags": "show_hn"},
                required=frozenset({"query"}),
            ),
        },
        min_interval_seconds=1.0,
        daily_quota=5000,
        cache_ttl_seconds=600,
    ),
    # Official GitHub REST API. Unauthenticated search allows 10 requests a minute.
    "github": Connector(
        source="github",
        host="api.github.com",
        endpoints={
            "search_repositories": Endpoint(
                "/search/repositories",
                {
                    "q": pattern(r"[\w .:+#<>=*\"/-]{1,256}"),
                    "sort": choice("stars", "updated"),
                    "order": choice("desc", "asc"),
                    "per_page": integer(1, 100),
                    "page": integer(1, 10),
                },
                required=frozenset({"q"}),
            ),
        },
        min_interval_seconds=6.5,
        daily_quota=1200,
        cache_ttl_seconds=3600,
        headers={"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"},
        token_env="IDEAXIS_TOOLS_GITHUB_TOKEN",
    ),
    # Official Forem (DEV.to) API. Public article listings need no key.
    "devto": Connector(
        source="devto",
        host="dev.to",
        endpoints={
            "articles": Endpoint(
                "/api/articles",
                {
                    "tag": choice(
                        "showdev", "buildinpublic", "sideprojects", "opensource", "startup"
                    ),
                    "per_page": integer(1, 100),
                    "page": integer(1, 100),
                },
                required=frozenset({"tag"}),
            ),
        },
        min_interval_seconds=1.0,
        daily_quota=3000,
        cache_ttl_seconds=1800,
    ),
}

ALLOWED_HOSTS = frozenset(connector.host for connector in CONNECTORS.values())
