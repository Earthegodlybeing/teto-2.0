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
import queue
import re
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

MAX_CHARS = 700  # about a minute of speech; a longer reply is cut after its last full sentence
FIRST_PIECE = 50  # characters: the first piece is short, so the first words come quickly (measured 2026-10-20 on
# Dawid's PC: the emotional voice needs ~1.3 s for 9 characters, ~2.5 s for 40, ~4.4 s for 95; Kokoro 0.4/0.7/1.7 s;
# RVC ~0.7-1.2 s per piece; starting the player ~0.5 s)
PIECE = 260  # characters: the most for a later piece. Each later piece may be twice as long as the one before, so it
# is written and converted while the one before it plays (the emotional voice writes ~1.4x faster than she talks)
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


def pieces(text, first=FIRST_PIECE, size=PIECE):
    """The text in pieces that end after a full sentence: the first at most `first` characters, each later one at
    most twice the one before (never more than `size`), so the next piece is ready before the current one ends. A
    first sentence much longer than `first` is cut after a comma, so even a long opening starts quickly. A short text
    is one piece."""
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", " ".join(text.split())) if s]
    if sentences and len(sentences[0]) > 2 * first:
        cut = sentences[0].rfind(", ", 0, int(first * 1.5))
        if cut > first // 3:
            sentences[0:1] = [sentences[0][: cut + 1], sentences[0][cut + 2 :]]
    out, current, limit = [], "", first
    for sentence in sentences:
        if current and len(current) + 1 + len(sentence) > limit:
            out.append(current)
            current = sentence
            limit = min(size, max(limit * 2, len(out[-1]) * 2))
        else:
            current = f"{current} {sentence}".strip()
    if current:
        out.append(current)
    return out


class _Job:
    """One reply on its way to the speakers (only used with a converter or a source)."""

    def __init__(self):
        self.cancelled = False
        self.procs = set()  # the PowerShell steps running for it (writing a piece, playing a piece)

    @property
    def proc(self):  # one of them (kept for the callers that only need to know whether one runs)
        return next(iter(self.procs), None)


class Speaker:
    """Reads text aloud. say() returns at once; emit("speech", event) reports the end:
    {"event": "done"} or {"event": "error", "message": ...}. A speech that is stopped or replaced reports nothing.

    With a `converter` (rvc_client.RvcClient: convert(source, target) raising an exception when it cannot) the
    Windows voice is written to a wave file, converted into the Teto voice and then played. When the converter
    cannot do it (still loading, crashed) the plain voice is played instead and {"event": "fallback", "message": ...}
    is reported once per reason, so she is never silent because of the real voice. A `source` (a client with
    synthesize(text, target) raising an exception when it cannot), or a list of them tried in order (the emotional
    voice, then the natural one), writes the wave file instead of the Windows voice; when none can, the Windows voice
    writes it and {"event": "fallback", "voice": <the source's LABEL, "natural" if it has none>, "message": ...} is
    reported once per reason and source.

    A long reply is spoken in pieces (pieces()): the next piece is written and converted while one plays, so the first
    words come after one short piece, not after the whole reply."""

    def __init__(self, emit, *, popen=subprocess.Popen, voice="Zira", rate=0, volume=100, converter=None,
                 source=None, work_dir=None):  # fmt: skip
        self._emit = emit
        self._popen = popen
        self.voice, self.rate, self.volume = voice, rate, volume
        self.converter = converter
        # kokoro_client.KokoroClient (or a list, first choice first): speaks the words instead of the Windows voice
        self.sources = [s for s in (source if isinstance(source, (list, tuple)) else [source]) if s is not None]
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
        if self.converter is not None or self.sources:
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
    @property
    def source(self):
        """The first choice of the voices that write the words (None: the Windows voice)."""
        return self.sources[0] if self.sources else None

    @source.setter
    def source(self, value):  # one voice (or None) instead of the whole list
        self.sources = [] if value is None else [value]

    def _run(self, job, argv):
        """Run one PowerShell step. (True, "") when it worked, else (False, its last line). False for a stopped job."""
        with self._lock:
            if job.cancelled:
                return False, "stopped"
            try:
                proc = self._start(argv)
            except OSError as exc:
                return False, f"could not start the speech: {exc}"
            job.procs.add(proc)
        try:
            raw, _ = proc.communicate()
        except (OSError, ValueError):
            raw = b""
        with self._lock:
            job.procs.discard(proc)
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
        """Write + convert the pieces one after the other in a helper thread while this one plays them in order."""
        base = self._folder() / f"teto_speech_{os.getpid()}_{number}"
        parts = pieces(spoken)
        made = queue.Queue()
        halt = threading.Event()  # the player failed: the helper stops making pieces
        files = []

        def make():
            try:
                for index, part in enumerate(parts):
                    if halt.is_set() or self._cancelled(job):
                        break
                    plain = base.with_name(f"{base.name}_{index}_plain.wav")
                    teto = base.with_name(f"{base.name}_{index}_teto.wav")
                    files.extend((plain, teto))
                    problem, playing = self._make_piece(job, part, plain, teto)
                    made.put((problem, playing))
                    if problem:
                        return
            except Exception as exc:  # noqa: BLE001 - the player must never wait for a piece that will not come
                made.put((f"{type(exc).__name__}: {exc}", None))
                return
            made.put(None)

        helper = threading.Thread(target=make, daemon=True)
        helper.start()
        problem = None
        try:
            while True:
                item = made.get()
                if item is None:
                    break
                problem, playing = item
                if problem:
                    break
                ok, message = self._run(job, play_command(playing))
                if not ok:
                    problem = message
                    break
        finally:
            halt.set()
            helper.join(30)
            for path in files:
                try:
                    path.unlink()
                except OSError:
                    pass
        self._finish(job, problem)

    def _cancelled(self, job):
        with self._lock:
            return job.cancelled

    def _write_words(self, job, spoken, plain):
        """Write the spoken words into `plain`: the first source that can (the emotional voice, then Kokoro), else the
        Windows voice (each failure said once per reason). None when it is written, else the problem that ended it."""
        for source in self.sources:
            try:
                source.synthesize(spoken, plain)
                return None
            except Exception as exc:  # noqa: BLE001 - whatever goes wrong there, the next voice still speaks
                label = getattr(source, "LABEL", "natural")
                message = str(exc) or type(exc).__name__
                if (label, message) not in self._told:
                    self._told.add((label, message))
                    self._emit("speech", {"event": "fallback", "voice": label, "message": message})
                if self._cancelled(job):
                    return "stopped"
        ok, message = self._run(job, command(spoken, voice=self.voice, rate=self.rate, volume=self.volume,
                                             wav=str(plain)))  # fmt: skip
        return None if ok else message

    def _make_piece(self, job, spoken, plain, teto):
        """Write one piece and convert it -> (problem or None, the file to play)."""
        problem = self._write_words(job, spoken, plain)
        if problem:
            return problem, None
        if self._cancelled(job):
            return "stopped", None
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
        return None, playing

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
            pipeline_procs = list(job.procs) if job is not None else []
        stopped = job is not None
        for target in (proc, *pipeline_procs):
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
