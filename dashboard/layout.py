"""The shell every page shares, plus sections, tables, badges and checks."""

from __future__ import annotations

from collections.abc import Sequence

from markup import Safe, join, page, tag

SITE = "benchmark"
NOT_RUN = "not run"


def shell(
    title: str,
    main: Safe,
    nav: Sequence[tuple[str, str]],
    depth: int = 0,
    footer: str = "",
) -> str:
    """A full page. Pages under ``runs/`` pass ``depth=1`` for relative links."""
    up = "../" * depth
    links = [tag("li", tag("a", label, href=href)) for label, href in nav]
    header = tag(
        "header",
        tag("p", tag("a", SITE, href=f"{up}index.html"), class_="site-title"),
        tag("nav", tag("ul", *links), aria_label="Sections"),
        class_="site-header",
    )
    body = join(
        [
            tag("a", "Skip to content", href="#main", class_="skip"),
            header,
            tag("main", main, id="main"),
        ],
        sep="\n",
    )
    return page(title, body, f"{up}style.css", footer)


def section(identifier: str, heading: object, *body: object, level: int = 2) -> Safe:
    """A landmark with one heading and an id that other pages can link to."""
    heading_id = f"{identifier}-heading"
    return tag(
        "section",
        tag(f"h{level}", heading, id=heading_id),
        *body,
        id=identifier,
        aria_labelledby=heading_id,
    )


def table(
    caption: str, headings: Sequence[str], rows: Sequence[object], kind: str = ""
) -> Safe:
    """A table with a caption and one column heading per entry."""
    head = tag("tr", *[tag("th", heading, scope="col") for heading in headings])
    return tag(
        "table",
        tag("caption", caption),
        tag("thead", head),
        tag("tbody", *rows),
        class_=["table", kind],
    )


def badge(state: str, text: str) -> Safe:
    """A coloured label that also states its meaning in words."""
    return tag("span", text, class_=f"status status-{state}")


def check(passed: bool | None, yes: str = "pass", no: str = "fail") -> Safe:
    """A result that passed, failed or never ran."""
    state, text = {True: ("pass", yes), False: ("fail", no)}.get(
        passed, ("off", NOT_RUN)
    )
    return badge(state, text)


SMOKE_WORDS = {"pass": "pass", "warn": "warn", "fail": "fail", "none": "not run"}


def smoke_badge(status: str) -> Safe:
    """The smoke status of a run, in words and colour."""
    return badge("off" if status == "none" else status, SMOKE_WORDS[status])
