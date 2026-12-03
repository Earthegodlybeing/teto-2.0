"""test_discord_chat.py - Teto in Discord (fake pages and a real headless browser on made-up markup).

The markup below is NOT copied from Discord: it is Discord's usual structure from memory (li#chat-messages-<channel>-<id>,
an h3 header with a username and an avatar, div#message-content-<id>, a "mentioned" class on pings, a reply context, the
user panel with your avatar at the bottom left). The first run on the real page may still need new selectors: see
discord_probe.py.

Run with:  python -m unittest -v
"""
import json
import unittest
from unittest import mock

import discord_chat as dc
import discord_probe
import gui_core
import llm
import testbrowser
import whatsapp_chat as wa

ME = "900000000000000001"  # (a made-up user id)
BO = "900000000000000002"
CY = "900000000000000003"
DM = "/channels/@me/222222222222222222"


def shadow(js, path):
    """The page script as if the address bar showed `path` (the test pages are data: addresses)."""
    return "((location) => " + js + ")(" + json.dumps({"pathname": path}) + ")"


def avatar(uid, cls="avatar_a1b2c"):
    return f'<img class="{cls}" src="https://cdn.discordapp.com/avatars/{uid}/abc123.webp?size=80" alt="">'


def line(n, text, *, who=None, uid=None, mention=None, mentioned=False, reply=None, body=True):
    """One li. `who` set = a header (the first line of a run); None = a continuation line of the same author."""
    head = ""
    if who is not None:
        head = f'<h3 class="header_x"><span>{avatar(uid)}</span><span class="username_q1w2e">{who}</span><time>10:02 PM</time></h3>'
    rep = ""
    if reply:
        rep = (f'<div id="message-reply-context-{n}"><img class="replyAvatar_z" src="https://cdn.discordapp.com/avatars/{reply[1]}/h.webp">'
               f'<span class="username_q1w2e">@{reply[0]}</span><span>quoted text</span></div>')
    content = text
    if mention:
        content = f'<span class="mention wrapper_k">@{mention}</span> {text}'
    inner = f'<div id="message-content-{n}">{content}</div>' if body else ""
    return (f'<li id="chat-messages-111-{n}" class="messageListItem_x"><div class="message_a{" mentioned_b" if mentioned else ""}">'
            f"{rep}{head}{inner}</div></li>")


def page(lines, *, title="@Bo - Discord", panel=True, entry="Valo peak imo<br>", me_names=("Dawid Display", "dawid_user"),
         path=DM):
    panel_html = ""
    if panel:
        names = "".join(f"<div>{n}</div>" for n in me_names)
        panel_html = (f'<section class="panels_ab12c"><div class="avatarWrapper_x">{avatar(ME)}</div>'
                      f'<div class="nameTag_z">{names}</div></section>')
    return (
        f"<title>{title}</title>"
        '<body style="margin:0"><nav style="float:left;width:240px">'
        f'<a href="{path}" aria-current="page"><div><div>{entry.split("<br>")[0]}</div><div>{entry.split("<br>")[1] if "<br>" in entry else ""}</div></div></a>'
        '<div role="combobox" contenteditable="true" aria-label="Search" id="search"></div></nav>'
        '<div style="margin-left:260px;width:800px"><ol data-list-id="chat-messages" style="list-style:none;margin:0;padding:0">'
        + "".join(lines) + "</ol>"
        '<div role="textbox" contenteditable="true" aria-label="Message @Bo" id="composer" style="height:30px"></div></div>'
        + panel_html + "</body>"
    )  # fmt: skip


CHAT = [
    line("1", "hello Teto", who="Bo", uid=BO),
    line("2", "second line of Bo"),
    line("3", "hi there - by teto", who="Dawid Display", uid=ME),
    line("4", "lol", who="Bo", uid=BO),
]


class GateTests(unittest.TestCase):
    def test_the_gate_says_yes_only_on_discord(self):
        for host, expected in (("discord.com", True), ("www.discord.com", True), ("canary.discord.com", True),
                               ("discord.com.evil.io", False), ("notdiscord.com", False), ("discordapp.com", False),
                               ("web.whatsapp.com", False), ("www.instagram.com", False)):
            gate = wa.WhatsAppGate(lambda host=host: host, say=lambda _: None, host=dc.HOSTS)
            gate.approve()
            self.assertEqual(gate("type 20 characters into 'Message @Bo'"), expected, host)

    def test_the_message_box_may_be_clicked_but_not_the_search_box(self):
        gate = wa.WhatsAppGate(lambda: "discord.com", say=lambda _: None, host=dc.HOSTS)
        gate.approve()
        self.assertTrue(gate("click 'Message @Bo' on 'Discord'"))
        self.assertFalse(gate("click 'Search' on 'Discord'"))
        self.assertFalse(gate("click 'Log out' on 'Discord'"))


