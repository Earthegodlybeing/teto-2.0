"""toolbox.py - small, safe tools Teto runs WITHOUT asking a model: calculator, time, memory, files.

Every tool declares its name, a description, its inputs (name -> type, required), the
permission it needs and a timeout. Registry.run() checks the inputs and the permission, runs
the tool, and always returns a ToolResult (ok, output, error, seconds): a tool that fails says
so, and nothing is ever reported as done unless the tool itself returned.

Permissions (config.TOOL_PERMISSIONS turns them on, config.TOOLS_DISABLED switches tools off):
  none    pure computation (calculator, time)
  read    reads files, only inside config.FILE_ROOTS, never secrets, never outside them
  memory  reads or changes the long-term memory (memory.py)
There is no shell tool and no tool that writes files: those would need a popup design first.
The timeout stops WAITING for a tool; Python cannot kill a running thread, so tools are kept
small and bounded by design (scan limits, size limits, exponent limits).
"""
import ast
import math
import operator
import os
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import config
import memory as memory_module


class ToolProblem(ValueError):
    """Wrong inputs, or a tool that cannot do what was asked. Turned into ToolResult(ok=False)."""


@dataclass(frozen=True)
class ToolResult:
    ok: bool
    output: str = ""
    error: str = ""
    seconds: float = 0.0

    def text(self):
        return self.output if self.ok else f"[failed] {self.error}"


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    run: object  # function(**inputs) -> str
    params: dict = field(default_factory=dict)  # name -> (type, required)
    permission: str = "none"
    timeout: float = 5.0


def _coerce(name, value, kind):
    if kind is int and isinstance(value, str) and value.strip().lstrip("#").isdigit():
        return int(value.strip().lstrip("#"))
    if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
        raise ToolProblem(f"'{name}' must be {kind.__name__}")
    return value


class Registry:
    def __init__(self, tools=(), allowed=None, disabled=None):
        self.allowed = set(config.TOOL_PERMISSIONS if allowed is None else allowed)
        self.disabled = set(config.TOOLS_DISABLED if disabled is None else disabled)
        self._tools = {}
        for tool in tools:
            self.add(tool)

    def add(self, tool):
        if tool.name in self._tools:
            raise ValueError(f"two tools are called {tool.name}")
        self._tools[tool.name] = tool

    def available(self):
        return [t for t in self._tools.values() if t.name not in self.disabled and t.permission in self.allowed]

    def describe(self):
        lines = []
        for tool in self._tools.values():
            off = " (switched off)" if tool not in self.available() else ""
            inputs = ", ".join(f"{n}{'' if req else '?'}" for n, (_, req) in tool.params.items())
            lines.append(f"{tool.name}({inputs}) [{tool.permission}]{off}: {tool.description}")
        return lines

    def check(self, name, args):
        """The tool and its validated inputs. Raises ToolProblem."""
        tool = self._tools.get(name)
        if tool is None:
            raise ToolProblem(f"there is no tool called '{name}'")
        if name in self.disabled:
            raise ToolProblem(f"the tool '{name}' is switched off (config.TOOLS_DISABLED)")
        if tool.permission not in self.allowed:
            raise ToolProblem(f"'{name}' needs the '{tool.permission}' permission, which is off (config.TOOL_PERMISSIONS)")
        if not isinstance(args, dict):
            raise ToolProblem("the inputs must be a dict")
        unknown = set(args) - set(tool.params)
        if unknown:
            raise ToolProblem(f"'{name}' does not take {', '.join(sorted(unknown))}")
        clean = {}
        for param, (kind, required) in tool.params.items():
            if param not in args or args[param] in (None, ""):
                if required:
                    raise ToolProblem(f"'{name}' needs '{param}'")
                continue
            clean[param] = _coerce(param, args[param], kind)
        return tool, clean

    def run(self, name, args=None):
        started = time.perf_counter()
        try:
            tool, clean = self.check(name, args or {})
        except ToolProblem as exc:
            return ToolResult(False, error=str(exc), seconds=time.perf_counter() - started)
        box = {}

        def work():
            try:
                box["output"] = str(tool.run(**clean))
            except (ToolProblem, memory_module.MemoryProblem) as exc:
                box["error"] = str(exc)
            except Exception as exc:  # noqa: BLE001 - a tool bug must become a failed result, not a crash
                box["error"] = f"{type(exc).__name__}: {exc}"

        worker = threading.Thread(target=work, daemon=True)
        worker.start()
        worker.join(tool.timeout)
        seconds = time.perf_counter() - started
        if worker.is_alive():
            return ToolResult(False, error=f"'{name}' took longer than {tool.timeout:g} s", seconds=seconds)
        if "error" in box:
            return ToolResult(False, error=box["error"], seconds=seconds)
        return ToolResult(True, output=box["output"], seconds=seconds)


