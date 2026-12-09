"""Inline SVG charts: a score bar, a token bar and a score-by-tokens scatter."""

from __future__ import annotations

import math
from collections.abc import Sequence

from markup import Safe, num, score, tag, thousands
from model import Efficiency, Run

BAR_LENGTH = 100
TOKEN_LENGTH = 1000
SCATTER_SIZE = (560, 320)
MARGIN = {"left": 48, "top": 16, "right": 16, "bottom": 36}
POINT_RADIUS = 5
LABEL_GAP = 9
LABEL_CHAR_WIDTH = 6.2
PARTS = (
    ("uncached", "uncached input"),
    ("cached", "cached input"),
    ("output", "output"),
)
SCORE_TICKS = (0, 25, 50, 75, 100)


def score_bar(run: Run) -> Safe:
    """A 100-point track. The points each tier earned form one segment."""
    earned = [tier for tier in run.tiers if tier.points]
    title = f"{num(run.score)} of 100: " + ", ".join(
        f"{tier.label} {num(tier.points)}" for tier in earned
    )
    segments, offset = [], 0.0
    for tier in earned:
        segments.append(
            tag(
                "rect",
                class_="earned",
                data_tier=str(tier.number),
                x=num(offset),
                y="0",
                width=num(tier.points),
                height="10",
            )
        )
        offset += tier.points
    return _bar(
        f"0 0 {BAR_LENGTH} 10",
        "bar-score",
        tag("title", title),
        tag("rect", class_="track", x="0", y="0", width=str(BAR_LENGTH), height="10"),
        *segments,
    )


def token_bar(efficiency: Efficiency, scale: int | None) -> Safe:
    """Token composition, drawn so that ``scale`` tokens fill the track."""
    track = tag(
        "rect", class_="track", x="0", y="0", width=str(TOKEN_LENGTH), height="10"
    )
    composition = efficiency.composition
    if composition is None or not scale:
        return _bar(
            f"0 0 {TOKEN_LENGTH} 10",
            "bar-tokens",
            tag("title", "token composition not recorded"),
            track,
        )
    total = sum(efficiency.parts)
    title = f"{thousands(total)} tokens: " + ", ".join(
        f"{share * 100:.1f}% {label}" for (_, label), share in zip(PARTS, composition)
    )
    parts, offset = [], 0.0
    for (name, _), share in zip(PARTS, composition):
        width = TOKEN_LENGTH * (total / scale) * share
        parts.append(
            tag(
                "rect",
                class_=f"tokens tokens-{name}",
                data_part=name,
                x=num(offset),
                y="0",
                width=num(width),
                height="10",
            )
        )
        offset += width
    return _bar(
        f"0 0 {TOKEN_LENGTH} 10", "bar-tokens", tag("title", title), track, *parts
    )


def scatter(runs: Sequence[Run]) -> Safe:
    """Score against total tokens, one point per run that recorded a count."""
    counted = sorted(
        (run for run in runs if run.efficiency.total_tokens),
        key=lambda run: run.efficiency.total_tokens,
    )
    title = (
        f"Score by total tokens, {len(counted)}"
        f" {'run' if len(counted) == 1 else 'runs'}"
    )
    if not counted:
        title = "No run recorded a token count"
    box = _box(max((run.efficiency.total_tokens for run in counted), default=1))
    return tag(
        "svg",
        tag("title", title),
        *_frame(box) if counted else tag("text", title, class_="chart-empty", x="280", y="150"),
        *[_point(run, box) for run in counted],
        class_="chart chart-scatter",
        viewBox=f"0 0 {SCATTER_SIZE[0]} {SCATTER_SIZE[1]}",
        role="img",
    )


def _bar(view_box: str, kind: str, *children: object) -> Safe:
    return tag(
        "svg",
        *children,
        class_=f"bar {kind}",
        viewBox=view_box,
        preserveAspectRatio="none",
        role="img",
    )


def _box(most_tokens: int) -> tuple[int, int, int, int, float]:
    """Edges of the plot area and the largest token count on its axis."""
    width, height = SCATTER_SIZE
    left, top = MARGIN["left"], MARGIN["top"]
    right, bottom = width - MARGIN["right"], height - MARGIN["bottom"]
    return left, top, right, bottom, _nice_upper(most_tokens)


def _x(box: tuple, tokens: float) -> float:
    left, _, right, _, upper = box
    return left + (right - left) * tokens / upper


def _y(box: tuple, points: float) -> float:
    _, top, _, bottom, _ = box
    return top + (bottom - top) * (100 - points) / 100


def _frame(box: tuple) -> list[Safe]:
    """Axes, gridlines and tick labels."""
    left, top, right, bottom, upper = box
    frame = [
        tag(
            "line",
            class_="axis",
            x1=str(left),
            x2=str(left),
            y1=str(top),
            y2=str(bottom),
        ),
        tag(
            "line",
            class_="axis",
            x1=str(left),
            x2=str(right),
            y1=str(bottom),
            y2=str(bottom),
        ),
    ]
    for tick in SCORE_TICKS:
        y = num(_y(box, tick))
        frame.append(
            tag("line", class_="grid", x1=str(left), x2=str(right), y1=y, y2=y)
        )
        frame.append(
            tag(
                "text",
                str(tick),
                x=str(left - 8),
                y=num(_y(box, tick) + 4),
                class_="tick tick-score",
                text_anchor="end",
            )
        )
    step = _nice_step(upper)
    for n in range(int(round(upper / step)) + 1):
        frame.append(
            tag(
                "text",
                _tokens_label(n * step),
                x=num(_x(box, n * step)),
                y=str(bottom + 20),
                class_="tick tick-tokens",
                text_anchor="middle",
            )
        )
    return frame


def _point(run: Run, box: tuple) -> Safe:
    tokens = run.efficiency.total_tokens
    x, y = _x(box, tokens), _y(box, run.score)
    fits_right = x + LABEL_GAP + LABEL_CHAR_WIDTH * len(run.name) <= box[2]
    label_x, anchor = (x + LABEL_GAP, "start") if fits_right else (x - LABEL_GAP, "end")
    title = f"{run.name}: {score(run.score)} at {thousands(tokens)} tokens"
    return tag(
        "g",
        tag(
            "circle",
            tag("title", title),
            cx=num(x),
            cy=num(y),
            r=str(POINT_RADIUS),
            data_run=run.name,
        ),
        tag(
            "text",
            run.name,
            x=num(label_x),
            y=num(y + 4),
            class_="point-label",
            text_anchor=anchor,
        ),
        class_="point",
    )


def _nice_upper(value: float) -> float:
    return math.ceil(value / _nice_step(value)) * _nice_step(value)


def _nice_step(value: float) -> float:
    """A 1, 2 or 5 times a power of ten that gives about five ticks."""
    magnitude = 10 ** math.floor(math.log10(value / 4))
    for multiple in (1, 2, 5, 10):
        if value / (multiple * magnitude) <= 5:
            return multiple * magnitude
    return 10 * magnitude


def _tokens_label(tokens: float) -> str:
    if tokens >= 1_000_000:
        return f"{num(tokens / 1_000_000)}M"
    if tokens >= 1_000:
        return f"{num(tokens / 1_000)}k"
    return num(tokens)
