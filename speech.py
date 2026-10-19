"""speech.py - Teto talks: her chat replies are read aloud, with her real voice when it is ready.

The Windows built-in voice (SAPI, System.Speech, a short hidden PowerShell process, no install) speaks the text. With a
source (kokoro_client.KokoroClient, the natural offline voice Kokoro) that one speaks the words instead, and when it
cannot (still loading, not installed, crashed) the Windows voice does. With a converter (rvc_client.RvcClient, her real
Teto voice via RVC) the speech is written to a wave file, converted into the Teto voice and then played; when the
converter cannot do it the unconverted voice is played instead. Every step is a process that can be killed, so she can
be stopped at any moment.

  speakable(text)    what is worth saying: no smileys, markdown, code or links, cut after a full sentence
  chat_body(line)    "Teto > hello" -> "hello"; None for any line that is not a chat answer
  Speaker            say(text) / stop() / speaking; emit("speech", {"event": "done"|"error"|"fallback", ...})
  python speech.py "Hello"   say something with the plain voice (to hear whether the voice works)

Honest limits: the Windows voice sounds like Windows, not like Teto; it speaks English well and other languages badly
(it only has the voices installed in Windows); the Teto voice keeps the wording and rhythm of the Windows voice; the
text goes to PowerShell Base64-encoded, so nothing in a reply can become a command.
"""
import base64
import os
import re
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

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


def script(text, *, voice="", rate=0, volume=100, wav=None):
    """The PowerShell program that speaks `text` (or, with `wav`, writes the speech into that wave file).
    The text only travels as Base64, never as code."""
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
    if wav:
        lines.append(f"  $s.SetOutputToWaveFile('{_quote(str(wav))}')")
    lines += [
        f"  $t = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String('{encoded}'))",
        "  $s.Speak($t)",
    ]
    if wav:
        lines.append("  $s.Dispose()")  # closes the file, so it is complete when this process ends
    lines += [
        "} catch {",
        "  [Console]::Error.WriteLine($_.Exception.Message)",
        "  exit 1",
        "}",
    ]
    return "\n".join(lines)


def _powershell(program):
    encoded = base64.b64encode(program.encode("utf-16-le")).decode("ascii")
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded]


def command(text, **options):
    """The argument list that starts PowerShell with the speaking program."""
    return _powershell(script(text, **options))


def play_script(path):
    """The PowerShell program that plays a (PCM) wave file to the end."""
    return "\n".join([
        "$ErrorActionPreference = 'Stop'",
        "try {",
        f"  $p = New-Object System.Media.SoundPlayer('{_quote(str(path))}')",
        "  $p.PlaySync()",
        "} catch {",
        "  [Console]::Error.WriteLine($_.Exception.Message)",
        "  exit 1",
        "}",
    ])


def play_command(path):
    """The argument list that starts PowerShell playing the wave file `path`."""
    return _powershell(play_script(path))


class _Job:
    """One sentence on its way to the speakers (only used with a converter)."""

    def __init__(self):
        self.cancelled = False
        self.proc = None


