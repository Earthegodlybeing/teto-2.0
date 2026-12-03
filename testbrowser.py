"""testbrowser.py - one throwaway headless Chromium shared by the browser tests (not a test file).

It starts the first time a test asks for it, on a free port with an empty profile, and is shut
down when the test run ends. CHROME is None when no browser is installed; the browser tests are
then skipped. Set TETO_TEST_CHROME to a chrome/chromium/edge executable to run them elsewhere;
on Windows Chrome and Edge are found by themselves.
"""
import atexit
import glob
import http.server
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.parse

import cdp


class QuietServer(http.server.ThreadingHTTPServer):
    """A local test web server that stays quiet when the other side hangs up.

    Browsers (Edge on Windows above all) reset idle keep-alive connections when they close; the
    standard server then prints a ConnectionResetError traceback although every test passed.
    """

    daemon_threads = True

    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], ConnectionError):
            return
        super().handle_error(request, client_address)


def _windows_browsers():
    """Where Chrome and Edge normally are on Windows (Edge ships with it)."""
    places = (
        ("ProgramFiles", r"Google\Chrome\Application\chrome.exe"),
        ("ProgramFiles(x86)", r"Google\Chrome\Application\chrome.exe"),
        ("LOCALAPPDATA", r"Google\Chrome\Application\chrome.exe"),
        ("ProgramFiles(x86)", r"Microsoft\Edge\Application\msedge.exe"),
        ("ProgramFiles", r"Microsoft\Edge\Application\msedge.exe"),
    )
    return [os.path.join(os.environ[var], rest) for var, rest in places if os.environ.get(var)]


def find_chrome():
    wanted = os.environ.get("TETO_TEST_CHROME")
    if wanted:
        if os.path.isfile(wanted):
            return wanted
        print(f"[testbrowser] TETO_TEST_CHROME={wanted!r} is not a file; looking for a browser myself", file=sys.stderr)
    options = sorted(glob.glob("/opt/pw-browsers/chromium-*/chrome-linux/chrome"))
    if options:
        return options[-1]
    found = shutil.which("chromium") or shutil.which("google-chrome")
    if found:
        return found
    return next((path for path in _windows_browsers() if os.path.isfile(path)), None)


CHROME = find_chrome()
_state = {}


def _stop():
    process = _state.pop("process", None)
    if process is not None:
        process.terminate()
        try:
            process.wait(5)
        except subprocess.TimeoutExpired:
            process.kill()
    profile = _state.pop("profile", None)
    if profile:
        shutil.rmtree(profile, ignore_errors=True)
    _state.pop("browser", None)


def shared():
    """The cdp.Browser of the shared test browser (started on first use)."""
    if "browser" in _state:
        return _state["browser"]
    if "startup_error" in _state:
        raise unittest.SkipTest(_state["startup_error"])
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    _state["profile"] = tempfile.mkdtemp(prefix="teto-test-")
    _state["process"] = subprocess.Popen(
        [CHROME, "--headless=new", "--no-sandbox", "--disable-gpu",
         f"--remote-debugging-port={port}", f"--user-data-dir={_state['profile']}", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )  # fmt: skip
    atexit.register(_stop)
    browser = cdp.Browser(port)
    deadline = time.monotonic() + 15
    while not browser.is_up():
        if time.monotonic() > deadline:
            _stop()
            _state["startup_error"] = "the test browser did not start"
            raise unittest.SkipTest(_state["startup_error"])
        time.sleep(0.2)
    _state["browser"] = browser
    return browser


def data_url(html):
    return "data:text/html;charset=utf-8," + urllib.parse.quote(html)


def open_page(testcase, url_or_html, browser=None):
    """A new tab showing the page, loaded; closed again when the test ends. Returns its Session."""
    browser = browser or shared()
    tab = browser.new_tab("about:blank")
    testcase.addCleanup(browser.close_tab, tab)
    session = browser.open(tab)
    testcase.addCleanup(session.close)
    url = url_or_html if url_or_html.startswith("http") else data_url(url_or_html)
    session.call("Page.navigate", {"url": url})
    for _ in range(60):
        if session.evaluate("document.readyState") == "complete" and session.evaluate("document.body !== null"):
            break
        time.sleep(0.1)
    return session
