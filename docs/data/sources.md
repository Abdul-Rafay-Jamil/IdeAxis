# Data sources (M4/M5)

Approved by Momin on 2026-12-02. All access goes through M5 (`services/tools/connectors.py`),
which fixes the host, path and allowed parameters of every request.

| Source | Access method (M5 endpoint) | Credential | Fields kept | Rate limit applied | Retention |
| --- | --- | --- | --- | --- | --- |
| Hacker News (Show HN) | Official Algolia HN Search API, `hn.algolia.com/api/v1/search_by_date?tags=show_hn` (`show_hn_by_date`, `search_show_hn`) | None | Item id, title, linked project URL, short post text, points, date | ≥1 s between requests, 5,000/day cap, 10 min cache | Short public text, public URLs and metadata. Source and URL are kept on every card. |
| GitHub | Official REST API, `api.github.com/search/repositories` (`search_repositories`) | None. Optional no-scope token via `IDEAXIS_TOOLS_GITHUB_TOKEN` | Repo id, name, description, topics, stars, licence SPDX id, created date, homepage | ≥6.5 s between requests (unauthenticated search allows 10/min), 1,200/day cap, 1 h cache, honours `Retry-After` and `X-RateLimit-*` | Public repository metadata only, no code, no user data |
| DEV.to | Official Forem API, `dev.to/api/articles?tag=…` (`articles`). Tags: `showdev`, `buildinpublic`, `sideprojects`, `opensource`, `startup` | None | Article id, title, description (author's summary), tags, reactions, date, URL | ≥1 s between requests, 3,000/day cap, 30 min cache | Title and short description only, not article bodies |

## What we checked (2026-12-01/02)

- Each API answered an unauthenticated sample request with HTTP 200 and the documented JSON.
- `robots.txt`: `hn.algolia.com` and `api.github.com` return 404, so no restrictions apply.
  `dev.to/robots.txt` does not disallow `/api/`. M5 re-checks robots.txt for every host
  (cached for 24 h) and refuses disallowed paths.
- Requests identify the project honestly: `IdeAxis-StudentProject/1.0 (FAST-NUCES coursework; +repo URL)`.
- No logins, no scraping of HTML pages, no private data. Only fields an idea card needs are kept.
- Rate limits are real. During the second GitHub collection pass, GitHub returned a rate-limit
  response on the 16th search request. M5 reported `rate_limited` and the scout stopped cleanly
  with the 819 records it had. This is recorded in the [evidence](../../evidence/batch-3c.md).

## Licensing and retention notes (for human confirmation)

- The content belongs to its authors. We store short public excerpts (titles, descriptions,
  short Show HN text) with the original URL so every card credits and links its source, as
  Project Guide §5 requires. Article bodies and source code are never stored.
- GitHub records keep the repository's SPDX licence id where one is declared.
- The raw records and the embedded snapshot are kept **outside Git**, on the developer drive
  and deployment volumes. Only the snapshot manifest (counts, checksums) is committed. Do not
  publish the snapshot file without re-reading each platform's current terms.
- **Public repository, so nothing third-party is republished.** The repository is public. The
  committed grading sheets (`eval/retrieval/*.csv`, `candidates.md`, `extra-candidates.md`)
  therefore keep only identifiers: card id, title, source, date, URL and the grade. The
  `text` column (excerpts of up to 500 characters) is blank and a test fails if it is filled.
  Reviewers restore the excerpts from the permitted local snapshot with
  `python -m scripts.eval_fill_text --out <folder outside the repo>`. **Unresolved:** whether
  the platforms' terms allow republishing excerpts or the snapshot in a public repository or
  release. Until a human confirms that, neither goes into Git, a release asset or a CI cache.
- **Human task:** Momin and Rafay should each skim the current API terms of the three platforms
  once and tick this box in the PR: [ ] terms re-read by a human.
