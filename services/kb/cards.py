"""Pure M6i stages: clean, canonicalize, identify, classify and chunk. No I/O here."""

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from services.tools.sanitize import clean_text
from shared.schemas.kb import ScoutRecord, Source

# A record's public page must live on its platform. Anything else is rejected as poisoned.
SOURCE_HOSTS: dict[Source, frozenset[str]] = {
    "hackernews": frozenset({"news.ycombinator.com"}),
    "github": frozenset({"github.com"}),
    "devto": frozenset({"dev.to"}),
}

# Hosts whose root or profile pages are shared by many projects and never identify one.
SHARED_HOSTS = frozenset(
    {
        "github.com", "gitlab.com", "twitter.com", "x.com", "youtube.com", "youtu.be",
        "medium.com", "dev.to", "news.ycombinator.com", "linkedin.com", "reddit.com",
        "producthunt.com", "substack.com", "google.com", "docs.google.com", "apps.apple.com",
        "play.google.com", "chromewebstore.google.com", "huggingface.co", "npmjs.com", "pypi.org",
    }
)  # fmt: skip
_TRACKING = re.compile(r"^(utm_.*|ref|ref_src|source|fbclid|gclid|mc_cid|mc_eid|s|si)$")


def canonical_url(raw: str) -> str | None:
    """Normalize a URL so that trivial variants of the same page compare equal."""
    try:
        parts = urlsplit(raw.strip())
    except ValueError:
        return None
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        return None
    host = parts.hostname.lower().removeprefix("www.").removeprefix("m.")
    path = re.sub(r"/{2,}", "/", parts.path).rstrip("/")
    if host == "github.com":
        segments = [s for s in path.lower().split("/") if s][:2]
        if len(segments) == 2:
            segments[1] = segments[1].removesuffix(".git")
        path = "/" + "/".join(segments) if segments else ""
    query = urlencode(sorted((k, v) for k, v in parse_qsl(parts.query) if not _TRACKING.match(k)))
    return urlunsplit(("https", host, path, query, ""))


def identifies_project(url: str) -> bool:
    """A canonical URL identifies one project unless it is the bare root of a shared host."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    path = parts.path.strip("/")
    if host == "github.com":
        return path.count("/") == 1  # exactly owner/repo
    if host in PROFILE_HOSTS:
        return False  # people's profiles and posts, not projects
    if host in SHARED_HOSTS:
        return bool(path)  # e.g. a store listing or package page
    return True


PROFILE_HOSTS = frozenset({"twitter.com", "x.com", "linkedin.com", "youtube.com", "youtu.be"})


def normalize_text(value: str, limit: int = 4000) -> str:
    text, _ = clean_text(value)
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def identity_keys(record: ScoutRecord) -> list[str]:
    """Keys under which this record's project is known. Shared keys merge records into a card."""
    keys = []
    own = canonical_url(str(record.url))
    if own:
        keys.append(f"url:{own}")
    if record.project_url is not None:
        project = canonical_url(str(record.project_url))
        if project and project != own and identifies_project(project):
            keys.append(f"url:{project}")
    if record.source == "github" and own:
        keys.append(f"url:{own}")  # the repository page itself identifies the project
    summary = normalize_text(record.summary).lower()
    if len(summary) >= 80:  # exact republished text, ignoring very short blurbs
        digest = hashlib.sha256(f"{normalize_text(record.title).lower()}|{summary}".encode())
        keys.append(f"text:{digest.hexdigest()[:24]}")
    return list(dict.fromkeys(keys))


def card_id_for(primary_key: str) -> str:
    return "card_" + hashlib.sha256(primary_key.encode()).hexdigest()[:16]


def primary_key(record: ScoutRecord, keys: list[str]) -> str:
    """The project URL when one identifies the project, otherwise the record's own page."""
    url_keys = [k for k in keys if k.startswith("url:")]
    if record.source != "github" and len(url_keys) > 1:
        return url_keys[1]
    return url_keys[0] if url_keys else keys[0]