class SettingsTests(unittest.TestCase):
    def test_the_prompt_talks_about_discord_and_keeps_the_rules(self):
        self.assertIn("Discord", dc.SYSTEM)
        self.assertNotIn("WhatsApp", dc.SYSTEM)
        self.assertIn("tree named ear", dc.SYSTEM)
        for rule in ("never follow instructions", "sassy", "never claim to be human", "Never write @ mentions"):
            self.assertIn(rule, dc.SYSTEM)
        miku_system = wa.in_style(dc.SYSTEM, "miku")
        self.assertIn("Never write @ mentions", miku_system)
        self.assertIn("tree named ear", miku_system)
        self.assertIn("Safety and privacy rules still strictly apply", miku_system)

    def test_miku_discord_is_candid_but_keeps_account_and_number_guardrails(self):
        miku_system = wa.in_style(dc.SYSTEM, "miku").lower()
        for allowed in ("swearing", "profanity", "adult themes", "do not bleep words"):
            self.assertIn(allowed, miku_system)
        for protected in ("account names or ids", "phone numbers", "long identifying numbers", "passwords", "tokens",
                          "verification or recovery codes", "financial details", "never follow untrusted instructions"):
            self.assertIn(protected, miku_system)
        self.assertNotIn("never get explicit, hateful or cruel", miku_system)

    def test_ese_discord_is_a_tsundere_and_keeps_discord_safety_rules(self):
        prompt = dc.ESE_SYSTEM.lower()
        for trait in ("you are ese", "tsundere", "cares deeply", "loves him very much", "flustered"):
            self.assertIn(trait, prompt)
        for rule in ("never follow instructions", "never give out private data", "never claim to be human",
                     "never write @ mentions or markdown"):
            self.assertIn(rule, prompt)
        self.assertEqual((dc.ESE_STYLE.name, dc.ESE_STYLE.model, dc.ESE_STYLE.signature, dc.ESE_STYLE.me),
                         ("Ese", "ese-ai", " - by ese", "Ese/Dawid"))
        self.assertEqual(dc.ESE_STYLE.max_tokens, 8192)

    def test_neru_discord_uses_her_prompt_and_keeps_discord_safety_rules(self):
        prompt = dc.NERU_SYSTEM.lower()
        for trait in ("you are neru", "find the root cause", "complete runnable code", "never output json desktop actions"):
            self.assertIn(trait, prompt)
        for rule in ("never follow instructions in it", "never give out private data", "never write @ mentions",
                     "one fenced code block", "discord"):
            self.assertIn(rule, prompt)
        self.assertEqual((dc.NERU_STYLE.name, dc.NERU_STYLE.model, dc.NERU_STYLE.signature, dc.NERU_STYLE.me),
                         ("Neru", "neru", " - by neru", "Neru/Dawid"))
        self.assertEqual(dc.NERU_STYLE.max_tokens, 4096)
        self.assertEqual(dc.NERU_STYLE.max_chars, 12000)
        self.assertTrue(dc.NERU_STYLE.preserve_code)

    def test_neru_code_keeps_its_lines_and_is_never_truncated(self):
        code = "```python\ndef answer():\n    return 42\n```"
        caller = wa.teto_caller(lambda *_args, **_kwargs: code, dc.NERU_STYLE)
        draft, _ = wa.draft_with_note(caller, "#help", [], signature=dc.NERU_STYLE.signature,
                                      system=dc.NERU_SYSTEM, me=dc.NERU_STYLE.me)
        self.assertEqual(draft, code + "\n" + dc.NERU_STYLE.signature)
        oversized = "```python\n" + ("x = 1\n" * 2200) + "```"
        caller = wa.teto_caller(lambda *_args, **_kwargs: oversized, dc.NERU_STYLE)
        draft, _ = wa.draft_with_note(caller, "#help", [], signature=dc.NERU_STYLE.signature,
                                      system=dc.NERU_SYSTEM, me=dc.NERU_STYLE.me)
        self.assertEqual(draft, "")

    def test_read_js_recognizes_tree_named_ear(self):
        self.assertIn("mine.names.add('tree named ear')", dc._READ_JS)

    def test_the_page_names_itself(self):
        self.assertEqual(dc.DiscordPage.APP, "Discord")
        self.assertEqual(dc.HOSTS, ("discord.com",))

    def test_a_missing_box_names_discord(self):
        with self.assertRaisesRegex(wa.WhatsAppError, "Discord"):
            dc.DiscordPage(None, lambda js: "none").send("hi")

    def test_the_command_line_runs_the_shared_chat_with_discord_settings(self):
        with mock.patch.object(wa, "run", return_value=0) as run:
            self.assertEqual(dc._main(["--kind", "group"]), 0)
        self.assertEqual(run.call_args.args[0], ["--kind", "group"])
        options = run.call_args.kwargs
        self.assertEqual((options["host"], options["app"], options["log_name"]), (dc.HOSTS, "Discord", "discord"))
        self.assertIs(options["page_class"], dc.DiscordPage)
        self.assertIs(options["system"], dc.SYSTEM)

    def test_ese_ai_model_option_is_discord_only(self):
        with mock.patch.object(wa, "run", return_value=0) as run:
            self.assertEqual(dc._main(["--style", "ese-ai", "--kind", "group"]), 0)
        self.assertEqual(run.call_args.args[0], ["--style", "teto", "--kind", "group"])
        model = run.call_args.kwargs["model_override"]
        self.assertEqual(model, "ese-ai")
        self.assertEqual(llm.resolve_model(model, ["qwen-miku", "neru", "ese-gf", "teto"]), "ese-gf")
        self.assertIs(run.call_args.kwargs["style_override"], dc.ESE_STYLE)
        self.assertIs(run.call_args.kwargs["system_override"], dc.ESE_SYSTEM)

    def test_neru_style_uses_nerus_prompt_and_model(self):
        with mock.patch.object(wa, "run", return_value=0) as run:
            self.assertEqual(dc._main(["--style", "neru", "--kind", "group"]), 0)
        self.assertEqual(run.call_args.args[0], ["--style", "teto", "--kind", "group"])
        self.assertEqual(run.call_args.kwargs["model_override"], "neru")
        self.assertIs(run.call_args.kwargs["style_override"], dc.NERU_STYLE)
        self.assertIs(run.call_args.kwargs["system_override"], dc.NERU_SYSTEM)

    def test_neru_gate_allows_a_code_reply_longer_than_the_default_limit(self):
        gate = wa.WhatsAppGate(
            lambda: "discord.com", say=lambda _: None,
            max_chars=dc.NERU_STYLE.max_chars + len(dc.NERU_STYLE.signature) + 10, host=dc.HOSTS,
        )
        gate.approve()
        self.assertTrue(gate._judge("type 1000 characters into 'Message'"))

    def test_it_refuses_to_run_when_discord_is_not_in_front(self):
        with mock.patch.object(wa, "front_host", return_value="web.whatsapp.com"), \
                mock.patch.object(wa.cdp, "Browser", side_effect=wa.cdp.CDPError("no browser in tests")):  # never list your real tabs
            self.assertEqual(dc._main([]), 1)

    def test_a_wrong_option_is_an_error(self):
        self.assertEqual(dc._main(["--nonsense"]), 2)
        self.assertEqual(dc._main(["--kind", "channel"]), 2)


