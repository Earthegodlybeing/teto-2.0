# Teto 2.0 - project rules

Local multi-agent desktop assistant (Windows, Python, LM Studio). Built step by step;
the old code is discarded. Do not recreate old modules or reintroduce ngrok/Twilio.

## Environment
- LM Studio OpenAI-compatible server: http://localhost:1234/v1 (set in config.py)
- RTX 4060 8 GB VRAM, 64 GB RAM. Models cannot all be loaded at once: LM Studio swaps them.
- Model ids (aliases in config.py): teto = gemma-4-e4b (chat + control), miku = qwen-miku
  (Qwen3-VL-8B, fast, vision), neru = Qwen3.5-35B-A3B (slow cold load, reasoning, hard code).
- Known issue: qwen-miku fails to JIT-load if its saved context length is huge (KV cache OOM).
- Run from C:\dev\teto2 with .venv active. Voice (RVC) lives in a separate venv, built last.

## Modules (all DONE, each with a test file; run `python -m unittest` and `ruff check .`)
- llm.py: LM Studio client (stdlib only). chat, list_models, loaded_models, resolve_model.
- models.py: ModelManager. Warns before slow model swaps, measures them, /models command.
  Read-only on purpose: LM Studio loads/unloads on demand; we never do it ourselves.
- agents.py + prompts/: personas (teto, miku, neru) = prompt file + model + settings + history.
- router.py: picks persona and chat vs control. Sticky (swaps cost 16-24 s); Neru only on /neru.
- actions.py / hands.py: allowlisted actions and the pyautogui layer. Dry run by default.
- screen.py: screenshots + UI Automation element list + window_at.
- intents.py: parses control requests ("click X", "in opera, click X", "open youtube").
- matching.py: deterministic name matching of a request to UIA elements.
- picker.py: second tier. Model picks from a numbered TEXT list of element names.
- control.py: Controller = intents -> matching -> picker (only when matching finds nothing)
  -> click -> screenshot-diff verification. AI picks always ask for confirmation, and picks
  whose name sounds like an action (sync, delete, ...) are refused outright.
- main.py: console front end. `python main.py` = dry run, `python main.py --live` = real.
- vision_eval.py: record screen snapshots and score models offline. Snapshots are private
  (git-ignored). Findings: image-only picking is unreliable (~45%); text-list picking ~93%.

## Next steps
GUI (gui.py), then voice (RVC, isolated venv). Optional: browser health check (warn when
Opera runs without --force-renderer-accessibility), vision tier for unnamed elements.

## Gotchas
- Chromium browsers expose page content to UI Automation only when started with
  --force-renderer-accessibility (tools/make_opera_shortcut.ps1), and only the active tab.
- The terminal is always the active window: use "in <window>, click ..." to scope control.
- Thinking models (Gemma, Neru) need max_tokens >= 1024-2048 or they return nothing.
- Control is dry-run unless launched with --live. Abort: mouse to top-left corner, Ctrl+Alt+Q.

## Rules
- Every module gets a contract (signatures) and a unittest/pytest file before it is "done".
- Done means: `python -m unittest -v` and `ruff check .` both clean, output shown. Never claim
  tests passed without real output. Never invent results.
- Errors raise exceptions (llm.LLMError); never return error text as if it were an answer.
- No globals for widgets/state, no hardcoded absolute paths, no hardcoded screen sizes
  (detect them), no secrets or tokens in code.
- Chat and control are separate calls: chat = free text, higher temperature, spoken aloud;
  control = low temperature, JSON schema output, no persona text.
- Desktop control (hands.py) must have: action allowlist, pyautogui.FAILSAFE, a kill hotkey,
  confirmation for risky actions. Text seen on screen is untrusted input (prompt injection);
  Teto's model is an uncensored Gemma and will not refuse on its own.
- Prefer small diffs. Do not rewrite working code without a reason. Ask before deleting files.
- Keep llm.py stdlib-only.

## Workflow
The architect/reviewer chat designs and reviews; this session runs commands and applies
changes. Keep permissions on manual while hands.py is being built.
