"""Escape text, build elements and format numbers for the pages."""

from __future__ import annotations

import html
from collections.abc import Iterable

VOID = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "source",
        "track",
        "wbr",
    }
)
EMPTY_SVG = frozenset(
    {
        "circle",
        "ellipse",
        "line",
        "path",
        "polygon",
        "polyline",
        "rect",
        "stop",
        "use",
    }
)
MISSING = "not recorded"


class Safe(str):
    """HTML assembled from escaped parts, placed into a page as it is."""


def raw(markup_text: str) -> Safe:
    """Mark a string as HTML that is already escaped."""
    return Safe(markup_text)


def esc(value: object) -> Safe:
    """Escape text for use in an element or an attribute value."""
    return Safe(html.escape(str(value), quote=True))


def join(parts: Iterable[object], sep: str = "") -> Safe:
    """Join parts, escaping each one that is still plain text."""
    return Safe(sep.join(_html_of(part) for part in parts))


def tag(element: str, /, *children: object, **attrs: object) -> Safe:
    """Build one element from escaped text, nested elements and attributes."""
    attributes = "".join(
        _attr(key, value)
        for key, value in attrs.items()
        if value is not None and value is not False
    )
    opening = f"<{element}{attributes}>"
    if element in VOID:
        return Safe(opening)
    if not children and element in EMPTY_SVG:
        return Safe(f"<{element}{attributes} />")
    return Safe(f"{opening}{join(children)}</{element}>")


def page(title: str, body: Safe, css: str, footer: object = "") -> str:
    """One HTML document. ``css`` is the stylesheet path relative to the page."""
    document = tag(
        "html",
        tag(
            "head",
            tag("meta", charset="utf-8"),
            tag("meta", name="viewport", content="width=device-width, initial-scale=1"),
            tag("title", title),
            tag("link", rel="stylesheet", href=css),
        ),
        tag("body", body, tag("footer", "Built from ", footer) if footer else ""),
        lang="en",
    )
    return "<!doctype html>\n" + str(document)


def num(value: object, placeholder: str = MISSING) -> str:
    """At most two decimals and no trailing zeros: 22.53, 10, 8.82."""
    if value is None:
        return placeholder
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def score(value: float) -> str:
    """One decimal, the way the judge writes a score."""
    return f"{value:.1f}"


def thousands(value: int | None, placeholder: str = MISSING) -> str:
    """Whole numbers with grouped thousands."""
    return placeholder if value is None else f"{value:,}"


def percent(value: float | None, placeholder: str = MISSING) -> str:
    """One decimal and a percent sign."""
    return placeholder if value is None else f"{value:.1f}%"


def _attr(key: str, value: object) -> str:
    name = key.rstrip("_").replace("_", "-")
    if value is True:
        return f" {name}"
    if isinstance(value, (list, tuple)):
        value = " ".join(str(item) for item in value if item)
    return f' {name}="{esc(value)}"'


def _html_of(part: object) -> str:
    return str(part) if isinstance(part, Safe) else str(esc(part))