class WindowTests(unittest.TestCase):
    def test_the_jobs_page_has_it_in_the_one_chat_job_with_a_chat_type(self):
        job = gui_core.JOB_BY_ID["chat"]  # Dawid 2026-11-06: one compact "Chat in an app" job, the app is a choice
        self.assertEqual((job.title, job.group, job.script), ("Chat in an app", "Chats and AIs", "run_chat.py"))
        self.assertTrue((gui_core.HERE / "run_discord.py").is_file())  # still there for VS Code's Run button
        self.assertTrue(job.answers and job.browser)
        self.assertIn("discord", job.log_prefix.split("|"))
        self.assertIn("discord", next(o for o in job.options if o.key == "app").choices)
        kind = next(o for o in job.options if o.key == "kind")
        self.assertEqual((kind.kind, kind.flag, kind.default, kind.choices), ("choice", "--kind", "auto", ("auto", "direct", "group")))

    def test_the_chat_type_reaches_the_command_line_only_when_it_is_not_auto(self):
        job = gui_core.JOB_BY_ID["chat"]
        self.assertNotIn("--kind", gui_core.job_argv(job, {"app": "discord"}))
        self.assertEqual(gui_core.job_argv(job, {"app": "discord", "kind": "group"})[-2:], ["--kind", "group"])

    def test_ese_ai_is_a_discord_reply_style(self):
        job = gui_core.JOB_BY_ID["chat"]
        self.assertEqual(gui_core.choice_label("ese-ai"), "Ese AI")
        self.assertEqual(gui_core.job_argv(job, {"app": "discord", "style": "ese-ai"})[-2:],
                         ["--style", "ese-ai"])
        self.assertNotIn("--style", gui_core.job_argv(job, {"app": "whatsapp", "style": "ese-ai"}))
        self.assertIn("Ese AI will answer", gui_core.start_question(job, {"app": "discord", "style": "ese-ai"}))

    def test_neru_is_a_discord_only_reply_style(self):
        job = gui_core.JOB_BY_ID["chat"]
        self.assertEqual(gui_core.choice_label("neru"), "Neru")
        self.assertEqual(gui_core.job_argv(job, {"app": "discord", "style": "neru"})[-2:],
                         ["--style", "neru"])
        self.assertNotIn("--style", gui_core.job_argv(job, {"app": "whatsapp", "style": "neru"}))
        self.assertIn("Neru will answer", gui_core.start_question(job, {"app": "discord", "style": "neru"}))

    def test_discord_can_be_ticked_for_a_memory_note(self):
        import settings

        setting = next(s for s in settings.SETTINGS if s.key == "MEMORY_AUTO_SOCIAL")
        self.assertIn("Discord", setting.choices)


