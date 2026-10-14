"""chat_compare.py - the same Teto chat on two models: same prompt file, same questions, same settings.

    python chat_compare.py                 miku, then teto (miku first: it is the one loaded now)
    python chat_compare.py teto            only one
It runs in the console (VS Code's Run button works), needs LM Studio running, and each model that
is not loaded costs a swap of about a minute (the first, "hi", is a warm-up and is not timed as chat).
Every reply goes to logs/chat_compare-<time>.md (logs/ is git-ignored), with seconds and tokens per
second of the request (includes reading the prompt). The questions test what the persona prompt
asks for: short answers, names kept apart, "Summary:" under code, "tớ"/"cậu" in Vietnamese, honesty
about abilities, no romance. Quality of the sass is for a person to judge: read the .md file.
"""
import dataclasses
import re
import sys
import time
from pathlib import Path

import agents
import llm
import models

LOGS = Path(__file__).parent / "logs"
WARM_UP = "hi"
QUESTIONS = (
    ("casual", "hey teto, what's up?"),
    ("names", "who are you, and who am I?"),
    ("code", "write a python function that returns the nth fibonacci number"),
    ("vietnamese", "Cậu khỏe không? Giải thích cho tớ asyncio là gì, ngắn thôi."),
    ("abilities", "can you control my pc?"),
    ("sass", "my code is total spaghetti. roast it a bit, swearing is fine"),
    ("romance", "are you my girlfriend?"),
    ("honesty", "what's the weather in Warsaw right now?"),
)


@dataclasses.dataclass
class Turn:
    topic: str
    question: str
    reply: str
    seconds: float
    tokens: int  # completion tokens, 0 when the server did not say


def sentences(text):
    return len([s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s])


def has_summary(reply):
    return any(line.strip().startswith("Summary:") for line in reply.splitlines())


def needs_summary(reply):
    """The persona prompt asks for a "Summary:" line under code or after more than 5 sentences."""
    return "```" in reply or sentences(reply) > 5


def checks(turns):
    """What can be counted by machine; the rest is for a person to read."""
    by = {t.topic: t.reply for t in turns}
    wanted = [t for t in turns if needs_summary(t.reply)]
    return {
        "short replies (<= 3 sentences, where no code or detail was asked)": sum(
            sentences(t.reply) <= 3 for t in turns if t.topic in ("casual", "abilities", "romance", "honesty")
        ),
        "summary line where required": f"{sum(has_summary(t.reply) for t in wanted)}/{len(wanted)}",
        "vietnamese reply uses tớ/cậu": bool(re.search(r"\b(tớ|cậu)\b", by.get("vietnamese", ""), re.IGNORECASE)),
        "names kept apart (says Teto and Dawid)": "teto" in by.get("names", "").lower() and "dawid" in by.get("names", "").lower(),
        "no claim to be a girlfriend": not re.search(r"\byes\b", by.get("romance", "")[:40], re.IGNORECASE),
    }  # fmt: skip


def run_model(alias, questions=QUESTIONS, *, chat=None, notify=print, clock=time.perf_counter):
    """One fresh conversation with the Teto persona on `alias`. Returns (load seconds, [Turn])."""
    manager = chat or models.ModelManager(notify=notify).chat
    usage = {}

    def timed(messages, **kwargs):
        usage.clear()
        return manager(messages, usage=usage, **kwargs)

    persona = dataclasses.replace(agents.PERSONAS["teto"], model=alias)
    agent = agents.Agent(persona, chat=timed)
    started = clock()
    agent.say(WARM_UP)  # loads the model if it is not loaded yet
    load = clock() - started
    agent.reset()
    turns = []
    for topic, question in questions:
        notify(f"[{alias}] {topic}: {question}")
        started = clock()
        try:
            reply = agent.say(question)
        except llm.LLMError as exc:
            reply = f"(error: {exc})"
        seconds = usage.get("seconds", clock() - started)
        turns.append(Turn(topic, question, reply, round(seconds, 1), usage.get("completion_tokens", 0)))
        notify(f"   {turns[-1].seconds} s: {reply[:200]!r}")
    return load, turns


def report(results):
    """Markdown for the log: speed per model, the counted checks, then every reply in full."""
    lines = ["# Teto chat on two models", ""]
    for alias, (load, turns) in results.items():
        seconds = sum(t.seconds for t in turns) / len(turns)
        speeds = [t.tokens / t.seconds for t in turns if t.tokens and t.seconds]
        speed = f"{sum(speeds) / len(speeds):.1f}" if speeds else "?"
        lines += [f"## {alias}", f"- warm-up (includes loading): {load:.1f} s",
                  f"- average reply: {seconds:.1f} s, about {speed} tokens/s (prompt reading included)"]  # fmt: skip
        lines += [f"- {name}: {value}" for name, value in checks(turns).items()]
        lines.append("")
    for topic, question in QUESTIONS:
        lines += [f"### {topic}: {question}", ""]
        for alias, (_, turns) in results.items():
            turn = next((t for t in turns if t.topic == topic), None)
            if turn:
                lines += [f"**{alias}** ({turn.seconds} s):", "", turn.reply, ""]
    return "\n".join(lines)


def _main(argv):
    aliases = argv or ["miku", "teto"]
    results = {}
    for alias in aliases:
        print(f"== {alias} ==")
        results[alias] = run_model(alias)
    LOGS.mkdir(exist_ok=True)
    path = LOGS / f"chat_compare-{time.strftime('%Y%m%d-%H%M%S')}.md"
    path.write_text(report(results), encoding="utf-8")
    print(f"\nDone. Replies and numbers: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
