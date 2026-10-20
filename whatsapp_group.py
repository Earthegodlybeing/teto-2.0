"""whatsapp_group.py - Teto in a WhatsApp GROUP: she answers only when she is called.

    python whatsapp_group.py                  watch the open group for WATCH_MINUTES, answer only when called
    python whatsapp_group.py --ask            show every draft and wait for y / n / edit / quit
    python whatsapp_group.py --once           answer the newest call once, then stop
    python whatsapp_group.py --minutes 60     watch longer
    python whatsapp_group.py --no-signature   do not end messages with " - by teto"
    python whatsapp_group.py --no-intro       do not start with "Hi! I'm Teto, nice to meet you :)"

It is the WhatsApp chat (whatsapp_chat.py: read it first) with one more rule: in a group most messages are not for
her, so a new message is only answered when
  - it contains the word "Teto" (a whole word, any case; "@Teto" counts; "tetris" and "tetoo" do not), or
  - it is a reply (a quote) to one of her own messages (the quote starts with "You": she writes from Dawid's account).
Everything else is never drafted, never sent. Everything that protects the normal WhatsApp job stays: the open chat is
the only chat, messages from before she started are not answered, no links or long numbers, 20 s between sends, no
reply cap (the watch time ends the run), the gate only says yes on web.whatsapp.com. She never asks a question back in
a group and keeps it to one or two short sentences.

Set-up (you, once): open web.whatsapp.com in the Teto browser, open the GROUP and leave it in front. Tell the group
who she is first: a bot that answers a group can annoy people who did not ask for it.
Honest limit: the "this is a reply to Teto" check reads WhatsApp Web's quote box (data-testid="quoted-message"), which
was NOT seen live on a real group yet; if it does not work, calling her by name still does.
"""
import re
import sys

import whatsapp_chat as wa

HOST = wa.HOST
APP = "WhatsApp Web"

_CALLED = re.compile(r"(?<![\w])@?teto(?![\w])", re.IGNORECASE)


def is_called(text):
    """True when the text contains the word "Teto" (whole word, any case, also "@Teto")."""
    return bool(_CALLED.search(str(text)))


def for_teto(message):
    """True when an incoming message is meant for her: she is named in it, or it replies to one of her messages."""
    if message.get("dir") != "in":
        return False
    return is_called(message.get("text", "")) or bool(message.get("reply_to_us"))


def focus(new_messages):
    """The newest of the new messages that is meant for her, or None (nothing is drafted then)."""
    for message in reversed(list(new_messages)):
        if for_teto(message):
            return message
    return None


SYSTEM = (
    wa.SYSTEM.replace(
        "Right now you are chatting on WhatsApp with one of his friends.",
        "Right now you are in a WhatsApp GROUP chat with several of his friends and someone has just called you.",
    )
    .replace(
        "Write ONE WhatsApp reply the way a real person texts: match their energy (a short message gets a short reply, "
        "a real question or story gets a fuller one), 1-4 sentences, never over 80 words,",
        "Write ONE WhatsApp reply the way a real person texts in a group: answer the person who called you (their name "
        "is in front of their line), react to exactly what they said, 1-2 short sentences, never over 40 words, never a "
        "question to the whole group,",
    )
)

# The same page reader as the normal chat, plus one flag per message: is it a reply to one of ours? WhatsApp Web shows
# the quoted message inside the bubble; its first line is the author ("You" for us).
_GROUP_JS = wa._CHAT_JS.replace(
    "return {id: id, dir: outgoing ? 'out' : 'in', who: who, text: text};",
    "const quote = n.querySelector('[data-testid=\"quoted-message\"]');\n"
    "    const replyToUs = !!quote && /^you\\b/i.test((quote.innerText || '').trim());\n"
    "    return {id: id, dir: outgoing ? 'out' : 'in', who: who, text: text, reply_to_us: replyToUs};",
)


class WhatsAppGroupPage(wa.WhatsAppPage):
    """The open WhatsApp group: the normal reader with the reply-to-us flag."""

    APP = APP
    READ_JS = _GROUP_JS


def _main(argv):
    return wa.run(argv, host=HOST, page_class=WhatsAppGroupPage, app="WhatsApp", log_name="whatsapp_group",
                  system=SYSTEM, focus=focus, ask_questions=False)  # fmt: skip


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
