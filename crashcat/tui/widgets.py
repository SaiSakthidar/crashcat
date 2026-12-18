"""Small rendering helpers shared by the screens."""
from __future__ import annotations

from rich.text import Text

STATUS_STYLE = {
    "new": ("✚ new", "bold #4ade80"),
    "ongoing": ("● ongoing", "bold #fbbf24"),
    "back": ("↻ back", "bold #e879f9"),
    "quiet": ("○ quiet", "#6b7280"),
}
BLOCKS = "▁▂▃▄▅▆▇█"


def cell(value: object) -> Text:
    """Data from report files as a literal cell: never parsed as Rich markup."""
    return Text(str(value))


def status_badge(status: str) -> Text:
    label, style = STATUS_STYLE.get(status, (status, ""))
    return Text(label, style=style)


def sparkline(values: list[int]) -> Text:
    if not values:
        return Text("")
    top = max(values) or 1
    chars = "".join(" " if v == 0 else BLOCKS[min(len(BLOCKS) - 1, round(v / top * (len(BLOCKS) - 1)))]
                    for v in values)
    return Text(chars, style="#ff6b35")


def releases_label(releases: list[str]) -> str:
    if len(releases) <= 2:
        return ", ".join(releases)
    return f"{releases[0]} → {releases[-1]}"


def plural(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"