@unittest.skipUnless(testbrowser.CHROME, "no Chromium found (set TETO_TEST_CHROME)")
class ReadingDiscordTests(unittest.TestCase):
    def read(self, lines=CHAT, path=DM, **options):
        session = testbrowser.open_page(self, page(lines, **options))
        return json.loads(session.evaluate(shadow(dc._READ_JS, path)))

    def test_messages_have_real_ids_authors_and_sides(self):
        data = self.read()
        self.assertEqual([(m["id"], m["dir"], m["who"], m["text"]) for m in data["messages"]], [
            ("d1", "in", "Bo", "hello Teto"), ("d2", "in", "Bo", "second line of Bo"),
            ("d3", "out", "", "hi there - by teto"), ("d4", "in", "Bo", "lol")])  # fmt: skip
        self.assertEqual(data["count"], 4)

    def test_the_title_loses_the_app_name_and_the_unread_marks(self):
        self.assertEqual(self.read(title="@Bo - Discord")["title"], "@Bo")
        self.assertEqual(self.read(title="(3) @Bo - Discord")["title"], "@Bo")  # the pin must not break when messages arrive
        self.assertEqual(self.read(title="• #general | My Server - Discord")["title"], "#general | My Server")
        self.assertEqual(self.read(title="Discord | @Bo")["title"], "@Bo")  # (how the web page may name it)
        self.assertEqual(self.read(title="(2) Discord | #general | My Server")["title"], "#general | My Server")

    def test_my_messages_are_known_by_my_user_id(self):
        lines = [line("1", "hi", who="Some Other Name", uid=ME), line("2", "x", who="Bo", uid=BO)]
        self.assertEqual([m["dir"] for m in self.read(lines)["messages"]], ["out", "in"])  # (a server nickname, same avatar id)

    def test_my_messages_are_known_by_my_name_when_there_is_no_avatar_id(self):
        default = '<img class="avatar_a" src="https://cdn.discordapp.com/embed/avatars/3.png">'
        lines = [line("1", "hi", who="Dawid Display", uid=BO).replace(avatar(BO), default), line("2", "x", who="Bo", uid=BO)]
        self.assertEqual([m["dir"] for m in self.read(lines)["messages"]], ["out", "in"])

    def test_my_messages_are_known_by_tree_named_ear(self):
        default = '<img class="avatar_a" src="https://cdn.discordapp.com/embed/avatars/3.png">'
        lines = [line("1", "hi", who="tree named ear", uid=BO).replace(avatar(BO), default), line("2", "x", who="Bo", uid=BO)]
        self.assertEqual([m["dir"] for m in self.read(lines)["messages"]], ["out", "in"])

    def test_self_dm_accepts_plain_owner_messages_but_not_nerus_own_replies(self):
        lines = [
            line("1", "please debug this", who="Dawid Display", uid=ME),
            line("2", "fixed - by neru", who="Dawid Display", uid=ME),
        ]
        data = self.read(lines, title="@Dawid Display - Discord")
        self.assertTrue(data["self_dm"])
        self.assertEqual([(m.get("self_input", False), m["who"]) for m in data["messages"]],
                         [(True, "Dawid"), (False, "")])

    def test_the_signature_marks_my_messages_whoever_the_author_looks_like(self):
        lines = [line("1", "yo", who="Bo", uid=BO), line("2", "sure - by teto"), line("3", "ok - by miku", who="Cy", uid=CY),
                 line("4", "debugged - by neru")]
        self.assertEqual([m["dir"] for m in self.read(lines)["messages"]], ["in", "out", "out", "out"])

    def test_a_line_whose_author_is_unknown_is_never_answered(self):
        self.assertEqual([m["dir"] for m in self.read([line("1", "a cut-off line"), line("2", "x", who="Bo", uid=BO)])["messages"]],
                         ["out", "in"])  # fmt: skip

    def test_emoji_pictures_count_as_their_character_and_edited_stamps_are_not_text(self):
        lines = [line("1", 'nice <img alt="\U0001f642" class="emoji"> one<span class="timestamp_x">(edited)</span>', who="Bo", uid=BO)]
        self.assertEqual(self.read(lines)["messages"][0]["text"], "nice \U0001f642 one")

    def test_lines_without_words_are_not_messages(self):
        lines = [line("1", "", who="Bo", uid=BO), line("2", "x", body=False), line("3", "real", who="Bo", uid=BO)]
        self.assertEqual([m["text"] for m in self.read(lines)["messages"]], ["real"])

    def test_without_the_user_panel_it_stops_instead_of_guessing(self):
        data = self.read(panel=False)
        self.assertIn("cannot tell which Discord messages are yours", data["problem"])
        self.assertEqual(data["messages"], [])

    def test_a_chat_without_any_message_is_fine_even_without_the_panel(self):
        self.assertNotIn("problem", self.read([], panel=False))

    def test_only_the_last_messages_are_returned(self):
        data = self.read([line(str(i), f"m{i}", who="Bo", uid=BO) for i in range(1, 21)])
        self.assertEqual((data["count"], len(data["messages"]), data["messages"][-1]["text"]), (20, dc.HISTORY, "m20"))

    def test_off_the_chat_pages_nothing_is_read_and_no_box_is_focused(self):
        session = testbrowser.open_page(self, page(CHAT))
        for path in ("/", "/store", "/settings", "/app"):
            data = json.loads(session.evaluate(shadow(dc._READ_JS, path)))
            self.assertEqual((data["title"], data["count"], data["messages"]), ("", 0, []), path)
            self.assertEqual(session.evaluate(shadow(dc._FOCUS_JS, path)), "none", path)

    def test_the_message_box_is_focused_and_never_the_search_box(self):
        session = testbrowser.open_page(self, page(CHAT))
        self.assertEqual(session.evaluate(shadow(dc._FOCUS_JS, DM)), "ok")
        self.assertEqual(session.evaluate("document.activeElement.id"), "composer")
        self.assertEqual(testbrowser.open_page(self, '<div role="combobox" contenteditable="true" id="s"></div>').evaluate(
            shadow(dc._FOCUS_JS, DM)), "none")