# -- calculator: arithmetic only, through Python's parser, never eval() --------------------------

_OPERATORS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow,
}  # fmt: skip
_FUNCTIONS = {
    "sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan, "log": math.log, "ln": math.log,
    "log10": math.log10, "exp": math.exp, "abs": abs, "round": round, "floor": math.floor, "ceil": math.ceil,
}  # fmt: skip
_CONSTANTS = {"pi": math.pi, "e": math.e, "tau": math.tau}
MAX_EXPONENT = 1000


def _value(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.Name) and node.id in _CONSTANTS:
        return _CONSTANTS[node.id]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = _value(node.operand)
        return value if isinstance(node.op, ast.UAdd) else -value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPERATORS:
        left, right = _value(node.left), _value(node.right)
        if isinstance(node.op, ast.Pow) and (abs(right) > MAX_EXPONENT or abs(left) > 10**6):
            raise ToolProblem("that power is too big to work out")
        try:
            return _OPERATORS[type(node.op)](left, right)
        except ZeroDivisionError as exc:
            raise ToolProblem("division by zero") from exc
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCTIONS and not node.keywords:
        try:
            return _FUNCTIONS[node.func.id](*[_value(a) for a in node.args])
        except (ValueError, TypeError) as exc:
            raise ToolProblem(f"{node.func.id}: {exc}") from exc
    raise ToolProblem("only numbers, + - * / // % ^, brackets and sqrt, sin, cos, tan, log, exp, abs, round are allowed")


def calculate(expression):
    text = expression.strip().rstrip("=?").replace("^", "**").replace("×", "*").replace("÷", "/")
    text = re.sub(r"(?<=\d)\s*[xX]\s*(?=\d)", "*", text)  # 12 x 7
    if not text or len(text) > 200:
        raise ToolProblem("give a calculation of at most 200 characters")
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as exc:
        raise ToolProblem(f"I can't read '{expression}' as a calculation") from exc
    value = _value(tree.body)
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise ToolProblem("the result is not a finite number")
        if value.is_integer() and abs(value) < 1e15:
            value = int(value)
    if isinstance(value, int) and len(str(abs(value))) > 60:
        return f"{float(value):.12g}"
    return str(value) if isinstance(value, int) else f"{value:.12g}"


def current_time(clock=None):
    now = (clock or datetime.now)()
    if now.tzinfo is None:  # a plain local time: add this PC's zone (Windows names it in full)
        now = now.astimezone()
    return f"{now:%A %d %B %Y, %H:%M} ({now.tzname()})"


# -- files: read-only, inside the allowed folders ------------------------------------------------

TEXT_SUFFIXES = {".py", ".md", ".txt", ".json", ".toml", ".yml", ".yaml", ".ps1", ".cfg", ".ini", ".csv", ".html", ".css", ".js"}
SKIP_DIRS = {".git", ".venv", "venv", "env", "__pycache__", ".ruff_cache", "node_modules", "logs", "snapshots", "data"}
_PRIVATE_NAME = re.compile(r"^\.env|\.(?:key|pem|pfx|p12|kdbx)$|^id_(?:rsa|ed25519|ecdsa)|secret|credential|token", re.IGNORECASE)
MAX_SCAN_FILES = 2000
MAX_FILE_BYTES = 1_000_000
MAX_READ_CHARS = 4000


def _roots(roots=None):
    found = [Path(r).resolve() for r in (roots if roots is not None else config.FILE_ROOTS)]
    return found or [Path(__file__).parent.resolve()]


def _allowed(path, roots):
    """Inside an allowed folder (after following links), not in a skipped folder, not a secret file."""
    resolved = Path(path).resolve()
    for root in roots:
        if resolved == root or resolved.is_relative_to(root):
            inside = resolved.relative_to(root).parts
            if any(part in SKIP_DIRS for part in inside[:-1]) or _PRIVATE_NAME.search(resolved.name):
                return None
            return resolved
    return None


