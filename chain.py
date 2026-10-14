"""chain.py - turns a free-form request into a short list of steps Teto already understands.

Used only when the request is not already a clear list of steps (intents.split_steps).
The model rewrites the request into the SAME small grammar the rule-based parser reads,
and every step is re-checked by intents.parse afterwards. So the model gains no new powers:
it cannot invent an action, and every step still goes through policy.py before it runs.
It only sees your request, never the screen.

Manual test (talks to your LM Studio, does not touch the desktop):
    python chain.py "go to youtube and search for lo-fi"
"""
import json
import sys

import config
import intents
import llm

SCHEMA = {
    "type": "object",
    "properties": {"steps": {"type": "array", "items": {"type": "string"}}},
    "required": ["steps"],
    "additionalProperties": False,
}
SYSTEM = """You turn a request into a short list of desktop steps for a helper program.
Reply with JSON only: {"steps": ["...", "..."]}

The ONLY allowed step forms (lowercase verb first):
  go to <site or domain>        e.g. go to youtube
  open <app or thing>           e.g. open file explorer
  click <name of a visible thing>   e.g. click the search box
  type <text>                   e.g. type lo-fi beats
  press <key>                   enter, tab, esc, up, down, ctrl+f, ctrl+l, ctrl+t
  scroll down | scroll up

Rules:
- At most 8 steps. Keep the user's own words for names and text.
- To search a website: go to it, click the search box, type the query, press enter.
- If the user wants "a song", "a video" or "a result" without naming one, use
  click the first result  (you cannot see the screen, so do not invent a title).
- Never invent other kinds of step. If the request cannot be done with these steps, or it is
  not a desktop request at all, answer {"steps": []}."""


class PlanError(ValueError):
    """The model's plan was unusable. The message says why, in plain words."""


def parse_steps(reply):
    start, end = reply.find("{"), reply.rfind("}")
    if start < 0 or end <= start:
        raise PlanError("the plan was not JSON")
    try:
        data = json.loads(reply[start : end + 1])
        steps = data["steps"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise PlanError("the plan had no 'steps' list") from exc
    if not isinstance(steps, list) or not all(isinstance(s, str) for s in steps):
        raise PlanError("'steps' must be a list of text")
    return [s.strip() for s in steps if s.strip()]


def validate(steps):
    """Every step must be something intents.parse understands; at most CHAIN_MAX_STEPS."""
    if len(steps) > config.CHAIN_MAX_STEPS:
        raise PlanError(f"{len(steps)} steps is too many (the limit is {config.CHAIN_MAX_STEPS})")
    for step in steps:
        if intents.parse(step).kind == "unknown":
            raise PlanError(f"I don't understand the step '{step}'")
    return steps


def plan(request, *, chat=llm.chat, model=None):
    """List of step strings for the request ([] = the model says it is not doable).

    Raises PlanError for an unusable plan, llm.LLMError if the model call fails.
    """
    window, body = intents.leading_window(request)  # "in opera," is handled by code, not the model
    reply = chat(
        [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": body},
        ],
        model=model or config.PICKER_MODEL,
        temperature=0.0,
        max_tokens=2048,
        json_schema=SCHEMA,
    )
    steps = validate(parse_steps(reply))
    if window:  # aim every click/open step at the window the user named
        steps = [
            f"in {window}, {step}"
            if (intent := intents.parse(step)).kind in ("open", "click") and not intent.window
            else step
            for step in steps
        ]
    return steps


def _main(argv):
    if not argv:
        print(__doc__)
        return 2
    try:
        steps = plan(" ".join(argv))
    except (PlanError, llm.LLMError) as exc:
        print(f"[error] {exc}")
        return 1
    print("\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1)) or "(not doable with my steps)")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