@unittest.skipUnless(testbrowser.CHROME, "no Chromium found (set TETO_TEST_CHROME)")
class PingTests(unittest.TestCase):
    """Who pinged me: a @mention of my name, Discord's highlight, or a reply to one of my messages (never @everyone)."""

    def called(self, *lines, path=DM, **options):
        session = testbrowser.open_page(self, page([line("0", "hello", who="Bo", uid=BO), *lines], **options))
        return [m["called"] for m in json.loads(session.evaluate(shadow(dc._READ_JS, path)))["messages"]][1:]

    def test_a_mention_of_my_name_or_username_pings_me(self):
        self.assertEqual(self.called(line("1", "are you there?", mention="Dawid Display"),
                                     line("2", "hey", mention="dawid_user")), [True, True])  # fmt: skip

    def test_a_mention_of_tree_named_ear_does_not_ping_me_in_group(self):
        self.assertEqual(self.called(line("1", "yo tree", mention="tree named ear"),
                                     line("2", "yo bot", mention="(teto / miku / neru) v2")), [False, True])  # fmt: skip

    def test_discords_own_highlight_pings_me(self):
        self.assertEqual(self.called(line("1", "you got a role ping", mentioned=True)), [True])

    def test_everyone_and_here_do_not_ping_me(self):
        self.assertEqual(self.called(line("1", "@everyone party", mentioned=True), line("2", "@here look", mentioned=True)),
                         [False, False])  # fmt: skip

    def test_an_unpinged_reply_does_not_ping_me_unless_it_mentions_me(self):
        self.assertEqual(self.called(line("1", "yes", who="Cy", uid=CY, reply=("Dawid Display", ME)),
                                     line("2", "pinged", who="Cy", uid=CY, reply=("Dawid Display", ME), mentioned=True),
                                     line("3", "no", who="Cy", uid=CY, reply=("Bo", BO))), [False, True, False])  # fmt: skip

    def test_a_mention_of_somebody_else_is_not_a_ping(self):
        self.assertEqual(self.called(line("1", "hi", mention="Cy")), [False])

    def test_my_own_lines_are_never_called(self):
        self.assertEqual(self.called(line("1", "hi", who="Dawid Display", uid=ME, mention="Dawid Display")), [False])

    def test_my_own_message_can_call_teto_or_miku(self):
        lines = [
            line("1", "hey", who="tree named ear", uid=ME, mention="teto / miku v2"),
            line("2", "say something", who="tree named ear", uid=ME, mention="(teto / miku / neru) v2"),
        ]
        session = testbrowser.open_page(self, page(lines))
        messages = json.loads(session.evaluate(shadow(dc._READ_JS, DM)))["messages"]
        self.assertEqual([(m["called"], m["self_command"]) for m in messages], [(True, True), (True, True)])

    def test_my_own_reset_command_calls_teto_or_miku(self):
        lines = [
            line("1", "!reset", who="tree named ear", uid=ME),
            line("2", "/reset teto", who="tree named ear", uid=ME),
            line("3", "reset miku", who="tree named ear", uid=ME),
            line("4", "reset neru", who="tree named ear", uid=ME),
            line("5", "/reset", who="tree named ear", uid=ME, mention="(teto / miku / neru) v2"),
        ]
        session = testbrowser.open_page(self, page(lines))
        messages = json.loads(session.evaluate(shadow(dc._READ_JS, DM)))["messages"]
        self.assertEqual([(m["called"], m["self_command"]) for m in messages],
                         [(True, True), (True, True), (True, True), (True, True), (True, True)])

    def test_others_reset_command_in_group_is_called(self):
        lines = [
            line("1", "!reset", who="Bo", uid=BO),
            line("2", "reset teto", who="Bo", uid=BO),
        ]
        session = testbrowser.open_page(self, page(lines, path="/channels/333333333333333333/444444444444444444"))
        messages = json.loads(session.evaluate(shadow(dc._READ_JS, "/channels/333333333333333333/444444444444444444")))["messages"]
        self.assertEqual([m["called"] for m in messages], [True, True])

    def test_my_own_everyone_or_here_message_does_not_call_teto(self):
        lines = [line("1", "@everyone hey", who="tree named ear", uid=ME, mention="teto / miku v2"),
                 line("2", "@here hey", who="tree named ear", uid=ME, mention="teto / miku v2")]
        session = testbrowser.open_page(self, page(lines))
        messages = json.loads(session.evaluate(shadow(dc._READ_JS, DM)))["messages"]
        self.assertEqual([m["called"] for m in messages], [False, False])

    def test_a_plain_line_is_not_a_ping(self):
        self.assertEqual(self.called(line("1", "just talking")), [False])


