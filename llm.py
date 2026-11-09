"""llm.py - thin wrapper around LM Studio's OpenAI-compatible API (stdlib only).

Usage:
    from llm import chat
    reply = chat([{"role": "user", "content": "hi"}], model="teto")

Self-test (talks to your real server):
    python llm.py            # tests teto and miku
    python llm.py neru       # tests neru only (may cold-load 38 GB)
"""
import http.client
import json
import logging
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import config

_log = logging.getLogger(__name__)
_warned = set()  # aliases we already warned about, so chats stay readable


class LLMError(RuntimeError):
    """Raised for any failure talking to the model server."""


_LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
# LM Studio runs on this PC: never send its traffic through a proxy (a VPN or system proxy in the
# environment or the Windows settings would otherwise get it, adding delay or breaking it).
_NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _open(req, timeout):
    host = urllib.parse.urlsplit(req.full_url).hostname or ""
    if host in _LOCAL_HOSTS:
        return _NO_PROXY.open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)


THINK_EFFORT = "medium"  # what "think" asks for; LM Studio refused "on" with 400 Bad Request (probe 2026-11-09)
_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL)


def _server_root():
    """BASE_URL without its trailing /v1: LM Studio's own API lives next to the OpenAI one."""
    base = config.BASE_URL.rstrip("/")
    return base.removesuffix("/v1")


