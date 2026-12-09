"""Check that generated HTML has a start tag for every end tag and the reverse."""

from html.parser import HTMLParser


class BalanceParser(HTMLParser):
    """Records every end tag that matches nothing and every tag left open."""

    VOID = {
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

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.stack = []
        self.errors = []

    def handle_starttag(self, name, attrs):
        if name not in self.VOID:
            self.stack.append(name)

    def handle_endtag(self, name):
        if name in self.VOID:
            return
        if self.stack and self.stack[-1] == name:
            self.stack.pop()
        else:
            open_ = self.stack[-1] if self.stack else "nothing"
            self.errors.append(f"</{name}> closes {open_}")


def unclosed(html_text: str) -> list[str]:
    """Problems that stop an HTML document from being well formed."""
    parser = BalanceParser()
    parser.feed(html_text)
    parser.close()
    return parser.errors + [f"<{name}> left open" for name in parser.stack]


class ElementCollector(HTMLParser):
    """Records every element of one tag name with its attributes."""

    def __init__(self, wanted: str):
        super().__init__(convert_charrefs=False)
        self.wanted = wanted
        self.found = []

    def handle_starttag(self, name, attrs):
        if name == self.wanted:
            self.found.append(dict(attrs))

    def handle_startendtag(self, name, attrs):
        self.handle_starttag(name, attrs)


def elements(html_text: str, tag_name: str) -> list[dict]:
    """Attributes of every ``tag_name`` element in ``html_text``, in order."""
    collector = ElementCollector(tag_name)
    collector.feed(html_text)
    collector.close()
    return collector.found


class TextCollector(HTMLParser):
    """Records the text inside every ``text`` element."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.texts = []

    def handle_starttag(self, name, attrs):
        if name == "text":
            self.depth += 1
            self.texts.append("")

    def handle_endtag(self, name):
        if name == "text":
            self.depth -= 1

    def handle_data(self, data):
        if self.depth:
            self.texts[-1] += data


def texts(html_text: str) -> list[str]:
    """Content of every ``text`` element, in document order."""
    collector = TextCollector()
    collector.feed(html_text)
    collector.close()
    return collector.texts


class SpanCollector(HTMLParser):
    """Records the outer HTML of each element named by a class or an id."""

    def __init__(self, name: str, marker: str):
        super().__init__(convert_charrefs=False)
        self.name, self.marker = name, marker
        self.opened = []
        self.spans = []
        self.line_starts = []

    def feed(self, data):
        self.line_starts = [0]
        for line in data.splitlines(keepends=True):
            self.line_starts.append(self.line_starts[-1] + len(line))
        super().feed(data)

    def handle_starttag(self, name, attrs):
        if name == self.name:
            self.opened.append((self._index(), self._matches(dict(attrs))))

    def handle_endtag(self, name):
        if name == self.name and self.opened:
            start, matched = self.opened.pop()
            if matched:
                self.spans.append((start, self._index() + len(f"</{name}>")))

    def _matches(self, attrs: dict) -> bool:
        classes = (attrs.get("class") or "").split()
        return self.marker in classes or attrs.get("id") == self.marker

    def _index(self) -> int:
        line, offset = self.getpos()
        return self.line_starts[line - 1] + offset


def outer(html_text: str, name: str, marker: str) -> str:
    """Outer HTML of the first element ``name`` carrying class or id ``marker``."""
    collector = SpanCollector(name, marker)
    collector.feed(html_text)
    collector.close()
    if not collector.spans:
        raise AssertionError(f"no <{name}> carries {marker!r}")
    start, end = min(collector.spans)
    return html_text[start:end]


class TextGrabber(HTMLParser):
    """Collects character data outside tags."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.chunks = []

    def handle_data(self, data):
        self.chunks.append(data)


def text_of(html_text: str) -> str:
    """Visible text of a fragment, with runs of whitespace folded to one space."""
    grabber = TextGrabber()
    grabber.feed(html_text)
    grabber.close()
    return " ".join("".join(grabber.chunks).split())