def _text_files(roots):
    """Text files under the roots; skipped folders (.venv, .git, logs...) are never even walked."""
    count = 0
    for root in roots:
        for folder, dirs, files in os.walk(root):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            for name in sorted(files):
                path = Path(folder) / name
                if path.suffix.lower() not in TEXT_SUFFIXES or _allowed(path, roots) is None:
                    continue
                try:
                    if path.stat().st_size > MAX_FILE_BYTES:
                        continue
                except OSError:
                    continue
                count += 1
                if count > MAX_SCAN_FILES:
                    return
                yield root, path


def find_in_files(text, roots=None, limit=20):
    """File names and lines that contain the text (not case-sensitive)."""
    needle = text.strip().casefold()
    if len(needle) < 2:
        raise ToolProblem("give at least 2 characters to look for")
    roots, hits = _roots(roots), []
    for root, path in _text_files(roots):
        shown = path.relative_to(root).as_posix()
        if needle in path.name.casefold():
            hits.append(f"{shown} (file name)")
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for number, line in enumerate(lines, 1):
            if needle in line.casefold():
                hits.append(f"{shown}:{number}: {line.strip()[:120]}")
                if len(hits) >= limit:
                    return "\n".join(hits) + f"\n(stopped at {limit} matches)"
    return "\n".join(hits) if hits else f"nothing contains '{text.strip()}' in {', '.join(str(r) for r in roots)}"


def read_file(path, roots=None):
    roots = _roots(roots)
    wanted = Path(path)
    candidates = [wanted] if wanted.is_absolute() else [root / wanted for root in roots]
    for candidate in candidates:
        allowed = _allowed(candidate, roots)
        if allowed is not None and allowed.is_file():
            if allowed.suffix.lower() not in TEXT_SUFFIXES:
                raise ToolProblem(f"{path} is not a text file I read")
            text = allowed.read_text(encoding="utf-8", errors="replace")
            cut = f"\n(first {MAX_READ_CHARS} of {len(text)} characters)" if len(text) > MAX_READ_CHARS else ""
            return text[:MAX_READ_CHARS] + cut
    raise ToolProblem(f"I can't read {path}: only text files inside {', '.join(str(r) for r in roots)} (not secrets, logs or data)")


# -- the set Teto uses ---------------------------------------------------------------------------


def build_registry(store=None, roots=None, clock=None, allowed=None, disabled=None):
    """All tools; the memory ones only when a MemoryStore is given."""
    tools = [
        Tool("calculator", "works out arithmetic: 2*(3+4), 2^10, sqrt(2), 15% of 80 as 0.15*80",
             calculate, {"expression": (str, True)}),
        Tool("time", "the current date and time on this PC", lambda: current_time(clock)),
        Tool("find", "looks for text in the names and lines of files in the allowed folders",
             lambda text: find_in_files(text, roots), {"text": (str, True)}, "read", 10.0),
        Tool("read_file", "shows a text file from the allowed folders (first 4000 characters)",
             lambda path: read_file(path, roots), {"path": (str, True)}, "read"),
    ]  # fmt: skip
    if store is not None:

        def remember(text, kind="note"):
            number, new = store.add(text, kind, source="you")
            return f"remembered as #{number}" if new else f"I already had that, as #{number}"

        def recall(words):
            found = store.search(words, limit=5)
            return "\n".join(m.line() for m in found) if found else "nothing in my memory matches that"

        def memories():
            kept = store.all()
            own = [m for m in kept if not m.is_auto]
            auto = [m for m in kept if m.is_auto]
            lines = [m.line() for m in own]
            if auto:
                lines += [m.line() for m in auto[-10:]]
                if len(auto) > 10:
                    lines.append(f"(and {len(auto) - 10} older automatic notes: see the Memory page)")
            return "\n".join(lines) if lines else "my memory is empty"

        def forget(number):
            return f"forgot #{number}: {store.delete(number).text}"

        def fix(number, text):
            return f"corrected: {store.update(number, text).line()}"

        tools += [
            Tool("remember", "keeps a fact, preference, decision or note for later chats", remember,
                 {"text": (str, True), "kind": (str, False)}, "memory"),
            Tool("recall", "finds kept memories by their words", recall, {"words": (str, True)}, "memory"),
            Tool("memories", "lists everything kept, with numbers", memories, {}, "memory"),
            Tool("forget", "deletes memory number N", forget, {"number": (int, True)}, "memory"),
            Tool("fix", "replaces the text of memory number N", fix, {"number": (int, True), "text": (str, True)}, "memory"),
        ]  # fmt: skip
    return Registry(tools, allowed, disabled)
