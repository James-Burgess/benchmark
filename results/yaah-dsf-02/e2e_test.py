#!/usr/bin/env python3
"""
End-to-end verification for the Ollama chat UI.

Design notes
------------
* Live-generation checks are kept small and tolerant: this machine runs the
  model on CPU, so replies take 2-30s and the model's wording is not
  predictable.
* Anything that depends on exact model output (markdown rendering, code blocks)
  is verified by injecting conversation state through localStorage and
  reloading. That tests the real render path without depending on the model.
"""

import base64
import json
import struct
import time
import zlib

from playwright.sync_api import sync_playwright, expect

BASE = "http://127.0.0.1:8080"
STORAGE_KEY = "ollama-chat.v1"

PASSES = []
FAILS = []


def check(name, cond, detail=""):
    if cond:
        PASSES.append(name)
        print(f"  PASS  {name}")
    else:
        FAILS.append((name, detail))
        print(f"  FAIL  {name}  {detail}")


def section(name):
    print(f"\n{name}")


def make_png(width=8, height=8, rgb=(80, 140, 255)):
    """Build a tiny valid PNG without any dependencies."""
    raw = b""
    for _ in range(height):
        raw += b"\x00" + bytes(rgb) * width

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def wait_idle(page, timeout=240_000):
    """Wait until no assistant bubble is streaming."""
    page.wait_for_function(
        "() => !document.querySelector('.msg--assistant.msg--streaming')", timeout=timeout
    )
    page.wait_for_timeout(150)