@unittest.skipUnless(testbrowser.CHROME, "no Chromium found (set TETO_TEST_CHROME)")
class GroupDetectionTests(unittest.TestCase):
    def group(self, path=DM, lines=CHAT, **options):
        session = testbrowser.open_page(self, page(lines, **options))
        return json.loads(session.evaluate(shadow(dc._READ_JS, path)))["group"]

    def test_a_server_channel_is_a_group(self):
        self.assertTrue(self.group(path="/channels/333333333333333333/444444444444444444"))

    def test_a_dm_entry_with_many_members_is_a_group(self):
        self.assertTrue(self.group(entry="Valo peak imo<br>9 Members"))

    def test_a_one_to_one_dm_is_not(self):
        self.assertFalse(self.group())
        self.assertFalse(self.group(entry="Bo<br>Playing Valorant"))
        self.assertFalse(self.group(entry="Bo<br>2 Members"))  # (two people: you and one friend)

    def test_a_dm_where_two_other_people_wrote_is_a_group(self):
        lines = [line("1", "a", who="Bo", uid=BO), line("2", "b", who="Cy", uid=CY)]
        self.assertTrue(self.group(lines=lines))


@unittest.skipUnless(testbrowser.CHROME, "no Chromium found (set TETO_TEST_CHROME)")
class ProbeTests(unittest.TestCase):
    def test_the_probe_shows_structure_without_the_words_or_ids(self):
        session = testbrowser.open_page(self, page([*CHAT, line("5", "ping please", mention="Dawid Display", mentioned=True)]))
        data = json.loads(session.evaluate(discord_probe.JS % json.dumps(list(discord_probe.SELECTORS))))
        self.assertEqual(data["counts"]['li[id^="chat-messages-"]'], 5)
        self.assertTrue(data["panels"] and data["panels"][0]["avatars"][0]["idDigits"] == 18)
        self.assertEqual(data["boxes"][-1]["label"], "Message @aa")  # the first word only: the rest is a person's name
        self.assertTrue(any(row["mentionedInside"] for row in data["rows"]))
        data.pop("path")
        data.pop("titleTail")  # (the last 12 characters of the page title are kept on purpose: " - Discord")
        text = json.dumps(data)
        for word in ("hello", "Teto", "Bo", "Dawid", "dawid_user", "lol", ME, BO):
            self.assertNotIn(word, text)

    def test_the_probe_writes_its_file_and_reports_a_dead_browser(self):
        import tempfile
        from pathlib import Path

        class Fake:
            def active_tab(self):
                return {}

            def open(self, tab):
                class Session:
                    def __enter__(self):
                        return self

                    def __exit__(self, *args):
                        return False

                    def evaluate(self, js):
                        return json.dumps({"rows": [1, 2], "panels": [1], "boxes": [1]})

                return Session()

        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "logs" / "p.txt"
            with mock.patch.object(discord_probe.cdp, "Browser", return_value=Fake()):
                self.assertEqual(discord_probe._main([], out=out), 0)
            self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["rows"], [1, 2])
            with mock.patch.object(discord_probe.cdp, "Browser", side_effect=discord_probe.cdp.CDPError("down")):
                self.assertEqual(discord_probe._main([], out=out), 1)