class Speaker:
    """Reads text aloud. say() returns at once; emit("speech", event) reports the end:
    {"event": "done"} or {"event": "error", "message": ...}. A speech that is stopped or replaced reports nothing.

    With a `converter` (rvc_client.RvcClient: convert(source, target) raising an exception when it cannot) the
    Windows voice is written to a wave file, converted into the Teto voice and then played. When the converter
    cannot do it (still loading, crashed) the plain voice is played instead and {"event": "fallback", "message": ...}
    is reported once per reason, so she is never silent because of the real voice. A `source` (a client with
    synthesize(text, target) raising an exception when it cannot) writes the wave file instead of the Windows voice;
    when it cannot, the Windows voice writes it and {"event": "fallback", "voice": "natural", "message": ...} is
    reported once per reason."""

    def __init__(self, emit, *, popen=subprocess.Popen, voice="Zira", rate=0, volume=100, converter=None,
                 source=None, work_dir=None):  # fmt: skip
        self._emit = emit
        self._popen = popen
        self.voice, self.rate, self.volume = voice, rate, volume
        self.converter = converter
        self.source = source  # kokoro_client.KokoroClient: speaks the words instead of the Windows voice, when it can
        self._work_dir = work_dir
        self._proc = None
        self._job = None
        self._count = 0
        self._told = set()
        self._lock = threading.Lock()

    @property
    def speaking(self):
        with self._lock:
            return (self._proc is not None and self._proc.poll() is None) or self._job is not None

    def say(self, text):
        """Start speaking (replacing what is being said). False when there is nothing to say or it cannot start."""
        spoken = speakable(text)
        if not spoken:
            return False
        self.stop()
        if self.converter is not None or self.source is not None:
            job = _Job()
            with self._lock:
                self._job = job
                self._count += 1
                number = self._count
            threading.Thread(target=self._pipeline, args=(job, spoken, number), daemon=True).start()
            return True
        argv = command(spoken, voice=self.voice, rate=self.rate, volume=self.volume)
        try:
            proc = self._start(argv)
        except OSError as exc:
            self._emit("speech", {"event": "error", "message": f"could not start the speech: {exc}"})
            return False
        with self._lock:
            self._proc = proc
        threading.Thread(target=self._watch, args=(proc,), daemon=True).start()
        return True

    def _start(self, argv):
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        return self._popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           creationflags=flags)  # fmt: skip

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

    # -- the Teto voice: Windows voice -> wave file -> converter -> player ---------------------------------
    def _run(self, job, argv):
        """Run one PowerShell step. (True, "") when it worked, else (False, its last line). False for a stopped job."""
        with self._lock:
            if job.cancelled:
                return False, "stopped"
            try:
                proc = self._start(argv)
            except OSError as exc:
                return False, f"could not start the speech: {exc}"
            job.proc = proc
        try:
            raw, _ = proc.communicate()
        except (OSError, ValueError):
            raw = b""
        with self._lock:
            job.proc = None
            if job.cancelled:
                return False, "stopped"
        if proc.returncode:
            text = (raw or b"").decode("utf-8", "replace").strip()
            return False, text.splitlines()[-1] if text else f"the speech process ended with code {proc.returncode}"
        return True, ""

    def _folder(self):
        if self._work_dir is not None:
            Path(self._work_dir).mkdir(parents=True, exist_ok=True)
            return Path(self._work_dir)
        return Path(tempfile.gettempdir())

    def _pipeline(self, job, spoken, number):
        base = self._folder() / f"teto_speech_{os.getpid()}_{number}"
        plain, teto = base.with_name(base.name + "_plain.wav"), base.with_name(base.name + "_teto.wav")
        try:
            problem = self._speak_through_converter(job, spoken, plain, teto)
        finally:
            for path in (plain, teto):
                try:
                    path.unlink()
                except OSError:
                    pass
        self._finish(job, problem)

    def _cancelled(self, job):
        with self._lock:
            return job.cancelled

    def _write_words(self, job, spoken, plain):
        """Write the spoken sentence into `plain`: Kokoro when it can, else the Windows voice (said once per reason).
        None when it is written, else the problem (text) that ended it."""
        source = self.source
        if source is not None:
            try:
                source.synthesize(spoken, plain)
                return None
            except Exception as exc:  # noqa: BLE001 - whatever goes wrong there, the Windows voice still speaks
                reason = "natural: " + (str(exc) or type(exc).__name__)
                if reason not in self._told:
                    self._told.add(reason)
                    self._emit("speech", {"event": "fallback", "voice": "natural", "message": reason[9:]})
                if self._cancelled(job):
                    return "stopped"
        ok, message = self._run(job, command(spoken, voice=self.voice, rate=self.rate, volume=self.volume,
                                             wav=str(plain)))  # fmt: skip
        return None if ok else message

    def _speak_through_converter(self, job, spoken, plain, teto):
        """The problem (text) that ended it early, else None."""
        problem = self._write_words(job, spoken, plain)
        if problem:
            return problem
        if self._cancelled(job):
            return "stopped"
        playing = plain
        if self.converter is not None:
            try:
                self.converter.convert(plain, teto)
                playing = teto
            except Exception as exc:  # noqa: BLE001 - whatever goes wrong there, the plain voice still speaks
                reason = str(exc) or type(exc).__name__
                if reason not in self._told:
                    self._told.add(reason)
                    self._emit("speech", {"event": "fallback", "message": reason})
        ok, message = self._run(job, play_command(playing))
        return None if ok else message

    def _finish(self, job, problem):
        with self._lock:
            current = self._job is job and not job.cancelled
            if current:
                self._job = None
        if not current:
            return
        if problem:
            self._emit("speech", {"event": "error", "message": problem})
        else:
            self._emit("speech", {"event": "done"})

    def stop(self):
        """Stop talking now. True if she was talking."""
        with self._lock:
            proc, self._proc = self._proc, None
            job, self._job = self._job, None
            if job is not None:
                job.cancelled = True
            pipeline_proc = job.proc if job is not None else None
        stopped = job is not None
        for target in (proc, pipeline_proc):
            if target is not None and target.poll() is None:
                target.kill()
                stopped = True
        return stopped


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
