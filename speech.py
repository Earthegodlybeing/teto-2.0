"""speech.py - Teto talks: her chat replies are read aloud with the voice that comes with Windows (SAPI).

Plain voice for now (no install, no download): a short PowerShell process speaks the text through
System.Speech, so it can be stopped at any moment by killing it. Her real Teto voice (RVC) comes later and
would replace Speaker.say only.

  speakable(text)    what is worth saying: no smileys, markdown, code or links, cut after a full sentence
  chat_body(line)    "Teto > hello" -> "hello"; None for any line that is not a chat answer
  Speaker            say(text) / stop() / speaking; emit("speech", {"event": "done"|"error", ...}) when it ended
  python speech.py "Hello"   say something (to hear whether the voice works)

Honest limits: it sounds like Windows' built-in voice, not like Teto; it speaks English well and other
languages badly (it only has the voices installed in Windows); the text goes to PowerShell Base64-encoded, so
nothing in a reply can become a command.
"""
import base64
import re
import subprocess
import sys
import threading

MAX_CHARS = 700  # about a minute of speech; a longer reply is cut after its last full sentence
CHAT_NAMES = {"teto", "miku", "neru"}

_FENCE = re.compile(r"```.*?(```|$)", re.DOTALL)
_URL = re.compile(r"https?://\S+|www\.\S+")
_SMILEY = re.compile(r"(?<![\w/])[:;=][-']?[)(DPpOo|]+(?!\w)|(?<!\w)[xX][Dd](?!\w)|<3")
_PICTURES = re.compile("[\U0001f000-\U0001ffff☀-➿⬀-⯿️‍]")
_MARKUP = re.compile(r"[*`~|^\\]+")
_BULLET = re.compile(r"^\s*(?:#+|[-+>]|\d+[.)])\s+", re.MULTILINE)


def speakable(text, limit=MAX_CHARS):
    """The part of a reply worth reading aloud ("" when nothing is)."""
    text = _FENCE.sub(" There is some code in the chat. ", text)
    text = _URL.sub(" a link ", text)
    text = _PICTURES.sub("", _SMILEY.sub("", text))
    text = _BULLET.sub("", text)
    text = _MARKUP.sub("", text).replace("_", " ")
    lines = []
    for line in text.splitlines():
        line = " ".join(line.split())
        if line:
            lines.append(line if line[-1] in ".!?:;," else line + ".")
    text = " ".join(lines)
    if not re.search(r"\w", text):
        return ""
    if len(text) > limit:
        cut = text[:limit]
        end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
        text = cut[: end + 1] if end > limit // 3 else cut[: cut.rfind(" ")].rstrip(" ,;:") + "."
    return text


def chat_body(line):
    """The words of a chat answer line ("Teto > hi" -> "hi"), None for notes, errors, job lines and the like."""
    head, arrow, body = line.partition(">")
    if arrow and head.strip().lower() in CHAT_NAMES and body.strip():
        return body.strip()
    return None


def _quote(word):
    return word.replace("'", "''")


def script(text, *, voice="", rate=0, volume=100):
    """The PowerShell program that speaks `text`. The text only travels as Base64, never as code."""
    voice = re.sub(r"[^A-Za-z0-9 .-]", "", voice)  # a voice name is a word to look for, nothing else
    encoded = base64.b64encode(text.encode("utf-8")).decode("ascii")
    lines = [
        "$ErrorActionPreference = 'Stop'",
        "try {",
        "  Add-Type -AssemblyName System.Speech",
        "  $s = New-Object System.Speech.Synthesis.SpeechSynthesizer",
        f"  $s.Rate = {max(-10, min(10, int(rate)))}",
        f"  $s.Volume = {max(0, min(100, int(volume)))}",
    ]
    if voice:
        lines += [
            "  try {",
            ("    $v = $s.GetInstalledVoices() | Where-Object { $_.Enabled -and "
             f"$_.VoiceInfo.Name -like '*{_quote(voice)}*' }} | Select-Object -First 1"),
            "    if ($v) { $s.SelectVoice($v.VoiceInfo.Name) }",
            "  } catch { }",
        ]
    lines += [
        f"  $t = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String('{encoded}'))",
        "  $s.Speak($t)",
        "} catch {",
        "  [Console]::Error.WriteLine($_.Exception.Message)",
        "  exit 1",
        "}",
    ]
    return "\n".join(lines)


def command(text, **options):
    """The argument list that starts PowerShell with the speaking program."""
    program = base64.b64encode(script(text, **options).encode("utf-16-le")).decode("ascii")
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", program]


class Speaker:
    """Reads text aloud. say() returns at once; emit("speech", event) reports the end:
    {"event": "done"} or {"event": "error", "message": ...}. A speech that is stopped or replaced reports nothing."""

    def __init__(self, emit, *, popen=subprocess.Popen, voice="Zira", rate=0, volume=100):
        self._emit = emit
        self._popen = popen
        self.voice, self.rate, self.volume = voice, rate, volume
        self._proc = None
        self._lock = threading.Lock()

    @property
    def speaking(self):
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def say(self, text):
        """Start speaking (replacing what is being said). False when there is nothing to say or it cannot start."""
        spoken = speakable(text)
        if not spoken:
            return False
        self.stop()
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        argv = command(spoken, voice=self.voice, rate=self.rate, volume=self.volume)
        try:
            proc = self._popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               creationflags=flags)  # fmt: skip
        except OSError as exc:
            self._emit("speech", {"event": "error", "message": f"could not start the speech: {exc}"})
            return False
        with self._lock:
            self._proc = proc
        threading.Thread(target=self._watch, args=(proc,), daemon=True).start()
        return True

    def _watch(self, proc):
        output = ""
        try:
            raw, _ = proc.communicate()
            output = (raw or b"").decode("utf-8", "replace").strip()
        except (OSError, ValueError):
            pass
        with self._lock:
            current = self._proc is proc
            if current:
                self._proc = None
        if not current:
            return
        if proc.returncode:
            self._emit("speech", {"event": "error", "message": output.splitlines()[-1] if output else
                                  f"the speech process ended with code {proc.returncode}"})  # fmt: skip
        else:
            self._emit("speech", {"event": "done"})

    def stop(self):
        """Stop talking now. True if she was talking."""
        with self._lock:
            proc, self._proc = self._proc, None
        if proc is not None and proc.poll() is None:
            proc.kill()
            return True
        return False


def _main(argv):
    text = " ".join(argv) or "Hi! I'm Teto. This is my plain computer voice for now."
    done = threading.Event()
    speaker = Speaker(lambda kind, event: (print(event), done.set()))
    if not speaker.say(text):
        print("nothing to say")
        return 1
    done.wait(120)
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
