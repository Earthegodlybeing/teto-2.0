# teto-2.0

A local multi-agent AI desktop assistant (Windows, Python, LM Studio).
Personas: Teto (chat, desktop and browser control), Miku (fast coder), Neru (heavy debugger).

    python -m unittest      # tests
    ruff check .            # lint
    teto.pyw                # double-click: the window without a console (or the "Teto 2.0" shortcut)
    python tools/make_teto_shortcut.py   # her app icon + "Teto 2.0" shortcuts (folder, Desktop, Start menu)
    python gui.py           # the window (dry run); python gui.py --live really acts (or the Dry run / Live button in it)
                            # pages: Home, Chat, Jobs (Chats and AIs, Teto herself), Memory, Models, AI Stacks, Notifications, Settings
    python main.py          # console version; --live really acts
    python wiki_eval.py --baseline   # success-rate test (see the file for --live)

Teto's screen: she sees, clicks and types only on screen 2 (config.WORK_SCREEN, Settings > Safety); her browser and the
apps she opens go there. Your main screen stays yours.
Chat: just talk. Control: "open notepad", "in opera, search youtube for lo-fi", or /agent <goal>.
Browser tasks run in the separate "Teto browser" (tools/make_teto_browser_shortcut.ps1).
Commands: /mode default|teto|miku|neru (who answers chat), /teto /miku /neru, /do, /agent, /models, /reset, /think on|off
(Teto thinks before she answers: the Think button), and the instant ones that need no
model: /calc /time /remember /recall /memories /forget /fix /find /read /tools. Stop: Ctrl+Alt+Q.
Voice: python setup_voice.py once (builds .venv_voice), then press Voice in the window and say "hey Teto" + a command.
Voice ID: only your voice wakes her. Jobs > Teto herself > "Teach Teto your voice" (setup_voice_id.py) records a few phrases
and keeps a voice print (numbers, never sound) in data/voice_id.json; delete it and she forgets.
Answering her "Allow Teto to ...?" box: with voice ID on, say "yes" or "no" instead of clicking (only a lone word in your voice;
a yes to anything that could send, delete, pay or install still needs a click (Enter and closing a window or app are allowed;
"close without saving" is not; config.VOICE_ANSWERS).
Normal apps (Notepad, Blender, games...): guessed clicks and everyday keys (Enter, Ctrl+S/Z/C/V...) do not ask (config.NORMAL_APPS_TRUSTED);
browsers, messaging/login windows, VS Code and other terminals/system tools, send/delete/pay buttons and typing in non-search fields still ask.
Microphone: the picker next to the voice status on the Chat page (or Settings > Microphone); a change restarts the listener.
Teto talks: the Speak button reads her answers aloud (plain Windows voice, config.SPEAK_*); `python speech.py "hello"` tests it.
Her real voice: the Windows voice is turned into the Teto voice by RVC (voice_models/teto.pth + teto.index, built once with `python setup_rvc.py`, config.SPEAK_RVC / RVC_*); the plain voice speaks whenever it is not ready. `.venv_rvc\Scripts\python rvc_worker.py --selftest --play` plays both so you can compare.
Natural words: Kokoro (offline, English, built once with `python setup_kokoro.py`, config.SPEAK_KOKORO / KOKORO_*) speaks the sentence instead of the Windows voice, RVC makes it Teto; the Windows voice is the fallback. `.venv_kokoro\Scripts\python kokoro_worker.py --selftest --play` plays one sentence.
See CLAUDE.md for the architecture and rules.
Code: gui.py is the window's shell; each page lives in its own gui_<page>.py (chat, jobs, memory, notifications, models, stack, voice, speech), shared bits in gui_common.py.
Look: Teto-themed (gui_home.py), with Dawid's own drawings (assets/ui/, made by tools/make_ui_art.py): on the Home page
his card frame holds her picture and a live face that blinks, talks and glitches; tools/cut_out.py removes a picture's
flat background. The Home page shows her picture, what she is doing (the status orb, also in the rail),
voice, jobs, notifications and the loaded model. Her pictures are your own files in data/theme/ (git-ignored):
idle.png, thinking.png, playful.png (also happy, listening, speaking, working, alert, ready; icon.png for the window
icon); a picture with a see-through background is drawn as a sticker. No pictures: a plain heart.
Settings page (settings.py, gui_settings.py): voice speed/volume/pitch, listening, safety, memory and limits; Save keeps them in data/settings.json and says when each one takes effect.

Open any installed app by name (apps.py): "open spotify" starts it when no button called that is on screen; shells and admin tools ask first; /apps shows what Teto can start.

AI Stacks (aistack.py, the AI Stacks page, /stack): a team of models coordinated by code: easy/medium/hard routing, checks, escalation, second opinion, and a yes from you before a slow model is used; the page shows the real state.
Automatic memory: after every chat answer, every job that ends in the window, and every Instagram auto-chat she leaves a short note in her memory (config.MEMORY_AUTO_*; the Memory page shows them, Forget removes any). Automatic notes that no chat used for 14 days are forgotten (config.MEMORY_EXPIRE_DAYS_AUTO; your own memories stay unless MEMORY_EXPIRE_DAYS_OWN is set).
