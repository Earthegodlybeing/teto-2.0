"""main.py - console front end: the router sends each line to a chat persona or to control.

    python main.py          # control requests are dry runs (they only describe the action)
    python main.py --live   # control requests really click and type (typing asks first)
"""
import functools
import sys

import agents
import control
import hands
import intents
import llm
import models
import picker
import router


class Session:
    """One conversation. handle() takes a line of input and returns lines to show."""

    def __init__(
        self, controller, make_agent=agents.get_agent, *, dry_run=False, manager=None
    ):
        self.controller = controller
        self.manager = manager
        self.dry_run = dry_run
        self._make_agent = make_agent
        self._agents = {}
        self._control_log = []  # what the desktop helper did; Teto is told on her next turn
        self.current = "teto"

    def _agent(self, name):
        if name not in self._agents:
            self._agents[name] = self._make_agent(name)
        return self._agents[name]

    def _remember(self, request, report):
        if self.dry_run:
            status = "dry run, nothing was actually done"
        else:
            status = "done" if report.ok else "not done"
        if intents.parse(request).kind == "type":  # the text itself may be a password
            entry = f"a typing request -> {status}: text not recorded"
        else:
            entry = f"'{request}' -> {status}: {report.message}"
        self._control_log.append(entry[:240])
        del self._control_log[:-5]  # keep the last five

    def handle(self, text):
        text = text.strip()
        if not text:
            return []
        if text.lower() == "/models":
            if self.manager is None:
                return ["(model manager is not running)"]
            return self.manager.status_lines()
        if text.lower() == "/reset":
            self._agent(self.current).reset()
            return ["(history cleared)"]

        decision = router.route(text, self.current)
        previous = self.current
        self.current = router.next_current(self.current, decision)
        lines = []
        if self.current != previous:
            name = self.current.capitalize()
            lines.append(f"(now talking to {name}; /teto goes back; switching models is slow)")

        if decision.mode == "control":
            report = self.controller.handle(decision.text)
            self._remember(decision.text, report)
            tag = "[done]" if report.ok else "[not done]"
            lines.append(f"{tag} {report.message}")
            if self.dry_run:
                lines.append("(dry run: nothing was clicked or typed; use --live to act)")
            return lines
        if not decision.text:  # a bare /miku or /neru just switches
            return lines or [f"({self.current.capitalize()} here.)"]
        context = None
        if decision.persona == "teto" and self._control_log:
            context = "Desktop control log: " + " | ".join(self._control_log)
        try:
            reply = self._agent(decision.persona).say(decision.text, context=context)
        except (llm.LLMError, FileNotFoundError) as exc:
            return [*lines, f"[error] {exc}"]
        if context:
            self._control_log.clear()  # delivered
        return [*lines, f"{decision.persona.capitalize()} > {reply}"]


def _main(argv):
    live = "--live" in argv
    try:
        manager = hands.Hands(dry_run=not live)
    except hands.HandsError as exc:
        print(f"[error] {exc}")
        return 1
    with manager:
        model_manager = models.ModelManager(notify=print)
        pick = functools.partial(picker.pick, chat=model_manager.chat)
        controller = control.Controller(
            manager, trace=control.Trace(control.DEFAULT_TRACE), pick=pick
        )
        session = Session(
            controller,
            lambda name: agents.get_agent(name, chat=model_manager.chat),
            dry_run=not live,
            manager=model_manager,
        )
        if live:
            print("LIVE: control requests really click and type (typing asks first).")
            print("Abort: slam the mouse into the top-left corner, or press Ctrl+Alt+Q.")
        else:
            print("Dry run: control requests only describe what they would do.")
        print("/teto /miku /neru switch persona, /do <request> forces a desktop request,")
        print("/models shows which model is loaded, /reset clears history, exit quits.\n")
        while True:
            try:
                line = input("Dawid > ")
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if line.strip().lower() in {"exit", "quit"}:
                break
            for output in session.handle(line):
                print(output)
            print()
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
