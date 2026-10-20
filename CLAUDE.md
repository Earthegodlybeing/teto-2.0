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
- router.py: picks persona and chat vs control vs agent. Sticky (swaps cost 16-24 s); Neru only on /neru.
  Plain-English browser requests ("can you get in opera then open instagram...", "play lo-fi on
  youtube") become agent goals (`in <browser>, ...`, reason "natural") without typing /agent; the
  sentence must be SHAPED like a request (starts with a verb / "can you" / "please"), so statements,
  questions and code talk stay chat. main.py shows "(taking that as a browser task: /agent ...)".
- actions.py / hands.py: allowlisted actions and the pyautogui layer. Dry run by default.
- screen.py: screenshots + UI Automation element list + window_at.
- intents.py: parses control requests ("click X", "in opera, click X", "open youtube").
- matching.py: deterministic name matching of a request to UIA elements. A match ONLY by
  spelling ("play" ~ "Pay now", Match.fuzzy) is a guess: both controllers treat it like an AI pick
  (popup "only spelled alike", action-word check, label "[close spelling...]").
- picker.py: second tier. Model picks from a numbered TEXT list of element names.
- policy.py: AUTO / ASK / BLOCK rules for every click, typed text, key press and URL. Pure rules,
  no model: the model never decides how safe something is. Edit the regexes there to tune it.
  config.TRUSTED_SITES (Instagram, YouTube, by real address - checked with policy.trusted_site,
  never by window title) skips the popup for clicking and typing a message there. Sending still
  asks: a button whose name reads like "Send"/"Post"/"Call"/"Follow" (policy.OUTGOING_NAME), and
  Enter in a message box (never automatic there, even though Enter after a *search* box still is).
  A chat/notification row ending in its age ("knoxy :3 You: hi · 2h", matching.is_list_entry) is
  never treated as an action button just because the message text contains a word like "send".
- chain.py: free-form request -> steps (model), validated with intents.parse. Used only when
  intents.split_steps cannot split the request by itself.
- autopilot.py: /agent <goal>. Loop: look at the screen (element names), the model gives ONE
  next step in intents' grammar, the Controller runs it through the same policy, repeat until the
  model says done. Limits: 15 steps / 240 s, stops when stuck or on STOP. Dry run = first step
  only. Model-chosen clicks on action words (send, buy, delete...) are refused unless the GOAL
  contains the word. "Done" is the model's claim, not verified. Element names that read like
  orders to the AI ("ignore previous instructions...") are hidden from the model (looks_like_injection).
- Refusals: control.Report.refused is True when the safety rules (action word the goal never used,
  control.action_refusal) or the person (a popup answered no) blocked a step. The autopilot then
  tells the model "REFUSED, do not retry or do it another way, answer done if the goal is
  otherwise finished" (REFUSED_NOTE / REFUSED_HINT, said once) and stops the run, without trying,
  if the model asks for the same step again (also worded "click Button 'Send'" for "click Send").
  The prompt also says: "message <text>" = type it and stop; "don't press enter" = typed text IS the goal.
- intents.parse_step: a step the MODEL wrote types exactly its text ("type teto worked!" keeps the
  "!"); intents.parse (a spoken request) still drops sentence punctuation and filler like "now".
- intents.message_text(request): the exact words of a message, cut out of the request by CODE
  ("text knoxy on instagram, message teto worked!, but don't press enter" -> "teto worked!"; also
  "with the message X", "saying X", "double quoted", and speech-to-text without commas). It returns None
  when unsure ("message knoxy hi": the verb form is not guessed; two messages; over MAX_MESSAGE).
  The autopilot then (1) shows it to the model as its own line, "Message to type (exactly this, nothing
  else): ...", (2) corrects a `type` step that copied more of the goal or changed the punctuation
  (autopilot.exact_message_step; "type Hi Knoxy" for a contact search is left alone), (3) skips typing
  the message a second time (the line then says "already typed"). Why: 2026-10-13 the box held
  "knoxy on instagram, message teto worked" because the small model copied part of the goal.
- intents.leading_window strips the greeting from the goal ("in opera, hey teto, can you ..." -> "..."):
  the model reads that sentence as its goal, and a "hey teto," in it is noise.
- control.asked_for(word, text): an action word in the user's goal only unlocks the matching button when
  it is NOT negated. "..., but don't send it", "without sending" and "stop sending" do not unlock Send
  (before, the bare word "send" in the goal was enough; only the popup would have stopped it).
- Timing: every step line ends with (model Ns [server Ns, N in, N out], action Ns); the bracket comes
  from llm.chat(usage={}) and shows whether the model is slow because of a long prompt (in) or a long
  answer (out, e.g. thinking). An action over webcontrol.SLOW_ACTION (3 s) also prints
  "(slow action, 12.7s: connect .., read page .., press .., settle .., re-read .., focus ..)".
- Questions ("go to wikipedia and answer: ..."): the model may say "read page" (autopilot.READ_STEP,
  handled by the autopilot, not the controller: WebController.read_text -> webpage.read_text = the
  main content's headings/paragraphs/list items/table rows from where the page is scrolled to, max
  webpage.TEXT_LIMIT chars, menus/footers/hidden parts left out). The text is shown ONCE, in the next
  prompt, as UNTRUSTED with injection-looking lines hidden. Then action "answer" with the answer in
  "step" -> Report.answer. An answer before any read is sent back once (READ_FIRST); autopilot.grounded
  says whether the answer's words were in the text read ("NOT in the page text" = maybe memory).
  Autopilot.last_stats (RunStats: steps, model seconds, reads, answer, grounded) feeds wiki_eval.py.
  Desktop windows cannot be read (no read_text). `python webpage.py --text` shows what the model gets.
- wiki_eval.py: success rate on evals/wiki_questions.json (12 questions, accepted answers, article).
  --live = screen runs through the autopilot; --baseline = Wikipedia API text + the same model (what
  perfect browsing would give); --repeat N, --only 1,4. One JSON line per run in logs/wiki_eval-*.jsonl.
  The summary says "the browsing failed" where the API run was right and the screen run was not.
  No prompt example may contain a test answer (test_wiki_eval checks this).
  run_wiki_live.py (VS Code Run button) starts the Teto browser like its shortcut if needed, then
  runs --live --only 1,2,3.
- loopguard.py: checks each model step BEFORE it runs: a third identical step, a 2- or 3-step
  circle, or more than 4 scrolls. First time: the step is skipped and the model is told why (it
  shows as FAILED in its history); same pattern again, or a third pattern: the run stops.
  Idea from OpenJarvis' LoopGuard (warn before block). "wait" and "read page" are ignored by it.
- control.py: Controller = intents -> matching -> picker (only when matching finds nothing)
  -> click -> screenshot-diff verification. Chains: several steps in a row, max 8 / 120 s,
  stop at the first failure or on STOP, retries a step whose target is still loading. AI picks always ask for confirmation, and picks
  whose name sounds like an action (sync, delete, ...) are refused outright.
- cdp.py + webpage.py: the BROWSER route (stdlib only). cdp.py = websocket/DevTools client for
  a Chromium browser's debugging port (127.0.0.1:BROWSER_PORT); webpage.read_page = numbered
  clickable elements of the active tab (visible, enabled, not covered, shadow DOM included; iframes
  not), as screen.Element in viewport CSS pixels. Needs the separate "Teto browser" (own profile:
  tools/make_teto_browser_shortcut.ps1). Tested against a real headless Chromium when one is found
  (TETO_TEST_CHROME overrides; testbrowser.py). A text box with a placeholder drawn over it
  ("Message..." on Instagram) is kept (it was once dropped as "covered", so the model never saw the
  chat box); doubled names ("MessagesMessages") are shortened. `python webpage.py --explain` lists
  text boxes that were left out and why; `python webpage.py --probe "Choose an emoji"` prints the
  tags/attributes around a button and `python webpage.py --textboxes` lists every possible text box
  with why it is or is not collected (to see what a missing text box really is). Rich text boxes are named
  by aria-placeholder (never by their content), and an unnamed one is called "text box". Debug: TETO_DEBUG_VIEW=1 prints what the model sees.
- web.py + webcontrol.py: the BROWSER hands and controller (steps 2-3, done). web.py = click /
  insert_text (any Unicode) / press (small key table; window-level keys like ctrl+t are refused) /
  go_to / scroll through the port, waits for a NEW document after an action (page_id), and scales
  mouse positions by the browser zoom (zoom_factor); window size needs no handling because the
  page is measured fresh on every look. webcontrol.WebController has the same observe/act contract
  as control.Controller, with the same policy.py rules (confirm popups, action-word refusal, typed
  text never logged). "In opera/browser/teto browser, ..." in /agent goes to it (config
  BROWSER_WINDOW_NAMES); every other window name stays on the desktop (UIA) route. Kind hints:
  "click Search box" / "click Search button" tell same-named elements apart. If a click on a text
  box leaves no focus (it hit a placeholder), web.focus_editable_at focuses the box under that point.
- memory.py: long-term memory, data/memory.sqlite3 (git-ignored). Saved ONLY when asked (/remember,
  "remember that ..."); passwords/keys/card and account numbers refused; same text twice = one memory;
  search = SQLite FTS5 word match with bm25 (LIKE fallback without FTS5), [] when nothing matches.
  Word matching misses synonyms ("gpu" does not find "RTX 4060"): add embeddings only if a test set
  shows it matters. main.Session adds up to config.MEMORY_RECALL matches to the persona's system
  prompt for that ONE call (agents.Agent.say(memory=...), never the history) and shows "(using memory #1)".