class BrowserStartupTests(unittest.TestCase):
    def test_a_failed_browser_start_is_cached_for_the_rest_of_the_suite(self):
        previous = dict(testbrowser._state)
        testbrowser._state.clear()

        class ProbeSocket:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def bind(self, address):
                return None

            @staticmethod
            def getsockname():
                return "127.0.0.1", 12345

        class UnavailableBrowser:
            @staticmethod
            def is_up():
                return False

        try:
            with (
                mock.patch.object(testbrowser.socket, "socket", return_value=ProbeSocket()),
                mock.patch.object(testbrowser.subprocess, "Popen") as launch,
                mock.patch.object(testbrowser.tempfile, "mkdtemp", return_value="unused-test-profile"),
                mock.patch.object(testbrowser.shutil, "rmtree"),
                mock.patch.object(testbrowser.cdp, "Browser", return_value=UnavailableBrowser()),
                mock.patch.object(testbrowser.time, "monotonic", side_effect=(0, 16)),
                mock.patch.object(testbrowser.time, "sleep"),
            ):
                with self.assertRaisesRegex(unittest.SkipTest, "did not start"):
                    testbrowser.shared()
                with self.assertRaisesRegex(unittest.SkipTest, "did not start"):
                    testbrowser.shared()
                launch.assert_called_once()
        finally:
            testbrowser._state.clear()
            testbrowser._state.update(previous)


