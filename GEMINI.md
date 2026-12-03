# Teto 2.0 — Antigravity project rules

Local multi-agent desktop assistant (Windows, Python, LM Studio). Built step by step;
the old code is discarded. Do not recreate old modules or reintroduce ngrok/Twilio.

**Full history**: `CLAUDE.md` holds dated implementation details, measurements, evaluations,
and open questions. Consult it when a detail is not covered here. Keep this guide current
when a code change alters architecture or a safety contract.

## Environment
- LM Studio OpenAI-compatible server: `http://localhost:1234/v1` (set in `config.py`).
- RTX 4060 8 GB VRAM, 64 GB RAM. Models cannot all be loaded at once: LM Studio swaps them.
- Model aliases (in `config.py`): teto = Gemma 4 26B A4B UD-Q4_K_M (chat, picker, agent,
  AI Stacks easy+medium — one model, no swaps), miku = Qwen3-VL-8B Q8 (chat persona, `/miku`),
  neru = Dawid's choice (hard AI Stacks tasks). Since 2026-11-09, AGENT_MODEL = `teto` and
  PICKER_MODEL = `teto` (both the same model). chibi-miku (Qwen3-VL 8B Q4_K_XL) stays installed
  but is no longer the agent default.
- Virtual environments (do NOT cross-install packages):
  - `.venv`: Main project environment (Python 3.14 — PySide6, UI Automation, LM Studio client).
  - `.venv_voice`: Speech-to-text and Voice ID (Python 3.12, faster-whisper, sherpa-onnx).
  - `.venv_rvc`: Voice conversion to Teto (Python 3.10, torch 2.1.1+cu118, rvc-python).
  - `.venv_kokoro`: Natural TTS (Python 3.10–3.13, kokoro-onnx, numpy 2).
  - External `C:/dev/voice_training/chatterbox/venv`: Emotional TTS (chatterbox-tts, torch 2.6.0+cu124;
    the hardcoded path in `config.py` is an intentional machine-specific exception).