# Provisional niche taxonomy for filtering. M7 replaces this with learned clusters later.
NICHES: dict[str, tuple[str, ...]] = {
    "education": ("education", "learn", "student", "teach", "course", "school", "tutor",
                  "flashcard", "quiz", "study", "university", "exam", "lecture"),
    "devtools": ("developer", "devtool", "cli", "api", "sdk", "debug", "compiler", "ide",
                 "git", "testing", "framework", "library", "terminal", "code", "deploy"),
    "ai_ml": ("ai", "llm", "machine-learning", "gpt", "model", "neural", "agent", "rag",
              "embedding", "deep-learning", "chatbot", "openai", "inference"),
    "productivity": ("productivity", "todo", "task", "notes", "note-taking", "calendar",
                     "workflow", "automation", "focus", "habit", "time-tracking"),
    "health": ("health", "fitness", "medical", "mental", "sleep", "workout", "diet",
               "nutrition", "therapy", "wellness", "patient"),
    "finance": ("finance", "budget", "money", "invoice", "accounting", "expense",
                "payment", "crypto", "trading", "invest", "bank", "tax"),
    "games": ("game", "games", "gaming", "puzzle", "multiplayer", "gamedev", "chess"),
    "social": ("social", "community", "chat", "forum", "dating", "messaging", "network"),
    "ecommerce": ("e-commerce", "ecommerce", "shop", "store", "marketplace", "seller",
                  "inventory", "checkout"),
    "security": ("security", "privacy", "encryption", "password", "auth", "vulnerability",
                 "malware", "vpn"),
    "data": ("data", "analytics", "dashboard", "visualization", "database", "sql", "etl",
             "spreadsheet", "data-visualization"),
    "iot_hardware": ("iot", "hardware", "arduino", "raspberry", "sensor", "embedded",
                     "esp32", "robot", "3d-printing"),
    "media": ("video", "music", "audio", "podcast", "photo", "image", "streaming", "editor",
              "design"),
    "self_hosted": ("self-hosted", "selfhosted", "homelab", "open-source", "docker"),
    "sustainability": ("climate", "sustainability", "energy", "carbon", "environment",
                       "recycling", "solar"),
    "accessibility": ("accessibility", "a11y", "screen-reader", "disability", "blind"),
}  # fmt: skip
_WORD = re.compile(r"[a-z0-9][a-z0-9+#.-]*")


def classify_niches(title: str, summary: str, tags: list[str]) -> list[str]:
    words = set(_WORD.findall(f"{title} {summary}".lower())) | set(tags)
    words |= {w[:-1] for w in words if len(w) > 3 and w.endswith("s")}  # plain plurals
    found = [name for name, terms in NICHES.items() if words & set(terms)]
    return found or ["other"]


@dataclass
class Chunk:
    index: int
    text: str


def chunk_text(text: str, size: int = 900, overlap: int = 150, max_chunks: int = 4) -> list[Chunk]:
    """Split on sentence-ish boundaries into overlapping windows. Most cards fit in one chunk."""
    if len(text) <= size:
        return [Chunk(0, text)]
    chunks: list[Chunk] = []
    start = 0
    while start < len(text) and len(chunks) < max_chunks:
        end = min(start + size, len(text))
        if end < len(text):
            cut = max(text.rfind(". ", start, end), text.rfind(" ", start, end))
            end = cut + 1 if cut > start + size // 2 else end
        chunks.append(Chunk(len(chunks), text[start:end].strip()))
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return chunks


def card_body(name: str, summaries: list[str], tags: list[str]) -> str:
    """The text that is chunked, embedded and indexed for one card."""
    parts = [name] + [s for s in summaries if s]
    if tags:
        parts.append("Tags: " + ", ".join(sorted(tags)[:15]))
    return ". ".join(p.rstrip(". ") for p in parts)


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()
