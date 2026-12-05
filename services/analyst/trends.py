"""Monthly series and the rising / flat / saturated rule. Pure arithmetic, no model."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from services.analyst.cards import CardView
from shared.schemas.analysis import MonthPoint, TrendLabel


@dataclass(frozen=True)
class TrendRules:
    months: int = 12  # length of the reported series
    window: int = 3  # compare the last N months with the N before
    min_cards: int = 20  # fewer cards: insufficient_data
    min_active_months: int = 4  # fewer months with any record: insufficient_data
    min_window_mentions: int = 100  # each compared window needs this many dated records overall
    rising_growth: float = 0.25  # growth at or above this is rising
    flat_band: float = 0.10  # a crowded niche growing no faster than this is saturated
    saturated_cards: int = 60  # "crowded" means at least this many cards


def month_key(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def _shift(key: str, by: int) -> str:
    year, month = int(key[:4]), int(key[5:])
    index = year * 12 + (month - 1) + by
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def newest_month(cards: Iterable[CardView]) -> str | None:
    """The last *complete* month of data: the newest month, or the one before if it just began."""
    days = [d for c in cards for d in c.mentions]
    if not days:
        return None
    newest = max(days)
    key = month_key(newest)
    return key if newest.day >= 25 else _shift(key, -1)


def monthly_series(cards: list[CardView], anchor: str, months: int) -> list[MonthPoint]:
    """The last ``months`` months up to ``anchor`` (the newest month in the whole dataset)."""
    mentions: Counter[str] = Counter()
    launches: Counter[str] = Counter()
    for card in cards:
        mentions.update(month_key(d) for d in card.mentions)
        if card.mentions:
            launches[month_key(min(card.mentions))] += 1
    keys = [_shift(anchor, -i) for i in range(months - 1, -1, -1)]
    return [MonthPoint(month=k, mentions=mentions[k], launches=launches[k]) for k in keys]


def classify(
    series: list[MonthPoint], overall: list[MonthPoint], card_count: int, rules: TrendRules
) -> tuple[TrendLabel, float | None]:
    """Growth is the change in the niche's *share* of all dated records between two windows.

    Using the share, not raw counts, stops a burst of collection (many records fetched in one
    month) from looking like a rising niche. Without enough records overall in both windows
    the answer is ``insufficient_data``, never a guess.
    """
    active = sum(1 for p in series if p.mentions)
    if card_count < rules.min_cards or active < rules.min_active_months:
        return "insufficient_data", None
    w = rules.window
    recent, prior = (sum(p.mentions for p in s) for s in (series[-w:], series[-2 * w : -w]))
    all_recent, all_prior = (
        sum(p.mentions for p in s) for s in (overall[-w:], overall[-2 * w : -w])
    )
    if min(all_recent, all_prior) < rules.min_window_mentions:
        return "insufficient_data", None
    share_now, share_before = recent / all_recent, prior / all_prior
    growth = round((share_now - share_before) / (share_before + 1 / all_prior), 3)
    if growth >= rules.rising_growth:
        return "rising", growth
    if card_count >= rules.saturated_cards and growth <= rules.flat_band:
        return "saturated", growth
    return "flat", growth