- toolbox.py: registry of model-free tools (name, description, typed inputs, permission, timeout);
  Registry.run always returns ToolResult(ok, output, error, seconds). calculator (ast, no eval),
  time, find/read_file (read-only, inside config.FILE_ROOTS, skips .venv/.git/logs/data and secret
  names, symlinks resolved), remember/recall/memories/forget/fix. Permissions and switches in config.
  No shell tool, no file writing. The timeout stops waiting; Python cannot kill the thread.
- commands.py: /tools /calc /time /remember /recall /memories /forget /fix /find /read, plus plain
  sentences ("remember that ...", "what time is it", "what is 2^10"); checked BEFORE the router, no model.
  A plain sentence the tool cannot do falls through to chat ("what is love?").
- main.py: console front end. `python main.py` = dry run, `python main.py --live` = real.
- vision_eval.py: record screen snapshots and score models offline. Snapshots are private
  (git-ignored). Findings: image-only picking is unreliable (~45%); text-list picking ~93%.

## Next steps
Live-test the browser route on the PC (Instagram retest, wiki_eval.py), then voice (RVC, isolated venv).
Optional: vision tier for unnamed elements.
Status against the 2026-10-14 "Jarvis capability" spec (ChatGPT's list, checked against this code):
- done before: safe browser/desktop control with popups and kill switch, agent loop with limits and
  loop guard, model aliases + swap warnings (llm.py/models.py; local only), GUI with STOP, evals.
- done 2026-10-14: memory.py, toolbox.py, commands.py (above); reading pages + answers + wiki_eval.py.
- not done: the model choosing tools by itself in chat (would add a 13-28 s model call to messages;
  needs measured value first), web search/weather/translation (need a provider: no fake ones),
  reminders/scheduler, voice (planned: faster-whisper int8 + Kokoro + RVC, push-to-talk first).

## Speed (2026-10-14)
- No-model steps (config.AGENT_FAST_PATHS, autopilot.forced_step): "go to <the one named site>" as
  the first browser step, typing the named message into a focused message box, and "done" once it is
  typed when the request says not to send. A message run now needs ~1 model call instead of ~4.
- Browser steps: no fixed pause after a step (the controller already waited) and 0.5 s looks
  (AGENT_BROWSER_SETTLE_*), instead of 0.8-2 s + 1.5 s per step. Desktop windows keep the old waits.
- "click Edit 'Message...'" (the model copying its list) now finds Message... (intents._LISTED);
  before, it failed and cost a whole extra model call. "Button" only worked by luck (a stop word).
- llm.cached_models: the model list is fetched once per 30 s, not twice per model call.

## LM Studio settings (changed 2026-10-14 with Dawid's OK; old values to undo)
- Gemma (teto) had Inference -> Reasoning -> Enable Thinking ON (budget unrestricted): measured in
  LM Studio, one control-style question = 607 tokens, 21 s of thinking, 23 s total; with it OFF:
  52 tokens, ~2 s. That was the "13-28 s per step". Now OFF (it applies to API calls too).
- Load: context 20806 -> 8192, Max Concurrent Predictions 4 -> 1 (Teto sends one request at a time).
  Generation speed did not change (28.5 -> 29.2 tok/s): memory was not the bottleneck.
- Speeds on this PC: reading the prompt ~1200-1400 tok/s, writing ~26-29 tok/s; the shared prompt
  start is reused (LCP cache), so the long fixed SYSTEM prompt costs little after the first step.
- Steps now print "thought N chars" when the server returns hidden thinking (llm usage thought_chars).
- Measured on the PC (run_wiki_baseline.py, 12 Wikipedia questions): thinking OFF 12/12 correct, model
  3.4 s/question; thinking ON 12/12 correct, model 11.6 s/question (~960 chars of thinking). Same
  accuracy on this test, 3.4x slower with thinking.
- First live screen run (run_wiki_live.py, Q1-3, thinking off, 2026-10-14): 0/3. Model ~6.5-9 s per
  step (server ~4.5 s of it). Causes, all fixed with tests the same day: (1) "go to wikipedia" on a
  fresh Opera tab said ERR_ABORTED although the page loaded (web._landed_on_same_site now asks
  until the load timeout, not once); (2) Wikipedia's results page has twin "Search Wikipedia" boxes
  and twin "Eiffel Tower" links, and "say which one" failed 3 steps in a row
  (webcontrol.top_twin: same-named links or text boxes -> the top one; buttons never);
  (3) the model searched the whole question and clicked the red "create this page" link (prompt
  now says: search the subject in a few words, with an example).
- Second live run (same day, after those fixes): Q1 RIGHT ('1889', in page text, 37.6 s); Q2 WRONG
  after 15 steps (157.7 s); Q3 stopped at a console y/N question and was killed. New causes, fixed
  with tests: (4) the model typed "python ... in Edit 'Search Wikipedia'" and the box name was
  searched too (autopilot.without_box_name cuts a listed text box's name from the end of a type
  step); (5) it still typed whole questions (autopilot.types_whole_question: not run, the model is
  told to type the subject; WHOLE_QUESTION); (6) a box left focused by the previous question had
  no name, so typing asked "into 'None'?" (webcontrol._type uses the focused box's label).
  One AI-picker call took 23.6 s; it is now timed as "AI pick" in the slow-action line.
- Third live run: 1/3 (Q2 RIGHT 'Guido van Rossum', grounded, 74.3 s). The guards from run 2 fired
  and worked. New causes, fixed with tests: (7) typing into a search box ADDED to the old search
  ("Eiffel TowerPython programming language"): a search box is now emptied first
  (web.select_all_in_field; message boxes are never emptied); (8) the model wrote a step with no
  verb, "Hyperlink 'Marie Curie ...'", three times: parse_decision now reads that as a click.
- Fourth live run (killed in Q1 at a console y/N): "go to wikipedia" now works on the first try.
  OPEN, not fixed yet: (a) on the Main Page, type + "click Search" showed "nothing visibly changed"
  (the search did not run; maybe the Codex search box ignores the inserted text, or the click hit
  the wrong "Search"); (b) the model then did "go to en.wikipedia.org/wiki/Eiffel_Tower" and the
  policy ASKED in the console, which blocks unattended evals (a deeper page of a known site counts
  as unknown; relaxing that is Dawid's call); (c) one AI-picker call took 31 s (another 23.6 s):
  find out why before relying on the picker; (d) one agent call returned 1236 chars of thinking
  although Enable Thinking is off.
  The 4B agent model is the weak point: it needs these guard rails at every step.
- MIKU as agent + picker (run_wiki_miku.py, all 12 questions, 2026-10-14, thinking off; model
  "qwen-miku" = Qwen3-VL 8B Instruct Q8_0, 9.9 GB, 18 GPU layers so part runs on the CPU):
  screen 11/12 right (92%), 4.3 steps per question (4-6), every answer found in the page text,
  70.5 s per question; baseline (API text + miku) 12/12, 4.5 s model time. The one miss (Q11,
  largest planet): it clicked a result, read the page twice, and said "the text does not contain
  the answer" instead of guessing: honest, but it never scrolled (the cut is 3000 characters).
  Cost: ~15 s per model call (server ~8-9 s for ~35 output tokens) vs ~6.5-9 s for teto; teto needed
  7-15 steps on Q1-3 and got 1/3. Net: miku is the better browser agent, ~60-90 s per question.
  Swap cost measured later: miku -> teto about 15 s; teto -> miku roughly 35-40 s (cold load). Not changed: config.AGENT_MODEL
  stays "teto" until Dawid decides (change AGENT_MODEL and PICKER_MODEL together: a picker on another
  model swaps on every call). The first 3 calls of the first miku run failed with "connection refused"
  on localhost:1234 (LM Studio's server only answered after the app was brought forward and the model
  started loading); LM Studio showed "Reachable at http://169.254.83.107:1234" at that moment.
- CHAT comparison (chat_compare.py, same Teto prompt, 8 questions, 2026-10-14; one run each, so a hint, not
  a measurement of quality): teto (Gemma) 3.6 s per reply, ~11 tok/s, short, follows the prompt's rules.
  miku (Qwen3-VL) 13.4 s per reply, ~5.6 tok/s (prompt reading included), sassier and better code
  (iterative fibonacci vs teto's exponential recursion) but it broke the persona rules: "Summary:" under
  5 of 8 replies (rule: only code or >5 sentences), two summaries in Vietnamese (rule: English), answered an
  English question in mixed Vietnamese, emojis, a markdown link, and roasted code it was never shown
  (invented). Verdict: keep teto for chat, miku for the browser agent (and /miku code questions).
  chat_compare.py is the tool to re-run after a prompt change or a new model.
- DECIDED by Dawid (2026-10-14): browser/agent model = miku, chat = teto. Done in config.py:
  AGENT_MODEL = "miku" (since changed to "chibi-miku", see below), PICKER_MODEL stays "teto" (typed requests and chains from chat). Inside an
  autopilot run the AI picker uses AGENT_MODEL too (control.ask_picker), so a run never swaps models.
  TIMEOUT_BY_ALIAS["miku"] = 120 (the first call after teto includes a ~40 s load). The first browser
  task after chatting costs one swap (~15-40 s), the first chat after a browser task one more.
- CHIBI-MIKU (run_wiki_chibi.py, 2026-10-14): Qwen3-VL 8B Instruct UD-Q4_K_XL (unsloth, 5.15 GB + mmproj-F16
  1.16 GB), LM Studio id "chibi-miku", all 36 layers on the GPU, saved context 9000 (a huge saved context
  fails the JIT load: run 20:10 got "Failed to load model" HTTP 400 on its first 7 questions, so ignore it).
  Run 1 (19:47, 12 questions): screen 10/12, 43.5 s, 3.8 steps (Q8 miku: 11/12, 70.5 s, 4.3 steps);
  baseline 12/12, 6.7 s. One model call is about 5-10 s (Q8: about 15 s). Misses: Q9 "done" after Enter
  without reading; Q11 answer below the 3000-char cut. Fixes: autopilot._question_check ("done" before a
  read becomes a read, "done" after one is asked once for an answer, "fail" on a cut page is asked once to
  scroll) and a merged question rule in the prompt. Run 2 (20:23): screen 11/12, 49.2 s, 5.2 steps,
  baseline 12/12; Q9 and Q11 pass. Miss: Q12 scrolled twice without reading, then clicked the "Creation"
  contents link until the loop guard stopped it. Fix after run 2: on a question goal a successful scroll is
  followed by a read page with no model call. Run 3 (20:40, with it): screen 10/12, 45.0 s, 5.7 steps,
  baseline 12/12; Q12 now passes in 27 s, but Q2 and Q11 failed: it opened a page without the answer, read,
  scrolled, read, scrolled, read, then "fail" (a wrong page, not a missed scroll). The three runs miss
  different questions (10, 11, 10 of 12): this is noise around the Q8's 11/12, not a proven difference. Also: config.AGENT_MODEL = "chibi-miku" (an exact id, no alias);
  the old "miku" Q8 stays installed as the reference.
- CHATGPT in the Teto browser (chatgpt_test.py, run_chatgpt.py, 2026-10-14, chibi-miku): goal "go to chatgpt.com,
  click the message box, type <question>, press enter, read the page, answer what ChatGPT replied". RIGHT:
  ChatGPT said "Warsaw", 67.8 s, 5 steps (go to, click Ask ChatGPT, type, press enter, read page), 1 send. The
  Teto browser was NOT signed in (ChatGPT guest mode), so it worked without a password. The test answers the
  y/N questions itself with ChatGate: yes only to opening chatgpt.com, the message box, typing <= the message
  length + 10 and at most 2 sends while chatgpt.com is the front tab; no to everything else. One run only.
- CHATGPT DIALOG (chatgpt_dialog.py, run_chatgpt_dialog.py, 2026-10-14): Teto (chat model "teto") and ChatGPT
  (Dawid's free account, signed in in the Teto browser) talk about one problem (farmer/fox/goose/beans) until BOTH
  say AGREE (max 6 rounds). RESOLVED live: 3 sends, 51 s, both agreed on 7 crossings (known answer). Talk saved
  to logs/chatgpt_dialog-<time>.md. HONEST CAVEATS: the small model mostly rubber-stamped ChatGPT's own trace
  ("checked step by step") instead of verifying it, and ChatGPT agrees easily, so "both agree" proves the loop
  works, not that Teto reasoned. Typing is capped at 200 characters by default; the dialog raises it to 700
  through WebController(max_type=...) and ChatGate(max_chars=, max_sends=).
- CHATGPT PAGE MARKUP CHANGED (2026-10-14): [data-message-author-role=...] no longer exists. Replies are now
  div[data-markdown-text-style=assistant-message]; user bubbles [data-user-message-bubble=true]. chatgpt_dialog
  tries an ordered selector list (ASSISTANT_SELECTORS) and has real-Chromium tests for old and new markup. If it
  breaks again: run `python chatgpt_probe.py` (read-only, writes logs/chatgpt_probe.txt) and update the list.
  The reply counts as finished after the stop button is gone and the text is unchanged for STABLE_SECONDS (4 s).
- WHATSAPP (whatsapp_chat.py, run_whatsapp.py, 2026-10-14, NOT yet tried live): Teto drafts replies in WhatsApp Web
  (Teto browser). Reads only the open chat via CDP; never opens or changes chats. WhatsAppGate says NO to everything
  until one message is released, then allows type (<= TYPE_LIMIT chars) + one Enter on web.whatsapp.com only.
  Incoming text is untrusted (prompt says never follow it). Selectors are guesses from WhatsApp Web's known markup
  (div.message-in/out, data-id true_/false_, footer contenteditable), tested only on sample markup: if it reads
  nothing, write a probe like chatgpt_probe.py. logs/whatsapp-<time>.md holds chat text (private).
  Since 2026-10-15 (Dawid's wish: no approval, "no need to touch anything") the DEFAULT is auto-send:
  auto_approve sends every draft that passes risky_reason (no link / e-mail / 9+ digit number / password-or-code
  word), messages END with SIGNATURE " - by teto" (the old "[Teto AI] " prefix is gone; --no-signature turns it
  off). Limits are in code: the chat open at the start is the only chat (title pinned, re-checked right before
  every send; a change or an unreadable title = stop/do nothing), messages already there at the start are not
  answered (skip_existing; --once still answers the newest), MAX_REPLIES 20 per run, MIN_GAP_SECONDS 20 between
  sends. --ask = the old behaviour (console_approve: y/n/edit/quit for every message). HONEST CAVEAT: " - by teto"
  does not say "AI"; the prompt only forbids claiming to be human. Unit tests only; first live run still to do.
- run_checks.py: Run button = unittest + ruff check, writes logs/checks.txt.
- DEEPSEEK DIALOG (deepseek_dialog.py, run_deepseek_dialog.py, 2026-10-14): same talk as the ChatGPT dialog
  (chatgpt_dialog.converse(partner="DeepSeek"), DeepSeekPage subclass, ChatGate(hosts=deepseek.com)). Replies are
  read from .ds-markdown. RESOLVED live: 2 sends, 30 s, 7 crossings. deepseek_probe.py (read-only) checks the
  log-in: it was NOT logged in first (Google account chooser), Dawid logged in himself. HONEST: the farmer
  problem is too easy (Teto had the right plan in its first message both times): try a harder problem.
- BIG PROBLEM RUN (run_big_problem.py, 2026-10-16): the 100 prisoners and boxes problem (cycle strategy, about
  31.18%) sent to ChatGPT, then DeepSeek. ChatGPT talk: RESOLVED, 3 sends, right answer, but Teto's first idea
  was already the cycle strategy and its round-2 challenge was a false alarm about garbled math (the page text
  has the formula one symbol per line). DeepSeek talk: gave the right strategy and 0.3118, then STOPPED in round 4:
  no finished reply within 150 s while the page said visibility=hidden (window covered?), so no log was saved.
  Bug fixed on the way: converse() cut a message at 700 chars, then named() (ChatGPT -> DeepSeek) added one
  and webcontrol._type refused 701 (regression test in test_deepseek_dialog.py). The "(7 crossings)" label
  printed by save() is stale. HONEST: Teto (small model) is a weak checker of maths: it kept calling correct
  formulas wrong. Open: keep the Teto browser window visible while it talks to DeepSeek.
- WHATSAPP AUTO-SEND: Dawid asked (2026-10-14) for no per-message approval + a "by teto" signature. The edit
  was blocked twice on 2026-10-14 by the then session's auto-mode permission classifier ("real-world
  transactions"); done 2026-10-15 in a new session with Dawid present (details in the WHATSAPP entry above).
- WHATSAPP LIVE (2026-10-16, Dawid's "safe" chat with a friend): the first run read nothing (no chat title): the page
  has no message-in/out classes, no true_/false_ ids and no span[title] in the chat header. Fixed from a read-only
  probe (structure only): messages = [data-testid^="conv-msg-"], title = [data-testid=conversation-info-header-chat-
  title-name], direction = tail-out icon or aria-label "You:" (English UI only), box = conversation-compose-box-input.
  Then `--once` answered the friend's "Ok" with one signed reply and it appeared in the chat. NOT yet tried: the
  waiting mode (no flags) over several messages. The gate's log said "this window looks sensitive" but still said YES.
- WHATSAPP WAITING MODE LIVE (2026-10-16, two friends' chats, ~25 min): answered new messages by itself, signed, refused
  a "say X 20 times" request, ignored Dawid's own messages (direction = side of the bubble). Two bugs fixed on the way:
  (1) direction: one of Dawid's messages had no "You:" label and was read as theirs; (2) wait_sent() stopped the run with
  "do not see it in the chat" because the page text drops emoji ("ok 😊 - by teto" is read as "ok - by teto") and because
  the friend may answer before the check (now: a NEW id of ours, letters/digits only). HONEST: the small model over-refuses
  ("I can't help with that" to harmless chat), sometimes addresses the friend by name as if it were itself, and answers
  every new message (not meant for groups: no "only when addressed" mode yet).
- WHATSAPP PERSONALITY + HELLO (2026-10-16, Ola's chat, live): the generic prompt made replies bland, so whatsapp_chat.SYSTEM now carries Teto's sassy/smug/playful voice (model alias "teto" = Gemma, temperature 0.9). At the start of a chat she sends INTRO once ("Hi! I'm Teto, nice to meet you :)", off with --no-intro and never with --once); every second reply ends with a short question (QUESTION_EVERY). Dawid wants text smileys (:) ;) ), not emoji pictures. Quoted replies: the text inside [data-testid="quoted-message"] is NOT part of the message (she used to answer her own quote); a GIF/sticker alone reads as a placeholder. Still honest: no group mode ("reply only when addressed" is not built), and she can get cheeky about sexual jokes from friends (explicit content is forbidden in the prompt, but watch it).
- INSTAGRAM CHAT (instagram_chat.py + run_instagram.py, 2026-10-16, Dawid: "make that chat behavior apply to Instagram too"): the WhatsApp chat with another page reader, all the rest shared (whatsapp_chat.run/watch: Teto voice, hello, questions, ":)", one-chat pin, risky-draft filter, limits, gate that says yes only on instagram.com). Page facts from read-only probes: messages = div[role=article][aria-roledescription=message] with NO id (the id is a hash of the message plus the two before it); direction = which edge of the thread the bubble touches (right = ours); title = the h2 right of the chat list; box = div[role=textbox][contenteditable]. NOT yet tried with a live send. Unknown: how Instagram marks a quoted reply (a leaf like "You replied to ..." is dropped, the quoted text itself may still be read) and group chats (no sender names).
- TRIO DIALOG (trio_dialog.py, run_trio_dialog.py, 2026-10-16, Dawid: "try that style with ChatGPT and DeepSeek talking to 2 of them and connect them so they can work with each other"): Teto is the HOST. She says "Hi! I'm Teto, nice to meet you :)" to ChatGPT and to DeepSeek (two tabs of the Teto browser, each brought to the front before every message with cdp.Browser.activate; opened if missing), sends the problem (default: smallest n with n! ending in exactly 100 zeros, known answer 405), then passes each answer to the other with a short sassy line of her own (every 2nd line ends with a question), up to 6 passes. Resolved only when Teto says so AND both reply AGREE. Forwarded text is cut to 550 chars, printable only. One ChatGate for both hosts (max 900+20 chars, max 18 sends). Talk saved to logs/trio_dialog-<time>.md. Live (2026-10-16, 3 runs): works; a first run resolved with no real pass between the AIs (problem too easy), so MIN_PASSES=2 forces two checks. Teto's lines are now up to ~80 words / 650 chars (LINE, MAX_MSG 1800, QUOTE 700) because Dawid wanted "good enough for a human to say"; WhatsApp/Instagram chat was raised too (below). HONEST: the small model checks maths badly, "both agree" proves the connection, not Teto's checking.
- CODE CHALLENGE (code_challenge.py, run_code_challenge.py, 2026-10-16, Dawid: "challenge it with a code problem and make all 3 AI challenge each other until the best thing comes out"): Teto writes her OWN Python code too (her model, kind "code"), ChatGPT and DeepSeek write theirs; each round Teto revises, then challenges ChatGPT and DeepSeek in turn with a sassy line + the other two solutions ("find a CONCRETE bug, start with BUG: or NO BUG:"), up to 3 rounds, both NO BUG ends early. Then a final vote of all three: nobody may vote for themselves, winner needs 2 votes. Default problem: calc(s), an arithmetic evaluator without eval/exec/ast, / truncates toward zero. Code goes out as ONE line (line breaks as the sign ⏎, indentation kept); messages up to 3800 chars (gate max 3820, max sends 4*3+6). Log: logs/code_challenge-<time>.md (FINAL SOLUTION of each = only the function, plus every turn); saved even when a page fails half way. LIVE LESSONS: DeepSeek only shows the newest answer when the chat is scrolled down, and its reply count (.ds-markdown) does not always rise, so patient() scrolls before every look, recognises a new reply by higher count OR changed last text OR busy page, presses Enter once more if nothing starts within 25 s, waits up to 360 s. RESULT (run 20261016-204154, 260 s): DeepSeek won 2 votes to 1. Judged OUTSIDE the PC against 400 reference cases: ChatGPT 400/400, DeepSeek 400/400, Teto 351/400 (rejects '--3', fails her own example '-(2+3)*4'). So the web AIs' code is good, Teto's is the weakest; never run AI code on the PC, test it in a sandbox.
- LONGER CHAT REPLIES (2026-10-16, Dawid: "a longer limit for whatsapp message"): whatsapp_chat.SYSTEM now asks for a reply "the way a real person texts: match their energy (short message -> short reply), 1-4 sentences, never over 80 words" (was 1-2 sentences, under 40 words); MAX_CHARS 300 -> 650, max_tokens 200 -> 360. A too-long draft is cut after its last full sentence (whatsapp_chat.fit), not mid-word. Instagram shares it. Not yet seen live.
- VOICE "hey Teto" (voice_core.py, voice_worker.py, setup_voice.py, gui_core.VoiceListener, 2026-10-17, Dawid: "voice command like everytime i say hey teto it respond with a teto sound and take cmd"): the Voice button on the Chat page (off until pressed; the microphone is only open while it is on). It starts voice_worker.py as its OWN process in a separate venv (.venv_voice, git-ignored, Python 3.12/3.11/3.13: the speech packages have no wheels for the main Python 3.14) built once by `python setup_voice.py` (faster-whisper + sounddevice + numpy from PyPI, the speech model "base" ~150 MB, CPU int8 so the GPU stays free for LM Studio). The worker cuts the microphone into sentences (voice_core.Segmenter: learns the room level, so a noisy room raises the bar; endless noise is thrown away), transcribes each, and voice_core.WakeFlow looks for "hey Teto" (hey/hi/ok + Teto and the spellings the model produces: Tito, Tetto, Tato ...; Kasane Teto too). "Hey Teto open notepad" = one go; a lone "hey Teto" opens VOICE_WAIT (8 s) for the next sentence. Speech not meant for her is dropped (its words never leave the worker). Events travel as `@voice {json}` lines (voice_core.encode/decode); the window plays the answer sound (sounds/teto.wav if Dawid puts one there, else a generated two-note chime in logs/teto_chime.wav) and sends the command through engine.submit like typed text, so dry run / live, the confirm popups and every gate still apply; the transcript shows `You (voice) > ...`. The word "stop" (also cancel, never mind, halt...) ends desktop actions and jobs at once, no model; the red button also switches the microphone off. The worker ignores the microphone for 0.9 s after a wake so the chime is not heard as the command. Settings: config.VOICE_MODEL / VOICE_LANGUAGE / VOICE_DEVICE / VOICE_WAIT / VOICE_NEEDS_HEY. Tested here: wake phrase, flow, sentence cutter (synthetic sound), worker loop (fake microphone + fake speech model), setup script (fake runner), listener process (real child process), window buttons. NOT tested: the real microphone, the real speech model, the real chime playback (needs Dawid's voice). Honest limits: a mumbled or accented "hey Teto" can be missed (try --model small or the --selftest in voice_worker.py); a video or game that says "hey Teto, ..." aloud would give her a command (use headphones, or leave Voice off); it needs Windows' "let desktop apps use the microphone" switched on; the real Teto VOICE (RVC) is still the last step, so the answer is a chime, not her voice.
- DEFAULTS CHANGED (2026-10-17 20:54, Dawid: "works, now make it on by default and use webcam microphone, default is just an option make teto the true default"): voice works for him. config.CHAT_MODE = "teto": the app (window and console) starts with Teto answering ALL chat, code talk too (Session.use_default_mode); the old "default" mode is now called "auto" (router: Teto, code talk to Miku; "/mode default" still works as a word for it) and is only an option; buttons are Teto, Miku, Neru, Auto. config.VOICE_AUTOSTART = True: the window switches the microphone on when it opens (the Voice button or the red button switches it off; MainWindow.start_voice). config.VOICE_DEVICE = "C920": the HD Pro Webcam C920 microphone (found by name, first match); if it is not plugged in the listener says so and stays off instead of using another microphone.
- TETO TALKS, PLAIN VOICE (speech.py, 2026-10-17 21:30, Dawid: "try plain voice for now i will get her voice in the meantime"): her chat answers (lines "Teto/Miku/Neru > ...") are read aloud with the Windows built-in voice (System.Speech via a hidden PowerShell process, no install; the text travels only as Base64, so nothing in a reply can become a command). speech.speakable drops smileys, emoji, markdown, links and code (code becomes "there is some code in the chat") and cuts a long reply after a full sentence (700 characters). The window has a Speak: on/off button next to Voice (config.SPEAK = True at start; SPEAK_VOICE "Zira" matched by part of the installed voice's name, SPEAK_RATE, SPEAK_VOLUME). While she talks the microphone is muted: the window writes "mute"/"unmute" to the voice worker's stdin (gui_core.VoiceListener.send; voice_worker.py --control, class Control; the worker also ignores 0.5 s of room echo after the unmute and throws away half a sentence from before the mute; if the window dies, stdin ends and the worker ends too). The red button and the voice word "stop" end her talking; a spoken "stop" CANNOT be heard while she talks (the microphone is muted on purpose), use the red button or the Speak button. Jobs (WhatsApp, Instagram, duels) are separate processes and never speak. `python speech.py "text"` says something to test the voice. Tested here: text cleaning, the PowerShell program (Base64, injected voice names, ranges), the Speaker with a fake process (done, error, stop, replace), the mute logic with synthetic sound, the stdin line to a real child process, the window logic with a fake speaker. NOT tested: real sound (needs Dawid's ears). Honest limits: it sounds like Windows, not like Teto (RVC is the next step: needs her model files and GPU/CPU time next to LM Studio); English only in practice; she reads every chat answer including Miku's and Neru's long ones (cut at 700 characters).
- TETO'S REAL VOICE, RVC (rvc_worker.py, rvc_client.py, setup_rvc.py, speech.Speaker converter, 2026-10-18, Dawid gave voice_models/teto.pth + teto.index): the Windows voice speaks into a wave file (speech.script(..., wav=...)), RVC converts it into the Teto voice, a hidden PowerShell SoundPlayer plays it (speech.play_script). Everything heavy lives in .venv_rvc (Python 3.10, torch 2.1.1+cu118, rvc-python 0.1.5, fairseq; built once by `python setup_rvc.py`, which needs Python 3.10 and the Microsoft C++ Build Tools because fairseq has no Windows wheel; logs/setup_rvc.log); the main venv only has rvc_client.RvcClient (stdlib): it starts rvc_worker.py as its own process, JSON request lines in, `@rvc {json}` events out (loading, ready, done, error, note). The worker reads the model version (v1/v2) from the checkpoint (rvc_python trusts whatever it is told), picks cuda:0 when at least 1.5 GB of graphics memory is free (LM Studio uses most of the 8 GB of the RTX 4060) else the processor, restarts itself on the processor after an out-of-memory error, and warms up with a 1 s tone so the first sentence is not slow (the helper models hubert_base.pt, rmvpe.pt, rmvpe.onnx, ~0.7 GB from huggingface.co/Daswer123/RVC_Base, were downloaded on the first load into .venv_rvc, with Dawid's yes). Measured on his PC 2026-10-18: v2 model, 40 kHz, load + warm-up ~23 s, a 6.6 s sentence converts in 0.33 s once warm. The window starts the worker at start (gui.MainWindow.start_rvc, config.SPEAK_RVC = True; RVC_MODEL / RVC_INDEX / RVC_DEVICE / RVC_PITCH / RVC_F0 "rmvpe" / RVC_INDEX_RATE). Whatever goes wrong (still loading, crashed, timeout, no model) the plain Windows voice is played instead and the log says why once (speech event "fallback"), so she is never silent because of the real voice; a dead worker is restarted by the next sentence at most twice. `python rvc_worker.py --prepare` loads once, `--selftest --play` speaks one sentence plain and then converted (timings, loudness). Tested here: protocol and decisions of the worker (fake engine), the client (fake worker process), the Speaker pipeline (fake processes: order, fallback once, stop in every step, files cleaned up), the window logic. NOT tested by a machine: how the Teto voice SOUNDS (only ears can judge; the self-test only shows it is not silent: peak 0.62, rms 0.09), long replies end to end, the window with the real worker. Honest limits: the Teto voice follows the Windows voice's wording and rhythm (it is a voice changer, not a singer or an actor), English only in practice; it uses about 2 GB of graphics memory next to LM Studio (RVC_DEVICE = "cpu" if that hurts the models); killing the worker while it runs on the processor fallback can leave its child process behind (the quit line ends both).
- NATURAL SPEAKING VOICE, KOKORO (kokoro_worker.py, kokoro_client.py, setup_kokoro.py, speech.Speaker source, 2026-10-19, Dawid: "i would like a better thing than zira ... kokoro", English only, "i dont need 100% local i just need my disclosed info stay with me" -> Kokoro was chosen over Edge neural voices because Edge sends every spoken sentence to Microsoft): Kokoro (kokoro-onnx, 82M, offline, on the processor, nothing leaves the PC) speaks the words into a wave file INSTEAD of the Windows voice; RVC then makes it the Teto voice and the SoundPlayer plays it, so the chain is Kokoro -> RVC -> speakers. The Windows voice (Zira) stays as the fallback for the words: still loading (a sentence waits up to 8 s for a loading worker), not installed, crashed, timeout, unknown voice; the log says why once per reason (speech event fallback with voice "natural"). Heavy parts live in .venv_kokoro (Python 3.10-3.13, NOT 3.14; kokoro-onnx 0.6.x brings onnxruntime, numpy 2, espeakng-loader, phonemizer; a SEPARATE venv because rvc-python needs numpy < 2), built once by `python setup_kokoro.py` (no admin, no compiler; it also downloads voice_models/kokoro-v1.0.onnx ~325 MB and voices-v1.0.bin ~28 MB from the GitHub release model-files-v1.0 over https, through .part files, and checks the install with kokoro_worker.py --prepare; log logs/setup_kokoro.log). The main venv only has kokoro_client.KokoroClient (stdlib, same design as rvc_client: JSON request lines in, `@kokoro {json}` events out, a dead worker restarted at most twice). The worker cuts long text into pieces of <= 220 characters at sentence ends (the model has a phoneme limit), joins them with 0.12 s pauses, validates the voice name (^[a-z]{2}_[a-z0-9]+$) and clamps the speed to 0.5-2.0. Settings page (Teto speaking): SPEAK_KOKORO on/off (starts or stops the process), KOKORO_VOICE (af_heart default; af_bella, af_nicole, af_sarah, af_sky ...), KOKORO_SPEED; voice and speed go with every sentence, so they work at once. `python kokoro_worker.py --selftest --play` (in .venv_kokoro) plays one sentence. Tested here: worker decisions with a fake model, client with a fake process, setup with fake commands and a fake download, Speaker order/fallback/stop with fake processes, window logic (PC). NOT tested by a machine: how it SOUNDS, the real model download and install, the real worker on the PC. Honest limits: English only (Kokoro has no Polish or Vietnamese here); the saved RVC pitch/index rate were tuned for the Windows voice (Dawid had +9 and 1.0) and probably need a new tuning; it uses CPU time next to LM Studio.
- SENTENCE END SQUEAK / GURGLE FIX (2026-10-19, Dawid: "it glitches at the end", then "now sounds like shes got water in her throat and the same with the last it", then "now the sound got cut off", then "3 is the best"): CAUSE, measured on the PC files: Kokoro ends every sentence with a pitchless breath or "t" release and a low croak (vocal fry, ~70 Hz, irregular); RVC gave the breath a loud 730-800 Hz pitch (the squeak) and the croak jumping pitch (the gurgle). Changing pitch/index rate/loudness/protect alone did NOT fix it (variants A-K). FIX in three parts: (1) kokoro_worker speaks EACH SENTENCE as its own piece (split_sentences) and trim_tail() looks back from the end of each for the last clear vowel (steadiness > 0.6, pitch >= 0.7x the vowels before it, loudness >= 0.25x the loudest) and fades out with a cosine fade of KOKORO_END_FADE seconds after it (default 0.3: Dawid's pick of 0.1/0.2/0.3; 0.1 sounded cut off), then 0.25 s of digital silence at the end; (2) rvc_worker clean_pitch() is hooked into rvc_python's Pipeline.get_f0 (RVC_STEADY_PITCH, default on, --no-steady-pitch): voiced runs shorter than 4 frames (40 ms) lose their pitch, frames more than 1.6x away from the local middle pitch (+-25 frames) get the middle; the done event reports pitch_fixed (it repaired 36-41 frames with fades 0.2-0.3); (3) new settings RVC_RMS_MIX (0 = follow the input loudness) and RVC_PROTECT (0.5 = most) exposed. Also KOKORO_SAY_AS {"Dawid": "Dahvid"} in config (kokoro_client.respell, whole words, any case): Kokoro read "Dawid" as /dˈæwɪd/ ("down wit"), "Dahvid" is /dˈɑːvɪd/ ("Dahvit" would be /dˈɑːvɪt/). Dawid's comparisons used pitch +6, index 0.5, loudness 0, protect 0.5; his saved Settings still say +9 / 1.0 unless he changed them. HONEST LIMITS: judged only by Dawid's ears plus numbers (pitch tracking of the files); a longer fade lets more croak through, a shorter one sounds cut off; RVC adds random noise, so two runs of the same settings are never byte-equal. Dawid still wants "something better" (asked about talkloid) - see the handoff doc.
- VOICE PICK (2026-10-20 07:45, Dawid listened to logs/listen2 and said "number 8 the perfection but lack the emotion, we will fix that later maybe"): KOKORO_VOICE is now bf_emma (British female; the worker still gives Kokoro lang en-us, so the phonemes are American, and he judged it perfect that way), RVC_MODEL / RVC_INDEX now voice_models/teto_utau.pth / .index (trained 2026-10-19/20 with Applio on 36 min of the official Teto UTAU voicebanks; the old internet teto.pth, 95 s of training audio, stays in voice_models as the fallback and is not deleted). His saved Settings keep RVC_PITCH 6, index rate 0.5 (the settings of the files he heard). What was heard was logs/listen2/08_bf_emma_teto.wav. Why bf_emma: my tracker found the fewest squeak-high frames and pitch jumps with Teto on it (1 and 2), af_heart looked clean to the tracker but he still heard a glitch in it, nicole and sky were the worst. KNOWN LIMIT: Kokoro has no emotion control, so the voice is clean but flat (his words: lacks the emotion); options for later are speed/pause variation, punctuation, or a different text-to-speech model with emotion (heavier, needs his yes to download).
- EMOTIONAL VOICE + SQUEAK REPAIR + PIECE-BY-PIECE SPEECH (2026-10-20 ~09:00; Dawid 07:51 "the same as emma but with emotion but no breathing", 07:54 "yes and test it ... do it all for me", 08:20 "number 2 lively teto is good but its still abit glitchy on high pitch and the no breath is much worse than normal, fix the high pitch glitch", 08:25 "do what you think is the best choice"). (1) chatterbox_worker.py + chatterbox_client.py: Chatterbox (Resemble AI, MIT, chatterbox-tts 0.1.7, torch 2.6.0+cu124) in its own venv OUTSIDE the repo (config.CHATTERBOX_PYTHON = C:/dev/voice_training/chatterbox/venv, model cache CHATTERBOX_HF_HOME, the client sets HF_HUB_OFFLINE=1), copies voice_models/emma_reference.wav (= logs/listen2/08_bf_emma_kokoro_only.wav, git-ignored folder) and speaks with CHATTERBOX_EXAGGERATION 0.7 / CHATTERBOX_CFG 0.3 (Dawid's pick "2_lively" of logs/listen3). Same line protocol as kokoro_worker ("@chatterbox " events; it reuses kokoro_worker.split_text/write_wave); kokoro_client.KokoroClient was generalised for it (class attributes KIND/NAME/LABEL/WORKER/PREFIX/ERROR, hooks _env/_request/_restart_allowed; Kokoro's behaviour and messages unchanged). GRAPHICS MEMORY RULES (measured: 3.7 GB peak; ~1 s work per 1 s speech on the RTX 4060, ~4 s per 1 s on the processor = unusable, so never the processor unless --device cpu): it starts only with CHATTERBOX_MIN_FREE_GB 4.5 free (client asks nvidia-smi; worker checks again, exit code 4 = no room), at window start only after RVC is ready (on_rvc), else lazily from Speaker (that sentence goes to Kokoro: load_wait 1 s); models.ModelManager.before_swap (new hook, called right before an LM Studio model load/swap) = MainWindow.free_graphics_for_brain stops it so the brain always gets the card; it ends itself after CHATTERBOX_IDLE_MINUTES 10 (memory back for games); 2 real crashes (codes other than 0 idle/quit and 4 no room) = off until the window restarts. With a loaded LM Studio model (~5.6 GB) + RVC there is no room on 8 GB, so in practice it speaks when LM Studio has nothing loaded or a cloud brain answers; Kokoro Emma otherwise. Settings: SPEAK_CHATTERBOX, CHATTERBOX_EXAGGERATION, CHATTERBOX_CFG (44 settings then). (2) speech.Speaker: `source` may be a list (gui passes [chatterbox, kokoro]); fallback events carry the source's LABEL ("emotional" fallbacks are not shown in the log, on_chatterbox says why); a reply is spoken in pieces (speech.pieces: first <= 120 chars, then <= 260, cut after sentence ends): a helper thread writes+converts the next piece while the current one plays, so the first words come after one short piece (job.procs is a set now; stop kills all). (3) rvc_worker.fix_squeaks (RVC_FIX_SQUEAKS, default on, --no-fix-squeaks): the Teto model (trained on sung UTAU syllables) whistles 700-900 Hz where the spoken source has NO note (breaths, s/h) - found with logs/pitch_lab.py: the pitch the model got was 0 at every squeak, so pitch caps/smoothing/lower pitch could not help (pitch +4/+3 were worse on average over 4 runs). Repair after conversion: 10 ms frames, converted pitch > 450 Hz and steady > 0.55 while the source frame has no note (steadiness <= 0.5) -> the spoken source sound is put back there (resampled, loudness matched); over a note but > 1.6x the expected (shifted) pitch -> turned down to 0.1; 1 frame margin, 10 ms ramps; ~0.1 s per 14 s reply. Measured on 4 runs each (squeak loudness, % of speech): lively 0.95 -> 0.13 (index 0.3), Emma 0.66 -> 0.07; done event reports squeaks_fixed. Also FIXED a wrong description: RVC protect 0.5 is OFF (the library blends only below 0.5), not "most". Dawid's saved Settings: RVC_INDEX_RATE 0.3 (fewer squeaks than 0.5 with Chatterbox), protect stays 0.5. Dawid disliked the input breath gate (logs/listen3 *_no_breath "much worse"), so nothing is cut before RVC. HONEST LIMITS: squeak numbers come from my own pitch tracker (the same kind that finds them), ears decide; RVC is random per run; pieces add a short PowerShell start gap (~0.3 s) between pieces; the emotional voice is slower (a long reply keeps ~1 piece ahead only if the card is free).
- AFTER DAWID LISTENED (2026-10-20 08:53-09:00): "the old way is better cus the new one have some of the emma voice sneaked in" -> RVC_FIX_SQUEAKS default now False (code stays, Settings can switch it on). "lively A and emotional C sounds the best" (logs/listen6: lively without a ceiling, very emotional with high notes held below ~380 Hz) -> new RVC_PITCH_CEILING (Hz, default 0 = off; rvc_worker.soft_ceiling on the SHIFTED pitch track in the get_f0 hook: above the knee f -> knee * (f / knee) ** 0.3; --pitch-ceiling; done event notes_held; 45 settings now). "when shes trying to say something loud she sound like shes out of breath" -> logs/listen7 (very emotional, ceiling 380): my clarity score on the loudest 30 % of frames (breathy = periodicity < 0.6): C index 0.3 18.5 %, E index 0.6 16.7 %, F loudness mix 0.4 13.9 %, G protect 0.33 18.6 %, H index 0.6 + loudness mix 0.4 10.7 % (one run each; his ears pick). Likely cause: the UTAU banks have no loud or shouted singing, so the model guesses there. "just make her say my name normaly ... just put david" -> KOKORO_SAY_AS {"Dawid": "David"} (Kokoro and Chatterbox both use it).
- FASTER FIRST WORDS (2026-10-20 09:12, Dawid: "speed? a bit slow" -> "Takes long to start"): measured on his PC (logs/latency_job.py, log logs/latency_job.log): emotional voice 9 chars 1.3 s, 40 chars 2.3-2.7 s, 95 chars 4.1-4.7 s (it writes ~1.4x faster than she talks); Kokoro 0.4 / 0.7 / 1.7 s; RVC 0.7-1.2 s per piece; starting the PowerShell player ~0.5 s. So the old first piece (up to 120 chars) cost ~6.5 s before her first word with the emotional voice. speech.pieces now: first piece <= 50 chars (FIRST_PIECE), each later piece at most twice the one before (up to PIECE 260) so the next one is ready before the current one ends, and a first sentence longer than 2x50 is cut after a comma. Expected first word: ~3.5-4 s emotional, ~2 s Kokoro (not yet measured end to end in the window). Not changed: she still waits for the WHOLE reply from the brain before speaking (speaking while the reply is still being written would be the next big step).
- CHAT JOBS WITHOUT A REPLY CAP + ENGLISH-ONLY "hey Teto" (2026-10-20 19:30, Dawid: "reply to unlimited messages until the time goes out" and "hey teto ... too bad at recognize vietnamese from the actual hey teto ... just hey teto in english"; he said the problem is that it WAKES ON VIETNAMESE talk, not that it misses). (1) whatsapp_chat.MAX_REPLIES is now None: no cap, the watch time (--minutes, the "Watch for" box, up to 240) ends the run; the 20 s gap, the one-chat pin, the risky-draft filter and the gate stay (WhatsAppGate(max_sends=None) = no cap; a number still caps). gui_core job texts say "every new message until the watch time ends". Tick "Answer the newest message once" OFF for a watching run (it was ticked in his screenshot). (2) voice_core.gate + voice_worker.load_transcriber(english_only, gate_log): the speech model is forced to English, so Vietnamese comes out as English-looking nonsense and the "Hey Teto" in the prompt pulls it towards her name. Now a sentence that LOOKS like a call (or that arrives while she waits for a command) must also pass: (a) faster-whisper detect_language: Vietnamese or a look-alike (vi th zh yue km lo my) as the likeliest AND English below 0.4 -> dropped (ja is deliberately not in the list: "Teto" is a Japanese word); (b) a call whose average log-probability is below -1.1 is dropped (a command is not judged by this). Ordinary talk costs nothing extra (the language guess runs only for call-like text). "hay" and "hei" are no longer greetings ("hay"/"hãy" are everyday Vietnamese words). Setting VOICE_ENGLISH_ONLY (default True, Settings > Listening). logs/voice_gate.log (git-ignored, restarts at 200 KB) gets one line per dropped call-like sentence (language numbers only, NO speech text) and per call that was heard (with its words, which the window shows anyway): that is what to read to tune ENGLISH_MIN / MIN_WAKE_LOGPROB. NOT tested on a real microphone or the real model: the numbers are reasoned guesses; a heavily accented real "hey Teto" can now be dropped as "not sure" (look in the gate log, then loosen MIN_WAKE_LOGPROB). The honest real fix for Google-Assistant quality would be a trained wake-word model (openWakeWord / Porcupine), which needs a download and training/account: not done.
- AUTOMATIC MEMORY (automemory.py, 2026-10-18, Dawid: "make so the memory automatically get puts in after each chat, jobs and a very shortened version of each auto chat in Instagram"): Teto files short notes into her memory (data/memory.sqlite3) by herself, three kinds, marked in the memory (kind chat / job / social, memory.AUTO_KINDS; source "auto (...)"): (1) CHAT: after every chat answer (main.Session.handle, so window and console) `Chat with Teto: Dawid said "...", she answered "..."` (130 + 180 characters at most; commands, desktop requests, errors and greetings of fewer than 3 words leave nothing); (2) JOB: when a job started from the window ends (gui_core.JobRunner on_finish -> automemory.job_hook): `Job "Instagram" ended ok after 4 min: <last output line>`, or failed (exit N), or was stopped by Dawid (JobRunner.stop marks it); jobs started from VS Code's Run button leave no note; (3) SOCIAL: when a whatsapp_chat.run (WhatsApp and Instagram share it) ends, however it ends (done, error, Ctrl+C), ONE very short note `Instagram chat with Ola (2026-10-18): <one line>`, written by her model (alias teto, temperature 0.3, 90 tokens, the chat text marked untrusted in the prompt) or, when the model fails, a plain excerpt ("2 of 2 messages answered. They last said ..."); nothing happened = no note; only apps in config.MEMORY_AUTO_SOCIAL (("Instagram",); add "WhatsApp" for it). Safe by construction: automemory never raises into a chat or a job; the memory's secret filter still drops a note that looks like a password or card number; automatic notes beyond config.MEMORY_AUTO_KEEP (200) are deleted oldest first, your own notes/facts/preferences/decisions are never trimmed. Recall: a chat prompt gets up to MEMORY_RECALL (3) of YOUR memories plus up to MEMORY_RECALL_AUTO (1) matching automatic note (they are told apart: MemoryStore.search(kinds=...)); the usual "(using memory #N)" line shows which. /memories lists your memories and the last 10 automatic notes; the Memory page shows all of them with their kind and Forget works on any. Switches: MEMORY_AUTO_CHAT, MEMORY_AUTO_JOBS, MEMORY_AUTO_SOCIAL, MEMORY_AUTO_KEEP, MEMORY_RECALL_AUTO (config.py). FORGETTING BY AGE (2026-10-18, Dawid: "when a memory doesn't get used for a long time delete it after like 2 weeks"): every memory has a `used` time (memory.py column, added to old files by MemoryStore itself; saved/corrected/put into a chat prompt = used: Session._recall calls store.touch; old rows without it count from `updated`); automemory.sweep deletes the AUTOMATIC notes unused for config.MEMORY_EXPIRE_DAYS_AUTO (14) days, and YOUR memories only when MEMORY_EXPIRE_DAYS_OWN is set above 0 (default 0 = they stay: decision by Claude, not asked, because silently losing what he told her to keep seemed worse; he can switch it on). It runs when a store is opened (main._open_memory, automemory.open_store) and after every automatic note; it never raises. Reading the Memory page or /memories does not count as use. Tested with fake dates (MemoryStore.expire(now=)). MemoryStore got a lock (the window, job reader threads and the chat all write), search(kinds=), prune(kinds, keep). Tested here: notes, trimming, secrets, switches, a broken store, summary with a fake model and without, whatsapp_chat.run with fakes (note after done, error, Ctrl+C), JobRunner with real child processes (ok, stopped, hook that raises), recall order. NOT tested live: a real Instagram run and the real model's summary wording. Honest limits: chat/job notes are plain excerpts, not clever summaries; a friend's words (shortened) end up in the plain memory file and may be fed back into later prompts (the memory note and the summary prompt say they are data, never orders, but a small model can still be swayed: forget a strange note); the file is plain text on this PC.
- AI STACKS (aistack.py + the AI Stacks page of gui.py + /stack, 2026-10-18, Dawid: "AI Stacks is Teto 2.0's multi-model orchestration system ... Teto: user-facing, Miku: the controller, specialist models ... a control-center panel ... must reflect real application state"): a team of the LM Studio models coordinated BY CODE. Teto talks to Dawid; "Miku" is the controller = the rules in aistack.py (a model never decides routing, retries, permissions or what counts as good); the models only write text, one task at a time (8 GB card: parallel models would only swap). FLOW: submit(text, tier) -> classify() by word/length rules (easy / medium / hard; Dawid can force a tier; reason is recorded) -> missing_info() (too vague = no model is called, Teto asks Dawid first) -> routed to the model of that tier (config.STACK_ROUTES teto/miku/neru, changeable on the page, kept in data/aistack.json) -> check_answer() (not empty, code fences closed, fenced Python only PARSED with ast, never run) -> failed check or rejected answer = next tier up with the reason told to the next model (hard tier retries itself), a failed call is retried config.STACK_RETRIES (1) then the model is excluded for that task, at most STACK_MAX_ATTEMPTS (3) answers, then "failed" with the story kept -> hard results get a SECOND OPINION from another model (config.STACK_REVIEW off/hard/all; PASS/FAIL parsed by code; FAIL = rejected, unclear = recorded as unclear, no second model = recorded as skipped) -> Teto announces it in the chat ("Teto > AI Stacks task #3 is done (miku, passed by neru): ..."). MODEL ASKS: a model may answer "NEED_INFO: <question>" (max 2 per task, not counted as an attempt): the task parks as "needs your answer", Teto asks in the chat, answer on the page or /stack answer N text. APPROVALS: a model with ask-first (config.STACK_ASK_FIRST = neru: 38 GB, ~90 s load) is only used after Dawid's explicit yes; the task parks (WAITING) and the others go on; yes = continues, no = another model or a failure, never the refused one; also applies to a second-opinion model; /stack approve|deny N. Unavailable models (switched off, not found in LM Studio, LM Studio offline) are skipped with the reason on the task; nothing is guessed. PAGE (5th page "AI Stacks", tabs Pipeline / Models / Routing / Approvals): Pipeline = Run box (+ Auto/Easy/Medium/Hard) that only runs when pressed, task table, full details of the selected task (request, every handoff, the text sent to each model, replies, checks, escalation reasons, second opinion, errors, result), Answer / Cancel / Retry buttons; Models = real state per model (found? loaded? busy with which task?), On and Ask-first checkboxes; Routing = model per tier + second opinion mode; Approvals = Allow / Refuse. The rail button shows a count (N) when something waits for Dawid. Opening the page starts NO task and calls no model (it only asks LM Studio what exists). COMMANDS: /stack <task>, /stack (status), /stack answer|approve|deny|cancel|retry N [text]. Tasks are in memory (last config.STACK_HISTORY = 50), settings are on disk. HONEST LIMITS: difficulty rules are words and length, not understanding (force the tier when wrong); a model call that already started cannot be interrupted (cancel applies when it returns); a second opinion is another small model's judgement, not proof; stack tasks only produce TEXT (never click, type or send: that stays /agent and the chat); each switch between models costs a load (Teto ~ Miku ~20 s, Neru ~90 s) so a task that climbs tiers is slow; Miku the MODEL is only a worker/reviewer here (the controller is code); the first real run of the GUI page is unverified until Dawid has used it. Tested: test_aistack.py (58 tests with fake models: routing, escalation, checks, retries, review, approvals, questions, cancel/retry, roster, describe, real worker thread), test_main.py StackCommandTests, test_gui.py AIStacksPageTests (run on the PC only; PySide6 is not in the sandbox).
- STARTING APPS BY NAME (apps.py + control.Controller._open_app + policy.app_risk + /apps, 2026-10-18, Dawid: "can you make so that teto can use other apps in the computer?"): Teto could already click inside native Windows apps (UI Automation: /do, /agent) but "open spotify" only worked if a button called that was on screen. Now, when no element matches and the name is not a known site, control looks the name up in Windows' own list of installed apps (apps.AppIndex: PowerShell `Get-StartApps` as JSON, fallback = the .lnk shortcuts in the two Start Menu folders; read once, kept config.APPS_CACHE_SECONDS = 600, read again early if a name is not found and 30 s passed) and starts that app like the Start menu does (`explorer.exe shell:AppsFolder\<AppID>` or os.startfile on a shortcut: no shell, no arguments). Order for "open X": on-screen button first, then known site, then installed app, then the picker model. SAFE BY CONSTRUCTION: only entries of the list can be started (a path, a command or an address in the request is never run; the model never picks a command; the match is by code: whole name, name starting with it, all words, then a spelling-alike flagged as a guess); junk entries (uninstall, readme, help, setup...) are not offered; "in <window>, open X" never launches; policy.app_risk: plain apps start by themselves, but shells/admin tools/installers/Windows Security/Python/Ubuntu/password-and-money apps (RISKY_APP + SENSITIVE_WINDOW), spelling guesses, and (in /agent mode) apps the user's own goal did not name, ask first in the popup; AUTO_APPROVE_SAFE=False asks for all; dry run only says what it would start. After starting it waits up to APPS_LAUNCH_WAIT (8 s) for a window with the app's name or for the window in front to change, and says honestly "its window is up" or "I can't see its window yet". Several matches ("open microsoft") = asks which. config: APPS_ENABLED (switch), APPS_CACHE_SECONDS, APPS_LIST_TIMEOUT, APPS_FUZZY_CUTOFF, APPS_LAUNCH_WAIT/POLL, APP_ALIASES (vs code, chrome, calc, word...). /apps lists what Teto can start (first 40 names), /apps <name> says what that name would start (never starts anything). Wired in main._main and gui.build_engine (app_index=apps.AppIndex()); Controller(app_index=None) = off, which is what all tests use unless they pass a fake. Tested here with fakes: test_apps.py (matching, aliases, junk, JSON shapes, fallback, start commands, cache, /apps lines, policy) and test_control.AppLaunchTests (16 cases incl. paths never run, ask-first, dry run, agent goal), test_main.AppsCommandTests. NOT tested live: the real Get-StartApps output on this PC, the real start, window detection, how Store apps (Calculator, Spotify from the Store) behave. HONEST LIMITS: this STARTS apps; it does not make Electron/Chromium apps (Discord, Spotify, VS Code, Slack) readable inside: their content is mostly hidden from UI Automation unless the app is started with --force-renderer-accessibility, which this does NOT add (needs the real exe path and a live test); inside such apps Teto can still use keys (ctrl+...) and the image-based picker (~45 % right), so "play X in spotify" will often fail. Only "open/launch X" routes here (router verbs); "start X"/"run X" are left to chat on purpose.
- SETTINGS PAGE (settings.py + gui_settings.py + the 6th rail page "Settings", 2026-10-18, Dawid: "make it so I can change more settings in the GUI and it saves"): 45 settings (36 + 4 voice ones from 2026-10-19 + RVC_FIX_SQUEAKS, RVC_PITCH_CEILING and 3 emotional-voice ones from 2026-10-20) in 6 cards (Chat, Safety, Teto speaking, Listening, Memory, Steps and limits), each defined ONCE in settings.SETTINGS (config name, label, kind bool/int/float/choice/text/sites/multi, range or choices, help, WHEN it takes effect). config.py stays the defaults; data/settings.json (git-ignored) holds only the values that differ from them. settings.Store: made BEFORE applying (it remembers config.py's values as the defaults), use_saved() checks every saved value (unknown names, wrong types, out of range: skipped with a note shown in the chat; a broken file never stops Teto) and setattr()s them into config. Called at the start of gui._main, main._main and the run_whatsapp.py / run_instagram.py jobs (NOT at import of config.py: tests must always see the defaults; a test that saves restores config itself). Save = check all (any bad value: nothing written) -> atomic write (tmp + os.replace) -> apply -> the window does what the change needs at once: speaking voice/speed/volume go into the running Speaker, any RVC_* or SPEAK_RVC change stops her real voice and starts a new client with the new settings (about half a minute; off = plain voice only), listening settings are handed to the listener the next time Voice is switched on (VoiceListener.set_args), CHAT_MODE / SPEAK / VOICE_AUTOSTART / MEMORY_ENABLED after a restart (each row shows a pill saying when). Undo shows what is in effect, Defaults... shows config.py's values (kept only after Save), Test voice says one sentence with the saved settings even when Speak is off. Most settings are read by the code at every use (policy, automemory, autopilot, control, llm), so Save is enough. Safety: TRUSTED_SITES must be plain site names (max 12), and an ending many sites share (co.uk, com.pl) is refused because policy.trusted_site would then trust every site under it; the policy rules themselves are not settings. Tested: test_settings.py (16, on a stand-in config), test_gui.SettingsPageTests (10, PC). NOT done: model aliases, sites list and AI Stacks routes are not on this page (the routes are on the AI Stacks page).
- LOOK (2026-10-18, Dawid: "make it look like a proper GUI"): kept the warm-graphite theme and every widget name (the tests use them); added line icons on the rail (gui_icons.py: drawn with QPainter at 2x, dim / bright when checked, no image files), slim dark scroll bars, styled check boxes (green = on, also disabled+checked stays visible), a dark combo-box list, a divider above the Dry run/Live status, settings cards with every editor in one column. The "who answers" text next to the chat buttons wraps instead of being cut off. Checked with pictures of every page drawn on the PC (logs/shot_*.png, stand-in parts, QT_QPA_PLATFORM=windows).
- CHAT MODEL (main.Session.chat_mode, /mode, 2026-10-17, Dawid: "put the model selection for chatting? miku,teto,default"): who answers CHAT. default = as before (Teto, code talk goes to Miku by itself via router.py); teto / miku / neru = locked: every chat line goes to that voice, no automatic switch. Control and /agent requests stay Teto's whatever the mode. /mode <default|teto|miku|neru|auto> in the console and the window; a typed /teto /miku /neru moves an active lock along (in default mode it only switches, as before). Default starts again from Teto. The window has four buttons on the Chat page (Default, Teto, Miku, Neru) that send /mode; the engine state carries "mode". Choosing a mode loads nothing; the model swap happens with the next message.
- NEW WINDOW (gui.py + gui_core.py, 2026-10-16, Dawid: "remake the gui so it looks better for all the function it can do"): a rail on the left with four pages and an always-visible "Stop everything" (engine.stop + ends every job). Chat: Teto/Miku/Neru as colour-striped voice buttons, name chips in the transcript (gui_core.render_line, everything escaped), command chips (/agent /do /remember /calc /time /memories /models /tools /reset) that only PUT the command in the box. Jobs: every run_*.py script (WhatsApp, Instagram, ChatGPT+DeepSeek, code duel, Teto+ChatGPT, Teto+DeepSeek, tests+lint, Wikipedia test) with its options; gui_core.JobRunner starts it as its own process (python -u, CREATE_NO_WINDOW, stdin/stdout pipes, kill on stop), so each script's own safety gate stays in charge; output streams live (questions without a newline show at once); y/n/e/q buttons for --ask; a yes/no question before any job that acts by itself; only ONE browser job at a time (gui_core.browser_conflict); closing the window with jobs running asks first. Memory: table + search, add (kind), change text, forget (asks). Models: ModelManager.status_lines in the background. Look: warm graphite, voice colours as track strips, Bahnschrift for headings, Segoe UI Variable for text, Cascadia Mono for job output (gui_core.pick_font falls back). Checked on the PC: 107 tests (test_gui, test_gui_core, test_whatsapp_chat) OK, screenshots of every page with a fake engine looked right. Not yet used with the real engine or a real job from the window.
- GUI chat test (dry run, 2026-10-14): chat, /remember, "(using memory #1)", /calc, /time, Vietnamese
  (to/cau style) and the browser-task routing all worked; the Teto browser was not running.
- The server is reachable on the Tailscale address (100.79.x.x:1234) ON PURPOSE (Dawid, 2026-10-14):
  his other devices use it. Do not switch it to localhost-only.

## Review 2026-10-14 (old code), fixed with tests
- spelling-only matches were clicked like exact names ("click play" -> "Pay now"): now guesses.
- the confirm popup rendered HTML from page element names (Qt auto rich text): now plain text.
- policy: an ADDRESS typed into a browser's address bar ran with Enter without asking (the bar
  counts as a search field): now asks (policy.ADDRESS_FIELD / LOOKS_LIKE_ADDRESS).
- main.py: after Ctrl+Alt+Q every later console request failed until restart: run_line resets.
- llm.py: calls to the local LM Studio never go through a proxy (llm._open).
Known, not fixed: every model call still asks LM Studio once what is loaded (for the swap warning).
FIXED 2026-10-18 (audit): desktop typing was ASCII-only (pyautogui drops ż, ế...). Now hands.py types any text
that is not plain ASCII as Unicode key events (Windows SendInput + KEYEVENTF_UNICODE, one character at a time,
abort hotkey and failsafe corner checked between characters); plain ASCII still goes through pyautogui.write.
Only the REAL backend gets the real keyboard (Hands(backend=None) on Windows): a fake backend in a test never
does, so tests on the PC cannot type into the window in front. Checked live on the PC into a test window of its
own: Polish, Vietnamese and German letters arrive exactly; an EMOJI (two UTF-16 units) landed at the START of the
box, so actions._text refuses characters beyond U+FFFF on the desktop (the Teto browser still types emoji).

## Review 2026-10-18 (audit of the whole project; Dawid: "review the code base and optimize it")
Checked and FINE (no change): safety rules (model-written code is never run, no permanent deletes, every
subprocess is a fixed command, secrets filtered, typed text never logged); no dead code; every config.X used is
defined and every setting is used; all text files read/written as UTF-8; every thread is a daemon. aistack.py
survived a random stress test (30 runs, 25 tasks each, random model replies/errors, a 2nd thread pressing every
control): nothing stuck, no exception. MemoryStore survived 8 threads adding/searching/expiring at once.
MEASURED on the PC: `import gui` 0.9 s warm / 4.6 s right after boot, ~60 % of it pyautogui + pywinauto;
build_engine 0.05 s, MainWindow 0.15 s, first paint 0.19 s; screen.snapshot 0.3-0.5 s; app list 164 apps in
1.4 s. NOT changed on purpose: loading pyautogui/pywinauto later would shave ~0.5 s but changes WHEN the
process sets its DPI awareness and COM threading, which clicks depend on (untestable without Dawid).
Fixed (one commit each): Unicode desktop typing (above); memory page actions on a memory that vanished in the
background; one GUI clock instead of two; JobRunner closes a finished job's pipes (leaked 2 handles per run);
tests: no more queue.Empty tracebacks from test_rvc_client's fake worker, no ResourceWarnings (stores and
pipes closed), the browser integration tests use a 0.25 s navigation grace (the local test site starts loading
in milliseconds; real sites keep 0.6 s): the suite went from ~40 s to ~31 s here.

## Gotchas
- Chromium browsers expose page content to UI Automation only when started with
  --force-renderer-accessibility (tools/make_opera_shortcut.ps1), and only the active tab.
  FOUND LIVE (2026-10-11): even with the flag and accessibility fully on (opera://accessibility),
  Opera's window sometimes shows UI Automation only ~8 empty panes (worked at 20:05, dead after
  ~20:08, survived restart, tabs, focus, registering UIA event listeners). Cause unknown, so the
  browser route does NOT rely on UI Automation any more. UIA stays for desktop apps.
- Chrome 136+ ignores --remote-debugging-port on the DEFAULT profile folder: it needs its own
  --user-data-dir. Anything that can reach the port controls the browser (and its logins).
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
