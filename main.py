"""main.py - console front end: the router sends each line to a chat persona or to control.

    python main.py          # control requests are dry runs (they only describe the action)
    python main.py --live   # control requests really click and type (typing asks first)
"""
import sys

import agents
import control
import hands
import llm
import router


class Session:
    """One conversation. handle() takes a line of input and returns lines to show."""

    def __init__(self, controller, make_agent=agents.get_agent):
        self.controller = controller
        self._make_agent = make_agent
        self._agents = {}
        self.current = "teto"

    def _agent(self, name):
        if name not in self._agents:
            self._agents[name] = self._make_agent(name)
        return self._agents[name]

    def handle(self, text):
        text = text.strip()
        if not text:
            return []
        if text.lower() == "/reset":
            self._agent(self.current).reset()
            return ["(history cleared)"]

        decision = router.route(text, self.current)
        previous = self.current
        self.current = router.next_current(self.current, decision)
        lines = []
        if self.current != previous:
            name = self.current.capitalize()
            lines.append(f"(now talking to {name}; switching models can take a while)")

        if decision.mode == "control":
            report = self.controller.handle(decision.text)
            tag = "[done]" if report.ok else "[not done]"
            return [*lines, f"{tag} {report.message}"]
        if not decision.text:  # a bare /miku or /neru just switches
            return lines or [f"({self.current.capitalize()} here.)"]
        try:
            reply = self._agent(decision.persona).say(decision.text)
        except (llm.LLMError, FileNotFoundError) as exc:
            return [*lines, f"[error] {exc}"]
        return [*lines, f"{decision.persona.capitalize()} > {reply}"]


def _main(argv):
    live = "--live" in argv
    try:
        manager = hands.Hands(dry_run=not live)
    except hands.HandsError as exc:
        print(f"[error] {exc}")
        return 1
    with manager:
        controller = control.Controller(manager, trace=control.Trace(control.DEFAULT_TRACE))
        session = Session(controller)
        if live:
            print("LIVE: control requests really click and type (typing asks first).")
            print("Abort: slam the mouse into the top-left corner, or press Ctrl+Alt+Q.")
        else:
            print("Dry run: control requests only describe what they would do.")
        print("/teto /miku /neru switch persona, /do <request> forces a desktop request,")
        print("/reset clears history, exit quits.\n")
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