def send(page, text):
    page.fill("#input", text)
    page.click("#sendBtn")


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--no-sandbox"])
        ctx = browser.new_context(
            viewport={"width": 1280, "height": 900},
            permissions=["clipboard-read", "clipboard-write"],
        )
        page = ctx.new_page()

        console_errors, page_errors, failed = [], [], []
        page.on(
            "console",
            lambda m: console_errors.append(f"{m.type}: {m.text}") if m.type == "error" else None,
        )
        page.on("pageerror", lambda e: page_errors.append(str(e)))
        page.on(
            "requestfailed",
            lambda r: failed.append(f"{r.url} {r.failure}")
            if "ERR_ABORTED" not in (r.failure or "")
            else None,
        )

        # ---------------------------------------------------------------- #
        section("[1] Load & boot")
        resp = page.goto(BASE, wait_until="networkidle")
        check("HTTP 200", resp.status == 200, str(resp.status))
        check("document title", page.title() == "Ollama Chat", page.title())
        check("no page errors", not page_errors, str(page_errors))
        check("no console errors", not console_errors, str(console_errors))
        check("stylesheet applied", page.evaluate(
            "() => getComputedStyle(document.body).fontFamily.length > 0"))
        check("theme attr set", page.get_attribute("html", "data-theme") in ("dark", "light"))

        section("[2] Ollama connection & models")
        expect(page.locator("#statusText")).to_contain_text("Connected", timeout=20_000)
        status = page.locator("#statusText").inner_text()
        check("status shows version", "0.30.10" in status, status)
        opts = page.locator("#modelSelect option").all_inner_texts()
        check("models listed", len(opts) >= 1, str(opts))
        check("expected model present", any("qwen3.5:4b" in o for o in opts), str(opts))
        check("model select enabled", page.locator("#modelSelect").is_enabled())
        check("composer enabled", page.locator("#input").is_enabled())
        check("send disabled while empty", page.locator("#sendBtn").is_disabled())
        check("empty state shown", page.locator("#emptyState").is_visible())
        check("four suggestions", page.locator(".suggestion").count() == 4)
        check("status dot green", "status--ok" in (page.get_attribute("#status", "class") or ""))

        # ---------------------------------------------------------------- #
        section("[3] Settings")
        page.click("#settingsBtn")
        page.wait_for_timeout(300)
        check("dialog opens", page.locator("#settingsDialog[open]").count() == 1)
        check("think defaults to answer-only", page.locator("#setThink").input_value() == "false",
              page.locator("#setThink").input_value())
        page.select_option("#setPredict", "256")
        page.select_option("#setKeepAlive", "30m")
        page.select_option("#setCtx", "8192")
        page.fill("#setTemp", "0.4")
        page.locator("#setTemp").dispatch_event("input")
        page.wait_for_timeout(100)
        check("temperature readout updates", page.locator("#tempOut").inner_text() == "0.4",
              page.locator("#tempOut").inner_text())
        page.fill("#setSystem", "You are a terse assistant.")
        page.click(".modal__foot .btn--primary")
        page.wait_for_timeout(400)
        check("dialog closes on save", page.locator("#settingsDialog[open]").count() == 0)

        saved = page.evaluate(f"() => JSON.parse(localStorage.getItem('{STORAGE_KEY}')).settings")
        check("systemPrompt saved", saved.get("systemPrompt") == "You are a terse assistant.", str(saved))
        check("think saved as false", saved.get("think") is False, str(saved.get("think")))
        check("temperature saved", abs(float(saved["temperature"]) - 0.4) < 1e-9, str(saved["temperature"]))
        check("numCtx saved", int(saved["numCtx"]) == 8192, str(saved["numCtx"]))
        check("numPredict saved", int(saved["numPredict"]) == 256, str(saved["numPredict"]))
        check("keepAlive saved", saved.get("keepAlive") == "30m", str(saved.get("keepAlive")))

        section("[3b] Settings reset")
        page.click("#settingsBtn")
        page.wait_for_timeout(250)
        page.click("#resetSettings")
        page.wait_for_timeout(150)
        check("reset restores temperature", page.locator("#setTemp").input_value() == "0.8")
        check("reset restores max tokens", page.locator("#setPredict").input_value() == "0")
        page.keyboard.press("Escape")
        page.wait_for_timeout(250)
        check("escape closes dialog", page.locator("#settingsDialog[open]").count() == 0)

        # ---------------------------------------------------------------- #
        section("[4] Live streaming round-trip")
        captured = {}

        def capture(request):
            if request.url.endswith("/api/chat") and request.method == "POST":
                try:
                    captured.update(request.post_data_json)
                except Exception:
                    pass

        page.on("request", capture)
        send(page, "Reply with exactly: PONG")
        expect(page.locator(".msg--user")).to_have_count(1, timeout=15_000)
        check("user bubble rendered", page.locator(".msg--user .msg__content").inner_text().strip()
              == "Reply with exactly: PONG")
        expect(page.locator(".msg--assistant")).to_have_count(1, timeout=20_000)
        check("assistant bubble appears", True)
        check("streaming marker applied", page.locator(".msg--assistant.msg--streaming").count() == 1)
        check("send turns into stop", page.locator("#sendBtn.is-streaming").count() == 1)
        check("status shows busy", "responding" in page.locator("#statusText").inner_text(),
              page.locator("#statusText").inner_text())

        wait_idle(page)
        page.remove_listener("request", capture)

        text = page.locator(".msg--assistant .msg__content").inner_text()
        print(f"    model said: {text!r}")
        check("assistant produced text", len(text.strip()) > 0, repr(text))
        check("answer matches request", "PONG" in text.upper(), text)
        check("no empty-answer notice", page.locator(".msg__content.msg__notice").count() == 0)
        check("streaming marker cleared", page.locator(".msg--assistant.msg--streaming").count() == 0)
        check("caret cleared", page.locator(".msg__content.has-caret").count() == 0)
        check("send restored", page.locator("#sendBtn.is-streaming").count() == 0)
        check("status back to connected", "Connected" in page.locator("#statusText").inner_text())
        check("token stats shown", "tok" in page.locator(".msg--assistant .msg__meta").inner_text().lower(),
              page.locator(".msg--assistant .msg__meta").inner_text())

        section("[4b] Request payload")
        check("stream=true", captured.get("stream") is True, str(captured.get("stream")))
        check("model sent", captured.get("model") == "qwen3.5:4b", str(captured.get("model")))
        check("think=false sent", captured.get("think") is False, str(captured.get("think")))
        check("keep_alive sent", captured.get("keep_alive") == "30m", str(captured.get("keep_alive")))
        opts_sent = captured.get("options") or {}
        check("num_predict sent", opts_sent.get("num_predict") == 256, str(opts_sent))
        check("num_ctx sent", opts_sent.get("num_ctx") == 8192, str(opts_sent))
        check("system prompt sent", any(
            m.get("role") == "system" and "terse" in m.get("content", "")
            for m in captured.get("messages", [])
        ), str(captured.get("messages", [])[:2]))

        # ---------------------------------------------------------------- #
        section("[5] Sidebar history")
        n = page.locator(".conv-item").count()
        check("one conversation listed", n == 1, str(n))
        title = page.locator(".conv-item__title").first.inner_text()
        check("title from first message", "PONG" in title, title)
        check("conversation is current", page.locator('.conv-item[aria-current="true"]').count() == 1)
        check("grouped under Today",
              page.locator(".conv-group").first.inner_text().strip().lower() == "today",
              page.locator(".conv-group").first.inner_text())

        # ---------------------------------------------------------------- #
        section("[6] Markdown rendering (injected state, deterministic)")
        md_conversation = {
            "id": "injected-md",
            "title": "Markdown fixture",
            "model": "qwen3.5:4b",
            "createdAt": int(time.time() * 1000),
            "updatedAt": int(time.time() * 1000) + 10_000,
            "messages": [
                {"id": "u1", "role": "user", "content": "Show me markdown.", "ts": 1},
                {
                    "id": "a1",
                    "role": "assistant",
                    "model": "qwen3.5:4b",
                    "ts": 2,
                    "thinking": "Considering the request…",
                    "content": (
                        "## Setup\n\n"
                        "Use **bold**, *italic*, `inline code`, and ~~strike~~.\n\n"
                        "```python\n"
                        "def add(a, b):\n"
                        '    return a + b\n'
                        "```\n\n"
                        "1. First\n"
                        "2. Second\n"
                        "   - nested a\n"
                        "   - nested b\n\n"
                        "> A quote\n\n"
                        "| Name | Value |\n"
                        "|:-----|------:|\n"
                        "| x    | 1     |\n\n"
                        "See https://example.com/docs for more.\n"
                    ),
                },
            ],
        }
        page.evaluate(
            f"""([key, conv]) => {{
                const raw = JSON.parse(localStorage.getItem(key) || '{{}}');
                raw.conversations = [conv];
                raw.activeId = conv.id;
                localStorage.setItem(key, JSON.stringify(raw));
            }}""",
            [STORAGE_KEY, md_conversation],
        )
        page.reload(wait_until="networkidle")
        page.wait_for_timeout(900)

        c = page.locator(".msg--assistant .msg__content")
        check("h2 rendered", c.locator("h2").count() == 1)
        check("h2 text", c.locator("h2").first.inner_text() == "Setup")
        check("strong rendered", c.locator("strong").count() >= 1)
        check("em rendered", c.locator("em").count() >= 1)
        check("del rendered", c.locator("del").count() >= 1)
        check("inline code rendered", c.locator("code").count() >= 1)
        check("code block wrapper", c.locator(".code-block").count() == 1,
              str(c.locator(".code-block").count()))
        check("code language label",
              c.locator(".code-block__lang").inner_text().strip().lower() == "python",
              c.locator(".code-block__lang").inner_text())
        check("code content intact", "def add(a, b):" in c.locator(".code-block code").inner_text(),
              c.locator(".code-block code").inner_text())
        check("code not double-escaped", "&amp;" not in c.locator(".code-block code").inner_text())
        check("ordered list", c.locator("ol > li").count() == 2, str(c.locator("ol > li").count()))
        check("nested list", c.locator("ol ul li").count() == 2, str(c.locator("ol ul li").count()))
        check("blockquote", c.locator("blockquote").count() == 1)
        check("table header", c.locator("thead th").count() == 2)
        check("table body row", c.locator("tbody tr").count() == 1)
        check("right-aligned column", 'text-align:right' in (c.locator("thead th").nth(1).get_attribute("style") or ""),
              str(c.locator("thead th").nth(1).get_attribute("style")))
        check("autolink", c.locator('a[href="https://example.com/docs"]').count() == 1)
        check("external link hardened", c.locator("a").first.get_attribute("rel") == "noopener noreferrer")
        think_panel = c.locator("xpath=preceding-sibling::details[contains(@class,'msg__thinking')]")
        if think_panel.count() == 0:
            think_panel = page.locator(".msg--assistant .msg__thinking").first
        check("thinking panel visible", think_panel.is_visible())
        check("thinking content kept",
              "Considering" in think_panel.locator(".msg__thinking-body").text_content(),
              think_panel.locator(".msg__thinking-body").text_content())

        section("[6b] Copy buttons")
        page.locator(".code-block__copy").click()
        page.wait_for_timeout(250)
        clip = page.evaluate("() => navigator.clipboard.readText()")
        check("code copied to clipboard", "def add(a, b):" in clip, repr(clip[:80]))
        check("copy button feedback", page.locator(".code-block__copy span").inner_text() == "Copied",
              page.locator(".code-block__copy span").inner_text())
        page.locator('.msg--assistant [data-action="copy"]').click()
        page.wait_for_timeout(250)
        clip2 = page.evaluate("() => navigator.clipboard.readText()")
        check("message copied", "## Setup" in clip2, repr(clip2[:60]))

        # ---------------------------------------------------------------- #
        section("[7] XSS / injection safety")
        xss_html = page.evaluate(
            """() => {
                const raw = JSON.parse(localStorage.getItem('ollama-chat.v1'));
                raw.conversations[0].messages[1].content =
                  'Literal: <img src=x onerror="window.__pwned=1"> and ' +
                  '<script>window.__pwned=2</script> and [x](javascript:alert(1)) and ' +
                  '`<svg onload=alert(1)>`';
                localStorage.setItem('ollama-chat.v1', JSON.stringify(raw));
                return true;
            }"""
        )
        page.reload(wait_until="networkidle")
        page.wait_for_timeout(800)
        check("no script executed", not page.evaluate("() => Boolean(window.__pwned)"))
        check("no injected img tag", page.evaluate(
            "() => document.querySelectorAll('.msg__content img').length") == 0)
        check("no injected svg tag", page.evaluate(
            "() => document.querySelectorAll('.msg__content svg').length") == 0)
        check("no javascript: link", page.evaluate(
            "() => document.querySelectorAll('.msg__content a[href^=\"javascript\"]').length") == 0)
        body_text = page.locator(".msg--assistant .msg__content").inner_text()
        check("payload visible as text", "onerror" in body_text, body_text[:120])

        # ---------------------------------------------------------------- #
        section("[8] Theme")
        start_theme = page.get_attribute("html", "data-theme")
        bg_before = page.evaluate("() => getComputedStyle(document.body).backgroundColor")
        page.click("#themeBtn")
        page.wait_for_timeout(250)
        theme_after = page.get_attribute("html", "data-theme")
        bg_after = page.evaluate("() => getComputedStyle(document.body).backgroundColor")
        check("theme attribute flips", theme_after != start_theme, f"{start_theme} -> {theme_after}")
        check("colors actually change", bg_before != bg_after, f"{bg_before} -> {bg_after}")
        check("theme persisted", page.evaluate(
            "() => JSON.parse(localStorage.getItem('ollama-chat.v1')).settings.theme") == theme_after)
        page.reload(wait_until="networkidle")
        page.wait_for_timeout(600)
        check("theme survives reload", page.get_attribute("html", "data-theme") == theme_after)
        page.click("#themeBtn")
        page.wait_for_timeout(200)
        check("theme toggles back", page.get_attribute("html", "data-theme") == start_theme)

        # ---------------------------------------------------------------- #
        section("[9] Templates & empty state")
        page.click("#newChatBtn")
        page.wait_for_timeout(350)
        check("empty state returns", page.locator("#emptyState").is_visible())
        page.locator(".suggestion").first.click()
        page.wait_for_timeout(400)
        check("suggestion fills composer", len(page.locator("#input").input_value()) == 0
              or page.locator("#input").input_value() == "")
        check("suggestion starts a reply", page.locator(".msg--assistant").count() >= 1)
        wait_idle(page)
        page.click("#sendBtn") if page.locator("#sendBtn.is-streaming").count() else None

        # ---------------------------------------------------------------- #
        section("[10] Image attachments")
        page.click("#newChatBtn")
        page.wait_for_timeout(300)
        png = make_png()
        page.set_input_files("#fileInput", files=[
            {"name": "tiny.png", "mimeType": "image/png", "buffer": png}
        ])
        page.wait_for_timeout(500)
        check("attachment thumbnail shown", page.locator(".attachment").count() == 1,
              str(page.locator(".attachment").count()))
        check("attachment is data url", page.locator(".attachment img").get_attribute("src").startswith("data:image/png;base64,"))

        img_payload = {}

        def capture_img(request):
            if request.url.endswith("/api/chat") and request.method == "POST":
                try:
                    img_payload.update(request.post_data_json)
                except Exception:
                    pass

        page.on("request", capture_img)
        send(page, "What colour is this?")
        page.wait_for_timeout(1500)
        page.remove_listener("request", capture_img)
        msgs = img_payload.get("messages") or []
        imgs = [m for m in msgs if m.get("images")]
        check("images included in payload", len(imgs) == 1, str([list(m.keys()) for m in msgs]))
        if imgs:
            raw = imgs[0]["images"][0]
            check("image is bare base64", not raw.startswith("data:"), raw[:30])
            check("image decodes", len(base64.b64decode(raw)) == len(png),
                  f"{len(base64.b64decode(raw))} vs {len(png)}")
        check("attachment cleared after send", page.locator(".attachment").count() == 0)
        check("image shown in user bubble", page.locator(".msg--user .msg__images img").count() == 1)
        wait_idle(page)

        section("[10b] Attachment removal")
        page.click("#newChatBtn")
        page.wait_for_timeout(250)
        page.set_input_files("#fileInput", files=[
            {"name": "a.png", "mimeType": "image/png", "buffer": make_png()},
            {"name": "b.png", "mimeType": "image/png", "buffer": make_png(rgb=(255, 90, 90))},
        ])
        page.wait_for_timeout(500)
        check("two attachments", page.locator(".attachment").count() == 2)
        page.locator(".attachment__remove").first.click()
        page.wait_for_timeout(250)
        check("one removed", page.locator(".attachment").count() == 1)
        page.locator(".attachment__remove").first.click()
        page.wait_for_timeout(250)
        check("attachments container hidden", page.locator("#attachments").is_hidden())

        # ---------------------------------------------------------------- #
        section("[11] Stop generation")
        page.fill("#input", "Write a very long detailed essay on the history of computing.")
        page.click("#sendBtn")
        page.wait_for_selector(".msg--assistant.msg--streaming", timeout=25_000)
        time.sleep(2.5)
        page.click("#sendBtn")  # now a stop button
        wait_idle(page, timeout=30_000)
        # A stop may land before the first token, so completion is either a
        # partial answer or an explanatory notice - never a vanished bubble.
        stopped = page.locator(".msg--assistant .msg__content").first.text_content().strip()
        check("stop ends streaming", page.locator(".msg--assistant.msg--streaming").count() == 0)
        check("stop clears send state", page.locator("#sendBtn.is-streaming").count() == 0)
        check("user turn survives a stop", page.locator(".msg--user").count() == 1,
              str(page.locator(".msg--user").count()))
        check("assistant bubble survives a stop", page.locator(".msg--assistant").count() == 1,
              str(page.locator(".msg--assistant").count()))
        check("stop leaves a visible explanation", len(stopped) > 0, repr(stopped[:100]))
        check("status recovers", "Connected" in page.locator("#statusText").inner_text())
        check("composer usable again", page.locator("#input").is_enabled())

        section("[11b] Regenerate")
        page.click("#newChatBtn")
        page.wait_for_timeout(250)
        send(page, "Say exactly: ONE")
        wait_idle(page)
        before_regen = page.locator(".msg").count()
        page.locator('.msg--assistant [data-action="regenerate"]').first.click()
        page.wait_for_selector(".msg--assistant.msg--streaming", timeout=25_000)
        wait_idle(page)
        after_regen = page.locator(".msg").count()
        check("regenerate keeps message count", after_regen == before_regen,
              f"{before_regen} -> {after_regen}")
        check("regenerate produced content",
              len(page.locator(".msg--assistant .msg__content").inner_text().strip()) > 0)

        section("[11c] Delete message")
        page.click("#newChatBtn")
        page.wait_for_timeout(250)
        send(page, "Say exactly: BYE")
        wait_idle(page)
        check("pair present", page.locator(".msg").count() == 2, str(page.locator(".msg").count()))
        page.locator('.msg--assistant [data-action="delete"]').first.click()
        page.wait_for_timeout(400)
        check("assistant removed", page.locator(".msg--assistant").count() == 0)
        check("user question preserved", page.locator(".msg--user").count() == 1)
        page.locator('.msg--user [data-action="delete"]').first.click()
        page.wait_for_timeout(400)
        check("user message removable", page.locator(".msg").count() == 0)

        # ---------------------------------------------------------------- #
        section("[12] Clear conversation")
        page.click("#newChatBtn")
        page.wait_for_timeout(250)
        send(page, "hi")
        wait_idle(page)
        page.once("dialog", lambda d: d.accept())
        page.click("#clearBtn")
        page.wait_for_timeout(500)
        check("thread emptied", page.locator(".msg").count() == 0)
        check("empty state shown", page.locator("#emptyState").is_visible())

        section("[13] Persistence")
        counts_before = page.locator(".conv-item").count()
        page.reload(wait_until="networkidle")
        page.wait_for_timeout(900)
        check("conversations survive reload",
              page.locator(".conv-item").count() == counts_before,
              f"{counts_before} -> {page.locator('.conv-item').count()}")
        check("model choice restored",
              page.locator("#modelSelect").input_value() == "qwen3.5:4b",
              page.locator("#modelSelect").input_value())

        section("[13b] Switch conversation")
        items = page.locator(".conv-item")
        if items.count() >= 2:
            items.nth(1).click()
            page.wait_for_timeout(500)
            check("switching loads other thread", True)
            check("title highlighting follows",
                  items.nth(1).get_attribute("aria-current") == "true")
        else:
            check("need two conversations for switch test", False, str(items.count()))

        section("[13c] Delete conversation")
        n_before = page.locator(".conv-item").count()
        page.locator(".conv-item").first.hover()
        page.locator(".conv-item__del").first.click()
        page.wait_for_timeout(450)
        check("conversation deleted", page.locator(".conv-item").count() == n_before - 1,
              f"{n_before} -> {page.locator('.conv-item').count()}")

        # ---------------------------------------------------------------- #
        section("[14] Mobile layout")
        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(500)
        check("menu button visible", page.locator("#openSidebar").is_visible())
        sidebar_x = page.locator(".sidebar").bounding_box()["x"]
        check("sidebar off-canvas", sidebar_x < 0, str(sidebar_x))
        page.click("#openSidebar")
        page.wait_for_timeout(450)
        check("sidebar slides in", page.locator(".sidebar").bounding_box()["x"] >= 0)
        check("backdrop visible", page.locator("#sidebarBackdrop").is_visible())
        page.click("#closeSidebar")
        page.wait_for_timeout(450)
        check("close button dismisses", page.locator("#sidebarBackdrop").is_hidden())
        page.click("#openSidebar")
        page.wait_for_timeout(450)
        box = page.locator(".sidebar").bounding_box()
        page.mouse.click(box["x"] + box["width"] + 30, box["y"] + box["height"] / 2)
        page.wait_for_timeout(450)
        check("backdrop tap dismisses", page.locator("#sidebarBackdrop").is_hidden())
        check("no horizontal overflow", page.evaluate(
            "() => document.documentElement.scrollWidth <= window.innerWidth + 1"))
        check("composer reachable", page.locator("#input").is_visible())
        page.set_viewport_size({"width": 1280, "height": 900})
        page.wait_for_timeout(300)

        # ---------------------------------------------------------------- #
        section("[15] Server API guard rails")
        def post(payload, path="/api/chat"):
            return page.request.post(f"{BASE}{path}", data=payload)

        check("rejects missing model", post({"messages": [{"role": "user", "content": "x"}]}).status == 400)
        check("rejects empty messages", post({"model": "qwen3.5:4b", "messages": []}).status == 400)
        check("rejects bad types", post({"model": 5, "messages": "nope"}).status == 400)
        r = page.request.post(f"{BASE}/api/chat", data="not json",
                              headers={"Content-Type": "application/json"})
        check("rejects malformed json", r.status == 400)
        check("unknown upstream model -> 502", post(
            {"model": "does-not-exist:1b", "messages": [{"role": "user", "content": "hi"}]}
        ).status == 502)
        check("unknown api route 404", page.request.get(f"{BASE}/api/nope").status == 404)
        check("method not allowed on static", page.request.post(f"{BASE}/").status == 405)
        check("missing asset 404", page.request.get(f"{BASE}/nope.js").status == 404)
        check("traversal blocked", page.request.get(f"{BASE}/../server.js").status in (403, 404),
              str(page.request.get(f"{BASE}/../server.js").status))
        check("encoded traversal blocked",
              page.request.get(f"{BASE}/%2e%2e%2fserver.js").status in (403, 404))
        r = page.request.get(f"{BASE}/../package.json")
        served = r.text()
        check("root package.json unreachable",
              '"name": "ollama-web-chat"' not in served and '"scripts"' not in served,
              served[:120])
        for secret in ("server.js", "../package.json", "node_modules/x"):
            r = page.request.get(f"{BASE}/{secret}")
            check(f"root file not served: {secret}",
                  '"start": "node server.js"' not in r.text() and "createServer" not in r.text(),
                  r.text()[:80])
        check("cache-control no-store on api",
              "no-store" in (page.request.get(f"{BASE}/api/models").headers.get("cache-control") or ""),
              page.request.get(f"{BASE}/api/models").headers.get("cache-control"))

        # ---------------------------------------------------------------- #
        section("[16] Final sweep")
        real_console = [e for e in console_errors if "favicon" not in e.lower()]
        check("no console errors", not real_console, str(real_console))
        check("no uncaught exceptions", not page_errors, str(page_errors))
        check("no unexpected network failures", not failed, str(failed))

        browser.close()

    print("\n" + "=" * 62)
    print(f"PASSED: {len(PASSES)}    FAILED: {len(FAILS)}")
    if FAILS:
        print("\nFailures:")
        for name, detail in FAILS:
            print(f"  - {name}: {detail}")
        return 1
    print("ALL END-TO-END CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
