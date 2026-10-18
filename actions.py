"""actions.py - the only desktop actions Teto may request, with strict validation.

The model proposes an action as JSON; parse_action() turns it into an Action or raises
ActionError. Nothing in this module touches the desktop (that is hands.py).
"""
import json
from dataclasses import dataclass

ALLOWED_KINDS = ("move", "click", "type", "press", "scroll")
RISKY_KINDS = ("type", "press")  # these ask for confirmation before they run
BUTTONS = ("left", "right")
MAX_TYPE_CHARS = 200
MAX_SCROLL = 20

# Single keys that may be pressed. Deliberately no delete, no function keys.
SINGLE_KEYS = (
    "enter", "tab", "esc", "backspace", "space", "up", "down", "left", "right",
    "pageup", "pagedown", "home", "end", "win",
)  # fmt: skip
# Key combinations that may be pressed. Anything else is refused (no alt+f4, no win+r).
COMBOS = (
    "ctrl+a", "ctrl+c", "ctrl+v", "ctrl+x", "ctrl+z", "ctrl+y", "ctrl+f", "ctrl+l",
    "ctrl+t", "ctrl+s", "ctrl+tab", "ctrl+shift+tab", "alt+tab", "alt+left", "alt+right",
)  # fmt: skip
ALIASES = {
    "control": "ctrl",
    "escape": "esc",
    "return": "enter",
    "windows": "win",
    "pgup": "pageup",
    "pgdn": "pagedown",
}

# JSON schema for LM Studio's structured output (llm.chat(json_schema=ACTION_SCHEMA)).
ACTION_SCHEMA = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": list(ALLOWED_KINDS)},
        "x": {"type": "integer"},
        "y": {"type": "integer"},
        "text": {"type": "string"},
        "key": {"type": "string"},
        "amount": {"type": "integer"},
        "button": {"type": "string", "enum": list(BUTTONS)},
        "double": {"type": "boolean"},
    },
    "required": ["action"],
    "additionalProperties": False,
}


class ActionError(ValueError):
    """The requested action is malformed, out of range, or not allowed."""


@dataclass(frozen=True)
class Action:
    kind: str
    x: int | None = None
    y: int | None = None
    text: str = ""
    keys: tuple[str, ...] = ()
    amount: int = 0
    button: str = "left"
    double: bool = False


def extract_json(text):
    """Return the first JSON object in text, even inside chatter or a code fence."""
    start = text.find("{")
    if start == -1:
        raise ActionError("no JSON object found")
    try:
        obj, _ = json.JSONDecoder().raw_decode(text[start:])
    except json.JSONDecodeError as exc:
        raise ActionError(f"invalid JSON: {exc.msg}") from exc
    return obj


def _as_int(value, name):
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ActionError(f"{name} must be a number")
    if isinstance(value, float):
        if not value.is_integer():
            raise ActionError(f"{name} must be a whole number")
        value = int(value)
    return value


def _point(data, screen_size):
    x = _as_int(data.get("x"), "x")
    y = _as_int(data.get("y"), "y")
    width, height = screen_size
    if not (0 <= x < width and 0 <= y < height):
        raise ActionError(f"({x}, {y}) is outside the {width}x{height} screen")
    return x, y


def _text(value):
    if not isinstance(value, str) or not value:
        raise ActionError("text must be a non-empty string")
    if len(value) > MAX_TYPE_CHARS:
        raise ActionError(f"text is longer than {MAX_TYPE_CHARS} characters")
    if not value.isprintable():
        raise ActionError("text has control characters; use a press action for Enter/Tab")
    if any(ord(char) > 0xFFFF for char in value):
        # Checked live 2026-10-18: an emoji typed as Unicode key events landed at the START of a Qt text box.
        raise ActionError("emoji cannot be typed on the desktop (letters of any language can; the Teto browser types emoji)")
    return value  # any language: hands.py types letters like ż or ế as Unicode key events


def _keys(data):
    raw = data.get("key", data.get("keys"))
    if isinstance(raw, list):
        raw = "+".join(str(part) for part in raw)
    if not isinstance(raw, str) or not raw.strip():
        raise ActionError("press needs a key such as 'enter' or 'ctrl+l'")
    parts = [ALIASES.get(p, p) for p in raw.lower().replace(" ", "").split("+") if p]
    combo = "+".join(parts)
    allowed = SINGLE_KEYS if len(parts) == 1 else COMBOS
    if combo not in allowed:
        raise ActionError(f"key '{combo}' is not allowed")
    return tuple(parts)


def _scroll(value):
    amount = _as_int(value, "amount")
    if amount == 0 or abs(amount) > MAX_SCROLL:
        raise ActionError(f"amount must be between -{MAX_SCROLL} and {MAX_SCROLL}, not 0")
    return amount


def parse_action(raw, screen_size):
    """Validate a model-proposed action (dict, JSON, or text containing JSON)."""
    data = raw if isinstance(raw, dict) else extract_json(str(raw))
    kind = str(data.get("action", "")).lower()
    if kind not in ALLOWED_KINDS:
        raise ActionError(f"action '{kind}' is not allowed ({', '.join(ALLOWED_KINDS)})")
    if kind == "move":
        x, y = _point(data, screen_size)
        return Action("move", x=x, y=y)
    if kind == "click":
        x, y = _point(data, screen_size)
        button = str(data.get("button", "left")).lower()
        if button not in BUTTONS:
            raise ActionError(f"button must be one of {BUTTONS}")
        double = data.get("double", False)
        if not isinstance(double, bool):
            raise ActionError("double must be true or false")
        return Action("click", x=x, y=y, button=button, double=double)
    if kind == "type":
        return Action("type", text=_text(data.get("text")))
    if kind == "press":
        return Action("press", keys=_keys(data))
    return Action("scroll", amount=_scroll(data.get("amount")))


def needs_confirmation(action):
    return action.kind in RISKY_KINDS


def describe(action):
    """Short human-readable description, used in confirmations and logs."""
    if action.kind == "move":
        return f"move the mouse to ({action.x}, {action.y})"
    if action.kind == "click":
        prefix = "double-" if action.double else ""
        return f"{prefix}{action.button}-click at ({action.x}, {action.y})"
    if action.kind == "type":
        return f"type {action.text!r}"
    if action.kind == "press":
        return "press " + "+".join(action.keys)
    direction = "up" if action.amount > 0 else "down"
    return f"scroll {direction} by {abs(action.amount)}"