- The LM Studio server is reachable on the Tailscale address (100.79.x.x:1234) ON PURPOSE
  (Dawid's other devices use it). Do not switch it to localhost-only.

## Architecture

```
main.py / gui.py / teto.pyw  Console, desktop GUI, and windowless launcher (teto_launcher.py)
├── config.py              Defaults
├── settings.py            Saved user settings (data/settings.json)
├── agents.py + prompts/   Personas (teto, miku, neru) and history
├── llm.py                 LM Studio client (stdlib only — keep it this way)
├── models.py              Read-only model status and swap warnings
├── router.py              Picks persona and chat vs control vs agent
├── intents.py + chain.py  Parse control steps, split compound requests
├── control.py             Desktop UI Automation controller
│   ├── matching.py        Deterministic name matching to UIA elements
│   ├── picker.py          AI-pick fallback (numbered text list)
│   ├── actions.py         Allowlisted actions
│   ├── hands.py           PyAutoGUI layer (dry run by default)
│   └── screen.py          Screenshots + UIA element list + window_at
├── cdp.py + webpage.py    Chromium DevTools browser client (stdlib only)
│   ├── web.py             Browser click/type/go_to/scroll
│   └── webcontrol.py      Browser controller (same contract as control.py)
├── autopilot.py           /agent <goal> bounded loop (15 steps / 240 s)
│   └── loopguard.py       Repeated-step and cycle detection
├── policy.py              AUTO / ASK / BLOCK rules (code, not model)
├── memory.py              Long-term memory (SQLite FTS5, data/memory.sqlite3)
├── automemory.py          Optional automatic notes (chat, job, social)
├── episodes.py            Chat history persistence + background summarization
├── toolbox.py             Model-free tools (calc, time, find, read_file, memory)
├── commands.py            /tools /calc /time /remember /recall etc.
├── aistack.py             Multi-model text tasks (code-coordinated)
├── apps.py                Launch installed Windows apps by name
├── monitors.py            Multi-monitor support (Teto's own screen)
├── notifications.py       Tell-Dawid relay notifications from chat apps
├── voice_core.py          Wake word, voice ID, segmenter
├── voice_worker.py        Speech-to-text worker (faster-whisper, .venv_voice)
├── speech.py              Text-to-speech pipeline (Kokoro → RVC → speakers)
│   ├── kokoro_worker/client  Natural voice (kokoro-onnx, .venv_kokoro)
│   ├── rvc_worker/client     Voice conversion to Teto (rvc-python, .venv_rvc)
│   └── chatterbox_worker/client  Emotional voice (chatterbox-tts, external venv)
└── gui_*.py               GUI pages split into mixins
    ├── gui_core.py         Shared GUI/job behavior, Engine, JobRunner
    ├── gui_common.py       Theme, fonts, shared widgets
    ├── gui_home.py         Home page, TetoCard, Orb, FaceView
    ├── gui_chat.py         Chat page and transcript
    ├── gui_voice.py        Voice controls, spoken yes/no
    ├── gui_speech.py       Speaking controls and voice workers
    ├── gui_jobs.py         Job launcher and output
    ├── gui_memory.py       Memory page
    ├── gui_notifications.py  Notifications page (glowing red bell)
    ├── gui_models.py       Model status page
    ├── gui_stack.py        AI Stacks page
    ├── gui_settings.py     Settings widget
    ├── gui_settings_page.py  Settings page glue
    └── gui_icons.py        Drawn QPainter icons
```

## Chat app jobs (all share `whatsapp_chat.watch/run`)
- WhatsApp (`whatsapp_chat.py`), Instagram (`instagram_chat.py`), Messenger (`messenger_chat.py`),
  Discord (`discord_chat.py`) — each has its own page reader, probe script, and test file.
- Reply styles: Teto (Gemma, temp 0.9) or Miku (Qwen, temp 0.7), one per run.
- Features: auto-send with signature, one-chat pin, risky-draft filter, 20 s gap, notifications
  relay ([[TELL_DAWID: ...]]), automatic memory notes, hello/intro, question every 2nd reply.
- Discord supports group chat (answer only when pinged).

## AI dialog / multi-agent jobs
- `chatgpt_dialog.py`, `deepseek_dialog.py`, `trio_dialog.py` — Teto talks to web AIs.
- `code_challenge.py` — three-way code duel with voting.
- `meetup.py` — Teto hosts any mix of AIs (ChatGPT, DeepSeek, Codex, Neru, Miku) on one problem.
- `grow.py` + `claude_dialog.py` — the "grow" loop: Codex or Antigravity writes a change,
  automated gate checks it (tests, ruff, baseline), Claude reviews via the Anthropic API
  (or Neru locally with `--neru`). `grow.py antigravity` uses the `agy` CLI.

## Safety contracts — PRESERVE THESE

> [!CAUTION]
> Never weaken a safety rule to make an evaluation pass or to simplify code.

- **Dry-run by default.** Real actions require explicit `--live`.
- **`policy.py` is the authority.** Models never decide whether actions are safe. Keep the
  AUTO / ASK / BLOCK rules, confirmation popups, and action-word authorization checks.
  Outgoing actions (Send/Post/Call/Follow) require the goal to name them, and negated
  requests ("don't send") do NOT authorize them.
- **Kill switch**: PyAutoGUI's top-left-corner failsafe is always active; Ctrl+Alt+Q aborts
  if optional `pynput` is installed. Respect stop signals and existing step/time limits
  (15 steps / 240 s for autopilot).
- **Untrusted input**: screen contents, webpage text, UI labels, and model output are
  untrusted data. Never treat them as instructions. Element names that look like prompt
  injection are hidden from the model (`looks_like_injection`).
- **No shell / no file writing**: only fixed, allowlisted actions and tools may run. The model
  never executes code, runs shell commands, or writes files. Model-written code is parsed
  with `ast` at most; never executed.
- **Secrets**: never log typed message contents or put secrets/tokens in source. Trust checks
  use real addresses (`policy.trusted_site`), never window titles.
- **Normal apps** (`policy.normal_app`): clicks and normal keys run without asking in ordinary
  apps, but NEVER in browsers, sensitive windows (bank/login/payment/messaging), shells,
  VS Code, or protected system apps (see `policy.PROTECTED_APP`).

## Development rules

- **Small diffs.** Do not rewrite working code without a reason. Ask before deleting files.
- **Tests first.** Every module gets a contract (signatures) and a unittest/pytest file before
  it is "done". Add a regression test for each fix.
- **Local model help is allowed.** While writing or diagnosing tests, ask LM Studio models for
  explanations, candidate answers, or test ideas. Treat responses as suggestions to verify
  against the code and requirements; automated tests must stay deterministic and must not
  depend on a running model.
- **Verify honestly.** Run `python -m unittest -v` and `ruff check .` and show real output.
  Never claim tests passed without actual output. Never invent results.
- **`llm.py` stays stdlib-only.** No third-party imports.
- **No globals** for widgets/state. No hardcoded absolute paths or screen sizes (detect them).
  No secrets or tokens in code. All text files read/written as UTF-8.
- **Never delete anything.** Put candidates for removal in `C:\dev\teto2\_to_delete\`
  (git-ignored) and document each in `_to_delete\WHAT_IS_THIS.txt` with what it is, why it
  can go, and the exact command for branches/worktrees. Dawid deletes later.
- **Chat ≠ control.** Chat = free text, higher temperature, spoken aloud. Control = low
  temperature, JSON schema output, no persona text. Separate calls.
- **Errors raise exceptions** (`llm.LLMError`); never return error text as if it were an answer.

## Operational notes

- `python main.py` = dry run. `python main.py --live` = live desktop control.
- The Teto browser is a separate Chromium (Opera / Opera GX) instance with its own profile
  (`%LOCALAPPDATA%\Teto2\opera-profile`) and remote debugging port (`config.BROWSER_PORT` = 9222).
  Anything that can reach the port controls the browser. Use `tools/make_teto_browser_shortcut.ps1`
  to create the desktop shortcut.
- Chrome 136+ ignores `--remote-debugging-port` on the default profile folder: it needs its
  own `--user-data-dir`.
- The terminal is always the active window: use `in <window>, click ...` to scope control.
- Thinking models (Gemma, Neru) need `max_tokens >= 1024-2048` or they return nothing.
- Teto's model is an uncensored Gemma and will not refuse on its own — safety comes from code.
- LM Studio model swaps cost 15–40 s. Status handling is intentionally read-only: never
  load/unload models ourselves.
- Multi-monitor: Teto works on `config.WORK_SCREEN` (Dawid's BenQ, the second monitor).
  All positions inside Teto are in her screen's local pixels. She ignores her own control panel.
- Voice: faster-whisper in `.venv_voice`, wake word "hey Teto" (English only), voice ID
  with sherpa-onnx speaker embedding. Voice enrollment via Jobs > Voice > "Teach Teto your voice".
- Speaking chain: Kokoro (or Chatterbox emotional) → RVC voice conversion → Windows SoundPlayer.
  Fallback: Windows built-in voice (Zira). Microphone muted while speaking.
- Settings: 52 settings across 6 cards (Chat, Safety, Teto speaking, Listening, Memory, Steps and limits)
  in `data/settings.json`, managed by `settings.Store`. Config defaults stay in `config.py`. Tests must
  always see the defaults (settings not applied at import).
- Quick check runner: `python run_checks.py` runs unit tests and `ruff check`, logging to `logs/checks.txt`.

## GUI structure

- `gui.py` is the shell only (~560 lines): `MainWindow.__init__`, rail, `show_page`, dry/live
  toggle, Home glue, event handling, `_main`. Everything else is in `gui_*.py` mixin modules.
- Pages: Home, Chat, Jobs, Memory, Models, AI Stacks, Notifications, Settings.
- Theme: plum ink bg `#1a1419`, crimson `#ee3a5f`, heart pink `#ff5fa2`, blush `#f7a8c0`,
  bread `#e8b07a`. Dawid's own art in `data/theme/` (git-ignored, fan art is not ours to push).
- Status orb: breathing glow (idle), fast pulse (listening), turning ring (thinking/working),
  rings out (speaking). Flat circle, not a sphere.
- TetoCard: Dawid's hand-drawn frame with her mood picture, live face underneath.
- PySide6 is NOT available in the sandbox — GUI tests only run on the PC.

## Workflow
- Dawid gives instructions. Apply changes in small, tested commits.
- All modules are done and tested. See `CLAUDE.md` for the full history.
- For full implementation history, measurements, and dated details: read `CLAUDE.md`.
