# teto-2.0

A local multi-agent AI desktop assistant (Windows, Python, LM Studio).
Personas: Teto (chat and desktop control), Miku (fast coder), Neru (heavy debugger).

    python -m unittest      # tests
    ruff check .            # lint
    python main.py          # console chat, control requests are dry runs
    python main.py --live   # control requests really click (typing asks first)

Commands: /teto /miku /neru, /do <request>, /models, /reset, exit.
See CLAUDE.md for the architecture and rules.
