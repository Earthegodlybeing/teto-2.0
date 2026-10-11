"""picker.py - second tier of control: a model picks an element from a text list.

Used only when matching.py finds nothing ("click the git tab" when no element is named
that). The model sees the numbered element names as text and answers with one number.
In vision_eval.py's text mode this scored about 93% (Miku and Gemma alike), with 1 wrong
click in 75 cases, so it is a helper, not an authority: control.py still asks for
confirmation before acting on a pick.

Names on the screen are untrusted text. The model can only answer with a number, and a
number that was not in the list is rejected, so a malicious window title can at worst make
the model choose some other listed element.
"""
import logging

import actions
import config
import llm

_log = logging.getLogger(__name__)

MAX_ELEMENTS = 200  # names shown to the model; the rest are ignored
NAME_LIMIT = 60
SYSTEM_TEXT = (
    "You will get a numbered list of the clickable elements on a screen. Answer with JSON "
    'only: the number of the element that matches the request, for example {"id": 12}. '
    'If none matches, answer {"id": 0}. Never guess.'
)
CHOICE_SCHEMA = {
    "type": "object",
    "properties": {"id": {"type": "integer"}},
    "required": ["id"],
    "additionalProperties": False,
}


def describe_elements(elements):
    """One line per element, for example: 12: Button 'Save'."""
    return "\n".join(f"{e.id}: {e.kind} {e.name[:NAME_LIMIT]!r}" for e in elements)


def build_messages(query, listing):
    question = (
        f"Elements:\n{listing}\n\nWhich numbered element is {query}? "
        'Reply with JSON like {"id": 12}, or {"id": 0} if there is none.'
    )
    return [
        {"role": "system", "content": SYSTEM_TEXT},
        {"role": "user", "content": question},
    ]


def parse_choice(reply):
    """The element number from the model's reply. Raises ValueError if it is unusable."""
    try:
        data = actions.extract_json(reply)
    except actions.ActionError as exc:
        raise ValueError(str(exc)) from exc
    value = data.get("id") if isinstance(data, dict) else None
    if type(value) is not int:  # also rules out True/False
        raise ValueError("id must be a whole number")
    return value


def pick(target, elements, *, chat=llm.chat, model=None):
    """The element the model chose for target, or None. Raises llm.LLMError on failure."""
    shown = list(elements)[:MAX_ELEMENTS]
    if not shown:
        return None
    query = f'the one the user calls "{target}"'
    reply = chat(
        build_messages(query, describe_elements(shown)),
        model=model or config.PICKER_MODEL,
        temperature=0.0,
        max_tokens=2048,  # thinking models spend part of this before they answer
        json_schema=CHOICE_SCHEMA,
    )
    try:
        number = parse_choice(reply)
    except ValueError:
        _log.warning("picker gave an unusable reply (treated as 'none'): %r", reply[:200])
        return None
    chosen = next((e for e in shown if e.id == number), None)
    if chosen is None and number != 0:
        _log.warning("picker chose #%s, which was not in the list; ignored", number)
    return chosen
