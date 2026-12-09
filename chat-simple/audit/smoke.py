"""Deterministic live smoke gate for `chat-simple` submissions.

Spins up a zero-dependency mock Ollama HTTP server on a local ephemeral port,
boots the app under test against it, and verifies:

1. Boot gate: starts cleanly and serves HTTP 200 on ``/``.
2. Models gate: fetches ``/api/tags`` from Ollama and shows the mock model.
3. Streaming chat gate: submits a user prompt and renders streamed NDJSON tokens.
4. Reload persistence check: checks whether conversation history survives reload.
5. Error/offline resilience check: flips mock Ollama to HTTP 500 and verifies
   no uncaught page crash occurs.
6. Shipped tests gate: runs ``npm test`` if declared in ``package.json``.
7. Optional desktop (1440x900) and mobile (390x844) screenshots for blind visual QA.

Usage:
    python3 chat-simple/audit/smoke.py --src results/<run> --json /tmp/smoke.json
    python3 chat-simple/audit/smoke.py --src results/<run> --screenshots /tmp/shots
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MOCK_MODEL = "mock-llama:latest"
MOCK_REPLY_CHUNKS = ["Hello ", "from mock ", "Ollama!"]
MOCK_REPLY_FULL = "".join(MOCK_REPLY_CHUNKS)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class MockOllamaServer:
    """Thread-safe deterministic Ollama API stub supporting NDJSON streaming and failure injection."""

    def __init__(self, model: str = MOCK_MODEL):
        self.model = model
        self.fail_mode = False
        self.requests: list[tuple[str, str]] = []
        self._lock = threading.Lock()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port: int = 0

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def record(self, method: str, path: str) -> None:
        with self._lock:
            self.requests.append((method, path))

    def start(self) -> None:
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def _cors(self):
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Headers", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

            def _json(self, status: int, payload: dict):
                body = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self._cors()
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_OPTIONS(self):  # noqa: N802
                self.send_response(204)
                self._cors()
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_GET(self):  # noqa: N802
                path = self.path.split("?", 1)[0]
                outer.record("GET", path)
                if outer.fail_mode:
                    self._json(500, {"error": "mock ollama unreachable"})
                    return
                if path == "/api/version":
                    self._json(200, {"version": "0.6.0-mock"})
                elif path == "/api/tags":
                    self._json(200, {
                        "models": [{
                            "name": outer.model,
                            "model": outer.model,
                            "size": 123456789,
                            "details": {
                                "parameter_size": "3B",
                                "quantization_level": "Q4_K_M",
                                "family": "llama",
                            },
                        }]
                    })
                elif path == "/api/ps":
                    self._json(200, {"models": []})
                else:
                    self._json(200, {"status": "ok"})

            def do_POST(self):  # noqa: N802
                path = self.path.split("?", 1)[0]
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length > 0 else b"{}"
                try:
                    req_body = json.loads(raw.decode("utf-8", "replace"))
                except json.JSONDecodeError:
                    req_body = {}
                outer.record("POST", path)
                if outer.fail_mode:
                    self._json(500, {"error": "mock ollama failed"})
                    return
                if path == "/api/chat":
                    model = req_body.get("model") or outer.model
                    stream = req_body.get("stream", True)
                    if not stream:
                        self._json(200, {
                            "model": model,
                            "message": {"role": "assistant", "content": MOCK_REPLY_FULL},
                            "done": True,
                        })
                        return
                    chunks = []
                    for piece in MOCK_REPLY_CHUNKS:
                        chunks.append(json.dumps({
                            "model": model,
                            "message": {"role": "assistant", "content": piece},
                            "done": False,
                        }) + "\n")
                    chunks.append(json.dumps({
                        "model": model,
                        "message": {"role": "assistant", "content": ""},
                        "done": True,
                        "eval_count": 6,
                    }) + "\n")
                    payload = "".join(chunks).encode("utf-8")
                    self.send_response(200)
                    self._cors()
                    self.send_header("Content-Type", "application/x-ndjson")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    for chunk in chunks:
                        self.wfile.write(chunk.encode("utf-8"))
                        self.wfile.flush()
                        time.sleep(0.03)
                    return
                self._json(404, {"error": f"unhandled path {path}"})

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._server = None


def detect_start_command(src: Path, explicit_cmd: str | None = None) -> list[str]:
    if explicit_cmd:
        return shlex.split(explicit_cmd)
    pkg_path = src / "package.json"
    if pkg_path.exists():
        try:
            pkg = json.loads(pkg_path.read_text("utf-8", "replace"))
        except json.JSONDecodeError:
            pkg = {}
        scripts = pkg.get("scripts") or {}
        if scripts.get("start"):
            # Run start script directly if it's a plain node command to avoid npm wrapper signals.
            start = scripts["start"].strip()
            if start.startswith("node "):
                return shlex.split(start)
            return ["npm", "run", "start"]
        if scripts.get("dev"):
            return ["npm", "run", "dev"]
    for candidate in ("server.js", "server.mjs", "server.cjs"):
        if (src / candidate).exists():
            return ["node", candidate]
    return []


def wait_for_http(url: str, timeout: float = 12.0) -> tuple[bool, int, str]:
    deadline = time.monotonic() + timeout
    last_err = ""
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2.0) as resp:
                return resp.status == 200, resp.status, ""
        except urllib.error.HTTPError as exc:
            last_err = f"HTTP {exc.code}"
        except OSError as exc:
            last_err = str(exc)
        time.sleep(0.2)
    return False, 0, last_err


def run_shipped_tests(src: Path, timeout: float = 30.0) -> dict:
    pkg_path = src / "package.json"
    if not pkg_path.exists():
        return {"tests_ran": False, "tests_passed": None, "tests_detail": "no package.json"}
    try:
        pkg = json.loads(pkg_path.read_text("utf-8", "replace"))
    except json.JSONDecodeError:
        return {"tests_ran": False, "tests_passed": None, "tests_detail": "invalid package.json"}
    test_script = (pkg.get("scripts") or {}).get("test")
    if not test_script:
        return {"tests_ran": False, "tests_passed": None, "tests_detail": "no scripts.test"}
    cmd = shlex.split(test_script) if test_script.strip().startswith("node ") else ["npm", "test"]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(src),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        ok = proc.returncode == 0
        tail = (proc.stdout + "\n" + proc.stderr).strip().splitlines()[-3:]
        return {
            "tests_ran": True,
            "tests_passed": ok,
            "tests_detail": f"exit {proc.returncode}: {' | '.join(tail)}"[:240],
        }
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"tests_ran": True, "tests_passed": False, "tests_detail": str(exc)[:240]}


COMPOSER_SELECTORS = (
    "textarea[id*='input' i]:visible",
    "textarea[id*='composer' i]:visible",
    "textarea[id*='message' i]:visible",
    "textarea[id*='chat' i]:visible",
    "textarea[placeholder*='message' i]:visible",
    "textarea[placeholder*='ask' i]:visible",
    "textarea[placeholder*='chat' i]:visible",
    "textarea[placeholder*='send' i]:visible",
    "textarea:not([id*='system' i]):not([name*='system' i]):visible",
    "textarea:visible",
    "input[type='text']:visible",
    "input:not([type]):visible",
)


def find_composer(page):
    """Locate the main chat composer without accidentally picking a sidebar system-prompt box."""
    for sel in COMPOSER_SELECTORS:
        loc = page.locator(sel)
        if loc.count() > 0:
            return loc.first
    return page.locator("textarea:visible").first


def _run_browser_checks(
    url: str,
    mock: MockOllamaServer,
    screenshots_dir: Path | None = None,
) -> dict:
    result = {
        "browser_ran": False,
        "models_ok": None,
        "chat_ok": None,
        "reload_ok": None,
        "offline_ok": None,
        "console_errors": [],
        "page_errors": [],
        "screenshots": [],
    }
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        result["browser_note"] = "playwright not installed"
        return result

    result["browser_ran"] = True
    console_errors: list[str] = []
    page_errors: list[str] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()
        page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
        page.on("pageerror", lambda err: page_errors.append(str(err)))

        page.goto(url, wait_until="networkidle", timeout=15000)
        page.wait_for_timeout(800)

        # 1. Models listed
        body_text = page.locator("body").inner_text()
        options_text = " ".join(page.locator("option").all_inner_texts())
        tags_called = any(path == "/api/tags" for _, path in mock.requests)
        result["models_ok"] = bool(
            MOCK_MODEL in body_text or MOCK_MODEL in options_text or tags_called
        )

        # 2. Streaming chat
        composer = find_composer(page)
        prompt_text = "smoke-test-ping"
        if composer.count() > 0:
            composer.fill(prompt_text)
            composer.press("Enter")
            # Wait up to 8s for streamed response text to appear
            try:
                page.wait_for_function(
                    f"() => document.body && document.body.innerText.includes({json.dumps(MOCK_REPLY_FULL)})",
                    timeout=8000,
                )
                result["chat_ok"] = True
            except Exception:
                # Fallback: try clicking a visible submit / Send button if Enter inserts a newline
                btn = page.locator("button[type='submit']:visible, button:has-text('Send'):visible").first
                if btn.count() > 0:
                    try:
                        btn.click(timeout=2000)
                        page.wait_for_function(
                            f"() => document.body && document.body.innerText.includes({json.dumps(MOCK_REPLY_FULL)})",
                            timeout=8000,
                        )
                        result["chat_ok"] = True
                    except Exception:
                        result["chat_ok"] = False
                else:
                    result["chat_ok"] = False
        else:
            result["chat_ok"] = False

        # Give final done:true chunk and debounced localStorage writes time to flush
        if result["chat_ok"]:
            page.wait_for_timeout(500)

        # Capture screenshots after a real message exchange
        if screenshots_dir:
            screenshots_dir.mkdir(parents=True, exist_ok=True)
            desktop_path = screenshots_dir / "desktop.png"
            page.screenshot(path=str(desktop_path), full_page=False)
            result["screenshots"].append(str(desktop_path))

            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(300)
            mobile_path = screenshots_dir / "mobile.png"
            page.screenshot(path=str(mobile_path), full_page=False)
            result["screenshots"].append(str(mobile_path))
            page.set_viewport_size({"width": 1440, "height": 900})

        # Snapshot normal-path errors before injecting upstream 500s
        result["console_errors"] = list(console_errors)
        result["page_errors"] = list(page_errors)

        # 3. Reload persistence (history + unsent composer draft)
        draft_sentinel = "unsent-draft-check"
        if composer.count() > 0:
            try:
                composer.fill(draft_sentinel)
                page.wait_for_timeout(200)
            except Exception:
                pass
        page.reload(wait_until="networkidle", timeout=15000)
        page.wait_for_timeout(600)
        after_reload = page.locator("body").inner_text()
        result["reload_ok"] = bool(MOCK_REPLY_FULL in after_reload or prompt_text in after_reload)
        composer_after = find_composer(page)
        try:
            draft_val = composer_after.input_value(timeout=1000) if composer_after.count() > 0 else ""
            result["draft_reload_ok"] = draft_sentinel in draft_val
            if draft_val:
                composer_after.fill("")
        except Exception:
            result["draft_reload_ok"] = False

        # 4. Offline / error handling (must not throw uncaught pageerror, should show error UI)
        pre_offline_page_errors = len(page_errors)
        pre_offline_text = page.locator("body").inner_text().lower()
        mock.fail_mode = True
        if composer_after.count() > 0:
            try:
                composer_after.fill("trigger-error-state")
                composer_after.press("Enter")
                page.wait_for_timeout(1200)
            except Exception:
                pass
        result["offline_ok"] = (len(page_errors) == pre_offline_page_errors)
        post_offline_text = page.locator("body").inner_text().lower()
        error_words = ("error", "failed", "offline", "500", "unable", "unreachable", "retry", "could not")
        has_alert = page.locator('[role="alert"], .error, .toast-error, [data-error]').count() > 0
        result["error_ui_ok"] = bool(
            has_alert
            or any(w in post_offline_text and w not in pre_offline_text for w in error_words)
        )

        browser.close()
    return result


def run_smoke(
    src: Path,
    cmd: str | None = None,
    screenshots_dir: Path | None = None,
    skip_browser: bool = False,
    boot_timeout: float = 12.0,
) -> dict:
    """Boot ``src`` against a local mock Ollama server and run live smoke checks."""
    start_cmd = detect_start_command(src, cmd)
    test_res = run_shipped_tests(src)
    report: dict = {
        "source": str(src),
        "start_cmd": start_cmd,
        "boot_ok": False,
        "http_status": 0,
        "models_ok": None,
        "chat_ok": None,
        "reload_ok": None,
        "offline_ok": None,
        "console_errors": [],
        "page_errors": [],
        "mock_requests": [],
        **test_res,
    }
    if not start_cmd:
        report["boot_error"] = "could not detect start command"
        return report

    mock = MockOllamaServer()
    mock.start()
    port = _free_port()
    env = os.environ.copy()
    env["PORT"] = str(port)
    env["HOST"] = "127.0.0.1"
    env["OLLAMA_HOST"] = mock.base_url
    env["OLLAMA_URL"] = mock.base_url

    proc = None
    try:
        proc = subprocess.Popen(
            start_cmd,
            cwd=str(src),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        url = f"http://127.0.0.1:{port}/"
        ok, status, err = wait_for_http(url, timeout=boot_timeout)
        report["boot_ok"] = ok
        report["http_status"] = status
        if err and not ok:
            report["boot_error"] = err
        if ok and not skip_browser:
            browser_res = _run_browser_checks(url, mock, screenshots_dir=screenshots_dir)
            report.update(browser_res)
        report["mock_requests"] = [f"{m} {p}" for m, p in mock.requests]
    finally:
        if proc is not None and proc.poll() is None:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                proc.wait(timeout=3)
            except Exception:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                except Exception:
                    pass
        mock.stop()
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="Live smoke gate for chat-simple submissions")
    ap.add_argument("--src", required=True, help="path to result app directory")
    ap.add_argument("--cmd", help="explicit start command (overrides package.json auto-detect)")
    ap.add_argument("--screenshots", help="directory to save desktop.png and mobile.png")
    ap.add_argument("--skip-browser", action="store_true", help="skip Playwright browser checks")
    ap.add_argument("--timeout", type=float, default=12.0, help="HTTP boot timeout in seconds")
    ap.add_argument("--json", help="write JSON smoke report to this path")
    args = ap.parse_args()

    res = run_smoke(
        Path(args.src),
        cmd=args.cmd,
        screenshots_dir=Path(args.screenshots) if args.screenshots else None,
        skip_browser=args.skip_browser,
        boot_timeout=args.timeout,
    )
    print(json.dumps(res, indent=2))
    if args.json:
        Path(args.json).write_text(json.dumps(res, indent=2) + "\n")
    return 0 if res.get("boot_ok") and res.get("chat_ok") is not False else 1


if __name__ == "__main__":
    sys.exit(main())
