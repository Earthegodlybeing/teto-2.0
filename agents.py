"""agents.py - a persona is a prompt file + a model alias + sampling settings + history.

Usage:
    from agents import get_agent
    teto = get_agent("teto")
    print(teto.say("hello"))

Manual test against your real server:
    python agents.py teto
"""
import sys
from dataclasses import dataclass
from pathlib import Path

import llm

PROMPT_DIR = Path(__file__).parent / "prompts"
THINK_MAX_TOKENS = 4096  # thinking and the answer share this budget (a hard question can think 2000+ tokens)
THINK_TIMEOUT = 600  # seconds: new Teto writes ~15 tokens a second, so a long think takes minutes


@dataclass(frozen=True)
class Persona:
    name: str
    model: str  # alias from config.MODEL_ALIASES, or an exact model id
    prompt_file: str
    temperature: float = 0.8
    max_tokens: int = 512
    use_profile: bool = False  # append prompts/profile.local.md (private, git-ignored)


PERSONAS = {
    "teto": Persona(
        "teto", "teto", "teto.md", temperature=0.8, max_tokens=512, use_profile=True
    ),
    "miku": Persona("miku", "miku", "miku.md", temperature=0.3, max_tokens=2048),
    # Neru is a reasoning model: it needs a big token budget for thinking.
    "neru": Persona("neru", "neru", "neru.md", temperature=0.4, max_tokens=4096),
}


def _profile_path():
    return PROMPT_DIR / "profile.local.md"


class Agent:
    def __init__(self, persona, *, max_turns=12, chat=None):
        self.persona = persona
        self._chat = chat  # e.g. ModelManager.chat; None means llm.chat (looked up late)
        self.max_turns = max_turns
        path = PROMPT_DIR / persona.prompt_file
        try:
            # utf-8-sig also accepts files that Windows tools saved with a BOM.
            self.system_prompt = path.read_text(encoding="utf-8-sig").strip()
        except FileNotFoundError:
            raise FileNotFoundError(
                f"Prompt file missing: {path} (persona prompts live in prompts/)"
            ) from None
        profile = _profile_path()
        if persona.use_profile and profile.exists():
            self.system_prompt += "\n\n" + profile.read_text(encoding="utf-8-sig").strip()
        self.history = []

    def say(self, user_text, images=None, context=None, memory=None, think=False):
        """Send one user message and return the reply. Raises llm.LLMError on failure.

        context is a short factual note (for example what the desktop helper just did).
        It is placed in front of the message, in square brackets, and kept in the history.
        memory is long-term memory found for this message (memory.py): added to the system prompt
        for THIS call only, never to the history, so the history stays the real conversation.
        One system message, not two: some chat templates (Gemma) accept only one.
        think: the model thinks before it answers (the Think button; llm.chat's think). Only the answer is kept.
        """
        user_text = user_text.strip()
        if not user_text:
            raise ValueError("empty message")
        content = f"[{context}]\n{user_text}" if context else user_text
        system = f"{self.system_prompt}\n\n{memory}" if memory else self.system_prompt
        messages = [
            {"role": "system", "content": system},
            *self.history,
            {"role": "user", "content": content},
        ]
        extra = {}
        if think:
            extra = {"think": True, "timeout": THINK_TIMEOUT}
        reply = (self._chat or llm.chat)(
            messages,
            model=self.persona.model,
            images=images,
            temperature=self.persona.temperature,
            max_tokens=max(self.persona.max_tokens, THINK_MAX_TOKENS) if think else self.persona.max_tokens,
            **extra,
        )
        # Commit to history only after success; images are never stored.
        self.history += [
            {"role": "user", "content": content},
            {"role": "assistant", "content": reply},
        ]
        self.history = self.history[-2 * self.max_turns :]
        return reply

    def reset(self):
        self.history.clear()


def get_agent(name, *, chat=None):
    try:
        return Agent(PERSONAS[name], chat=chat)
    except KeyError:
        raise ValueError(f"Unknown persona '{name}'. Known: {sorted(PERSONAS)}") from None


def _chat_cli(name):
    agent = get_agent(name)
    print(f"Chatting with {name}. Type 'exit' to quit, 'reset' to clear history.")
    while True:
        try:
            text = input("Dawid > ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if text.lower() in {"exit", "quit"}:
            return 0
        if text.lower() == "reset":
            agent.reset()
            print("(history cleared)")
            continue
        if not text:
            continue
        try:
            print(f"{name.capitalize()} > {agent.say(text)}\n")
        except llm.LLMError as exc:
            print(f"[error] {exc}\n")


if __name__ == "__main__":
    sys.exit(_chat_cli(sys.argv[1] if len(sys.argv) > 1 else "teto"))