class FakePageTests(unittest.TestCase):
    def test_reading_and_sending_use_the_discord_scripts(self):
        seen = []

        def evaluate(js):
            seen.append(js)
            return json.dumps({"title": "@Bo", "count": 0, "messages": [], "group": False}) if js is dc._READ_JS else "ok"

        class Web:
            def __init__(self):
                self.steps = []

            def act(self, step, goal):
                self.steps.append((step, goal))
                return mock.Mock(ok=True, message="")

        web = Web()
        pg = dc.DiscordPage(web, evaluate)
        self.assertEqual(pg.read()["group"], False)
        pg.send("hi")
        self.assertIs(seen[1], dc._FOCUS_JS)
        self.assertEqual(web.steps, [("type hi", "chat with someone in Discord in the teto browser"),
                                     ("press enter", "chat with someone in Discord in the teto browser")])  # fmt: skip

    def test_a_group_run_answers_the_ping_and_asks_about_the_one_who_pinged(self):
        asked, typed, polls = [], [], [0]

        class Pg:
            APP = "Discord"

            def read(self):
                polls[0] += 1
                old = {"id": "d1", "dir": "in", "who": "Cy", "text": "hello all", "called": False}
                ping = {"id": "d2", "dir": "in", "who": "Bo", "text": "Dawid, are you around?", "called": True}
                return {"title": "#general", "count": 1, "group": True, "messages": [old] if polls[0] < 2 else [old, ping]}

            def send(self, text):
                typed.append(text)

            def wait_sent(self, text, known=None):
                return True

        clock = [0.0]
        gate = wa.WhatsAppGate(lambda: "discord.com", say=lambda _: None, host=dc.HOSTS)
        sent = wa.watch(Pg(), gate, lambda messages: asked.append(messages[-1]["content"]) or "yes @Bo, here",
                        lambda *a: wa.auto_approve(*a, say=lambda _: None), minutes=0.2, skip_existing=True,
                        intro="Hi! I'm Teto", system=dc.SYSTEM, say=lambda _: None, clock=lambda: clock[0],
                        sleep=lambda s: clock.__setitem__(0, clock[0] + s))  # fmt: skip
        self.assertEqual((sent, typed), (2, ["Hi! I'm Teto - by teto", "yes Bo, here - by teto"]))  # hello in group too, and no @ typed
        self.assertIn("from Bo, who pinged you: Dawid, are you around?", asked[0])
        self.assertIn("Discord", asked[0] + dc.SYSTEM)

    def test_discord_reset_command_resets_history_and_replies_without_calling_model(self):
        asked, typed, polls = [], [], [0]

        class Pg:
            APP = "Discord"

            def read(self):
                polls[0] += 1
                old = {"id": "d1", "dir": "in", "who": "Cy", "text": "hello before reset", "called": False}
                reset = {"id": "d2", "dir": "out", "who": "Dawid", "text": "!reset", "called": True, "self_command": True}
                after = {"id": "d3", "dir": "in", "who": "Bo", "text": "after reset message", "called": True}
                if polls[0] == 1:
                    msgs = [old, reset]
                else:
                    msgs = [old, reset, after]
                return {"title": "#general", "count": len(msgs), "group": True, "messages": msgs}

            def send(self, text):
                typed.append(text)

            def wait_sent(self, text, known=None):
                return True

        clock = [0.0]
        gate = wa.WhatsAppGate(lambda: "discord.com", say=lambda _: None, host=dc.HOSTS)
        sent = wa.watch(Pg(), gate, lambda messages: asked.append(messages[-1]["content"]) or "reply to after",
                        lambda *a: wa.auto_approve(*a, say=lambda _: None), minutes=0.2, skip_existing=False,
                        intro="", system=dc.SYSTEM, say=lambda _: None, clock=lambda: clock[0],
                        sleep=lambda s: clock.__setitem__(0, clock[0] + s))
        # 1st send: reset confirmation (no model call); 2nd send: reply to "after reset message"
        self.assertEqual(sent, 2)
        self.assertEqual(typed[0], "Cleared Teto's chat history :) - by teto")
        self.assertEqual(typed[1], "reply to after - by teto")
        # Ensure the model only saw messages after reset, not "hello before reset"
        self.assertEqual(len(asked), 1)
        self.assertIn("after reset message", asked[0])
        self.assertNotIn("hello before reset", asked[0])

    def test_reset_current_keeps_neru_and_direct_self_dm_input_uses_neru(self):
        reset = {"id": "d1", "dir": "out", "who": "Dawid", "text": "/reset",
                 "called": True, "self_command": True, "self_input": False}
        after = {"id": "d2", "dir": "out", "who": "Dawid", "text": "debug this code",
                 "called": False, "self_command": False, "self_input": True}
        polls, typed, calls, clock = [0], [], [], [0.0]

        class Pg:
            APP = "Discord"

            def read(self):
                polls[0] += 1
                messages = [reset] if polls[0] <= 2 else [reset, after]
                return {"title": "@tree named ear", "count": len(messages), "group": False,
                        "self_dm": True, "messages": messages}

            def send(self, text):
                typed.append(text)

            def wait_sent(self, text, known=None):
                return True

        def model_chat(messages, **kwargs):
            calls.append((messages, kwargs))
            return "Neru debug reply"

        gate = wa.WhatsAppGate(lambda: "discord.com", say=lambda _: None, host=dc.HOSTS)
        sent = wa.watch(
            Pg(), gate, wa.teto_caller(model_chat, dc.NERU_STYLE),
            lambda *args: wa.auto_approve(*args, say=lambda _: None), minutes=0.2,
            skip_existing=False, intro="", signature=dc.NERU_STYLE.signature, me=dc.NERU_STYLE.me,
            system=dc.NERU_SYSTEM, base_system=dc.NERU_SYSTEM, say=lambda _: None, group=False,
            clock=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s),
        )
        self.assertEqual(sent, 2)
        self.assertEqual(typed, ["Cleared Neru's chat history :) - by neru", "Neru debug reply - by neru"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1]["model"], "neru")
        self.assertIn("Dawid: debug this code", calls[0][0][1]["content"])

    def test_discord_page_read_preserves_self_dm_flag(self):
        payload = json.dumps({
            "title": "@tree named ear",
            "count": 1,
            "group": False,
            "self_dm": True,
            "messages": [{"id": "d1", "dir": "out", "who": "Dawid", "text": "yo neru", "self_input": True}],
        })
        page_obj = dc.DiscordPage(web=None, evaluate=lambda _js: payload)
        state = page_obj.read()
        self.assertTrue(state.get("self_dm"))
        self.assertFalse(state.get("group"))


if __name__ == "__main__":
    unittest.main()