def _request(path, payload=None, timeout=30, *, root=None):
    url = (config.BASE_URL.rstrip("/") if root is None else root) + path
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {config.API_KEY}",
        },
        method="GET" if payload is None else "POST",
    )
    try:
        with _open(req, timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:  # must come before URLError
        with exc:  # closes the connection once the body is read
            body = exc.read().decode("utf-8", errors="replace")[:500]
        raise LLMError(f"HTTP {exc.code} from {url}: {body}") from exc
    except urllib.error.URLError as exc:
        raise LLMError(
            f"Cannot reach {url} ({exc.reason}). Is the LM Studio server running?"
        ) from exc
    except TimeoutError as exc:
        raise LLMError(f"Timed out after {timeout}s calling {url}") from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise LLMError(f"Server returned invalid JSON from {url}") from exc
    except (OSError, http.client.HTTPException) as exc:
        # urllib wraps only CONNECT errors in URLError. A server that drops the connection while
        # answering (LM Studio crashing or unloading the model mid-reply) raises these instead.
        raise LLMError(f"The connection to {url} broke during the answer ({type(exc).__name__}: {exc})") from exc


def list_models(timeout=5):
    """Return the model ids the server currently offers."""
    data = _request("/models", timeout=timeout)
    return [m["id"] for m in data.get("data", []) if "id" in m]


MODEL_LIST_SECONDS = 30.0  # how long the list of downloaded models is reused (it rarely changes)
_listing = {}  # BASE_URL -> (time it was fetched, model ids)


def cached_models(max_age=MODEL_LIST_SECONDS, clock=time.monotonic):
    """list_models(), reused for max_age seconds: every model call needs it (often twice, see
    models.ModelManager), and asking LM Studio each time only repeats the same answer."""
    key = config.BASE_URL
    fetched = _listing.get(key)
    if fetched is None or clock() - fetched[0] > max_age:
        fetched = (clock(), list_models())
        _listing[key] = fetched
    return list(fetched[1])


def forget_models():
    _listing.clear()


def loaded_models(timeout=5):
    """Return the set of model ids currently loaded in memory, or None if unknown.

    Uses LM Studio's own API (the OpenAI one cannot say what is loaded): the v1 listing
    first, the older v0 listing as a fallback. None means "the server cannot tell us"
    (old version, unreachable, odd answer); callers must not treat that as "nothing loaded".
    """
    root = _server_root()
    try:
        data = _request("/api/v1/models", timeout=timeout, root=root)
        models = data["models"]
        loaded = set()
        for model in models:
            if model.get("type", "llm") != "llm":
                continue
            instances = model.get("loaded_instances") or []
            if instances:
                loaded.add(model["key"])
                loaded.update(i["id"] for i in instances if "id" in i)
        return loaded
    except (LLMError, KeyError, TypeError, AttributeError):
        pass
    try:
        data = _request("/api/v0/models", timeout=timeout, root=root)
        return {
            m["id"]
            for m in data["data"]
            if m.get("state") == "loaded" and m.get("type", "llm") == "llm"
        }
    except (LLMError, KeyError, TypeError, AttributeError):
        return None


def resolve_model(name, available=None):
    """Map a persona alias (teto/miku/neru) or an exact id to a real model id."""
    available = list_models() if available is None else available
    if name in available:
        return name
    for needle in config.MODEL_ALIASES.get(name, [name]):
        matches = [m for m in available if needle.lower() in m.lower()]
        if matches:
            if len(matches) > 1 and name not in _warned:
                _warned.add(name)
                _log.warning(
                    "'%s' matches several models %s; using '%s'. "
                    "Put an exact model id first in config.MODEL_ALIASES to choose.",
                    name,
                    matches,
                    matches[0],
                )
            return matches[0]
    raise LLMError(f"No model matching '{name}'. Server offers: {available}")


def _usage_of(data):
    """{"prompt_tokens": n, "completion_tokens": m} from a response, leaving out what it did not say."""
    raw = data.get("usage") if isinstance(data, dict) else None
    if not isinstance(raw, dict):
        return {}
    return {
        key: raw[key]
        for key in ("prompt_tokens", "completion_tokens")
        if isinstance(raw.get(key), int) and not isinstance(raw.get(key), bool)
    }


def _clean(text):
    """Remove reasoning blocks, including unclosed or closing-only ones."""
    text = _THINK_BLOCK.sub("", text)
    if "</think>" in text:  # chat template already opened the block
        text = text.split("</think>")[-1]
    return text.split("<think>")[0].strip()  # unclosed block = cut off mid-thought


def chat(
    messages,
    *,
    model,
    images=None,
    temperature=0.7,
    max_tokens=512,
    json_schema=None,
    timeout=None,
    usage=None,
    think=None,
):
    """Send a chat request and return the answer text.

    messages:    [{"role": "system"|"user"|"assistant", "content": str}, ...]
    model:       persona alias or exact model id
    images:      list of base64 JPEG strings, attached to the last user message
    json_schema: dict; forces structured JSON output (use temperature ~0.2)
    usage:       an empty dict to fill with what the server reports: prompt_tokens and
                 completion_tokens (when it says), and seconds = how long the request itself took
    think:       True = the model thinks first for THIS request, False = it does not, None = the model's own setting
                 in LM Studio. Sent as reasoning_effort ("medium" / "none"): tested on LM Studio 0.4.27 with new
                 Teto (Gemma 4) on 2026-11-09; the thinking comes back apart from the answer and is not shown.
    Raises LLMError on any failure; never returns error text as an answer.
    """
    try:
        model_id = resolve_model(model, cached_models())
    except LLMError:  # maybe a model downloaded in the last few seconds: ask once more, fresh
        forget_models()
        model_id = resolve_model(model, cached_models())
    if timeout is None:
        timeout = config.TIMEOUT_BY_ALIAS.get(model, config.TIMEOUT_DEFAULT)

    msgs = [dict(m) for m in messages]
    if images:
        if not msgs or msgs[-1].get("role") != "user" or not isinstance(
            msgs[-1].get("content"), str
        ):
            raise LLMError("images need a final user message with plain text content")
        parts = [{"type": "text", "text": msgs[-1]["content"]}]
        parts += [
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{img}"}}
            for img in images
        ]
        msgs[-1]["content"] = parts

    payload = {
        "model": model_id,
        "messages": msgs,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if think is not None:
        payload["reasoning_effort"] = THINK_EFFORT if think else "none"
    if json_schema is not None:
        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "reply", "strict": True, "schema": json_schema},
        }

    asked = time.perf_counter()
    data = _request("/chat/completions", payload, timeout)
    if usage is not None:
        usage.update(_usage_of(data), seconds=time.perf_counter() - asked)
    try:
        choice = data["choices"][0]
        raw = choice["message"].get("content") or ""
        finish = choice.get("finish_reason")
    except (KeyError, IndexError, TypeError, AttributeError) as exc:
        raise LLMError(f"Unexpected response shape: {str(data)[:300]}") from exc

    text = _clean(raw)
    if usage is not None:  # hidden thinking costs time (2026-10-14: ~21 s of a ~23 s step), so say how much
        thought = choice["message"].get("reasoning_content") or choice["message"].get("reasoning") or ""
        inline = len(raw) - len(text) if "<think>" in raw or "</think>" in raw else 0
        if isinstance(thought, str) and len(thought) + inline > 0:
            usage["thought_chars"] = len(thought) + inline
    if finish == "length":
        _log.warning(
            "reply from %s hit max_tokens=%s and may be cut off", model_id, max_tokens
        )
    if raw.count("<think>") > raw.count("</think>"):
        _log.warning(
            "reply from %s had an unclosed <think> block; text after it was dropped",
            model_id,
        )
    if not text:
        hint = (
            " (ran out of max_tokens while thinking; try 2048 or more)"
            if finish == "length"
            else ""
        )
        raise LLMError(f"Model '{model_id}' returned an empty answer{hint}")
    return text


def _selftest(names):
    try:
        available = list_models()
    except LLMError as exc:
        print(f"FAIL server: {exc}")
        return 1
    print("Server offers:", ", ".join(available))
    failures = 0
    for name in names:
        start = time.perf_counter()
        try:
            answer = chat(
                [{"role": "user", "content": "Reply with exactly one word: ok"}],
                model=name,
                temperature=0,
                max_tokens=1024,
            )
            print(f"OK   {name:5} {time.perf_counter() - start:6.1f}s  {answer[:60]!r}")
        except LLMError as exc:
            failures += 1
            print(f"FAIL {name}: {exc}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(_selftest(sys.argv[1:] or ["teto", "miku"]))
