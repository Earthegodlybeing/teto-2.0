"""models.py - knows which model LM Studio has loaded, and warns before a slow swap.

On 8 GB of VRAM only one model fits, so asking for a different one makes LM Studio unload
the current model and load the new one (16-24 s). This module does not load or unload
anything itself (LM Studio does that on demand); it only:
  - asks LM Studio what is loaded (llm.loaded_models) and tells you before a swap happens,
  - measures how long real swaps take and uses that for later warnings,
  - shows the picture with /models.

Use manager.chat as a drop-in for llm.chat. It never breaks a chat: if the status check
fails, the call simply goes ahead without a warning.

    manager = ModelManager(notify=print)
    reply = manager.chat(messages, model="miku")
"""
import time
from dataclasses import dataclass

import config
import llm


@dataclass(frozen=True)
class Plan:
    alias: str
    model_id: str
    state: str  # "loaded", "swap" or "unknown"
    certain: bool  # False when guessed from our own last call (server cannot report)
    seconds: float  # estimated swap time (0 when already loaded)


class ModelManager:
    def __init__(
        self,
        *,
        notify=None,
        loaded=llm.loaded_models,
        available=llm.cached_models,  # shared with llm.chat: one listing per 30 s, not two per call
        resolve=llm.resolve_model,
        chat=None,
        clock=time.monotonic,
    ):
        self._notify = notify or (lambda text: None)
        self._loaded = loaded
        self._available = available
        self._resolve = resolve
        self._chat = chat
        self._clock = clock
        self._last_id = None  # model id of our last successful call (fallback knowledge)
        self.measured = {}  # model id -> seconds of the last call that included a swap
        # Called (no arguments) right before a swap, so whatever holds graphics memory can give it back first (the
        # window stops the emotional voice there: her brain always gets the graphics card). Its errors are ignored.
        self.before_swap = None

    def estimate(self, alias, model_id):
        if model_id in self.measured:
            return self.measured[model_id]
        return config.SWAP_SECONDS_BY_ALIAS.get(alias, config.SWAP_SECONDS_DEFAULT)

    def plan(self, alias):
        """What would happen if we asked for this model now. Raises llm.LLMError."""
        model_id = self._resolve(alias, self._available())
        loaded = self._loaded()
        if loaded is not None:
            state, certain = ("loaded" if model_id in loaded else "swap"), True
        elif self._last_id is None:
            state, certain = "unknown", False
        else:
            state, certain = ("loaded" if model_id == self._last_id else "swap"), False
        seconds = self.estimate(alias, model_id) if state == "swap" else 0.0
        return Plan(alias, model_id, state, certain, seconds)

    def chat(self, messages, *, model, **kwargs):
        """llm.chat plus a heads-up before a swap and a stopwatch around it."""
        try:
            plan = self.plan(model)
        except llm.LLMError:
            plan = None  # the real call below will raise the proper error
        swapping = plan is not None and plan.state == "swap"
        if swapping:
            maybe = "" if plan.certain else "probably "
            self._notify(
                f"(loading {plan.alias} - {maybe}a model swap, about {plan.seconds:.0f} s...)"
            )
            if self.before_swap is not None:
                try:
                    self.before_swap()
                except Exception as exc:  # noqa: BLE001 - freeing memory is a courtesy; the chat goes ahead anyway
                    self._notify(f"(could not free graphics memory first: {exc})")
        chat = self._chat or llm.chat  # looked up late so tests can patch llm.chat
        start = self._clock()
        reply = chat(messages, model=model, **kwargs)
        if plan is not None:
            self._last_id = plan.model_id
            if swapping:  # includes generation time, so slightly high; good enough
                self.measured[plan.model_id] = self._clock() - start
        return reply

    def status_lines(self):
        """Lines for /models: every persona, its real model id and whether it is loaded."""
        try:
            available = self._available()
        except llm.LLMError as exc:
            return [f"[error] {exc}"]
        loaded = self._loaded()
        lines = []
        for alias in config.MODEL_ALIASES:
            try:
                model_id = self._resolve(alias, available)
            except llm.LLMError:
                lines.append(f"{alias:5} not found in LM Studio")
                continue
            if loaded is None:
                state = "unknown (LM Studio cannot say what is loaded)"
            elif model_id in loaded:
                state = "LOADED"
            else:
                state = f"not loaded (swap ~{self.estimate(alias, model_id):.0f} s)"
            lines.append(f"{alias:5} {model_id}: {state}")
        if loaded is None and self._last_id:
            lines.append(f"(my guess from the last call: {self._last_id} is loaded)")
        return lines

    def loaded_summary(self):
        """Short text for a status bar: 'teto', 'miku', 'none loaded', 'unknown', 'offline'."""
        try:
            available = self._available()
        except llm.LLMError:
            return "LM Studio offline"
        loaded = self._loaded()
        if loaded is None:
            return "unknown"
        names = []
        for alias in config.MODEL_ALIASES:
            try:
                if self._resolve(alias, available) in loaded:
                    names.append(alias)
            except llm.LLMError:
                continue
        return ", ".join(names) or "none loaded"

