"""voice_core.py - the parts of "hey Teto" voice control that need no microphone and no speech model.

Everything here is plain Python (no third-party packages), so it runs in the window's venv AND in the
separate voice venv, and the tests can run it with made-up text and synthetic sound.

  find_wake(text)      "Hey, Teto, open notepad" -> Wake(command="open notepad"); None when she was not called
  gate(text, ...)      keeps other people's talk from waking her: with a voice print (voice ID) only Dawid's voice
                       counts; without one, the older English-only guess (Vietnamese talk never wakes her)
  parse_answer / answer_gate   a bare "yes" / "no" (his voice only) answers her "Allow Teto to ...?" box
  voice ID             cosine / make_profile / load_profile / save_profile: Dawid's voice print (data/voice_id.json)
  is_stop(text)        "stop" / "cancel" / "never mind": ends what Teto is doing, without asking a model
  is_noise(text)       what a speech model invents out of silence ("Thank you.", "..."): ignored
  invented(text, s)    a line the speech model made up (too many words for the clip, one word looping): dropped
  WakeFlow             hear(text) -> events: wake, command, listening, timeout. "Hey Teto" alone opens a short
                       window (WAIT seconds) for the next sentence; "hey Teto open notepad" is one go
  Segmenter            cuts a stream of microphone samples into utterances (adaptive silence detection)
  encode / decode      the "@voice {json}" lines the worker prints and the window reads
  make_chime / wake_sound   the sound that answers "hey Teto" (a short two-note chime, or Dawid's own wav)
  voice_python(root)   where the voice venv's python lives (built by setup_voice.py)

Honest limit: the wake phrase is found in TEXT (the speech model's guess), so a mumbled "hey Teto" can be
missed or heard as "hey Tito"; the spellings below are the ones the model tends to produce.
"""
import array
import collections
import itertools
import json
import math
import os
import re
import time
import wave
from dataclasses import dataclass
from pathlib import Path

WAIT = 8.0  # seconds after a lone "hey Teto" in which the next sentence counts as the command

_HEY = r"(?:hey|hi|hello|okay|ok|yo)"  # no "hay"/"hei": "hay" and "hãy" are everyday Vietnamese words (Dawid 2026-10-20)
_FILLER = r"(?:(?:uh|um|er|so|well|and|then|oh)\W+){0,2}"
_NAME = r"(?:kasane\W*)?(?:teto|tetto|tetou|tetoo|tetu|tedo|teddo|tito|tato|theto|taito|taeto)"
_WAKE = re.compile(rf"^\W*{_FILLER}{_HEY}\W*{_NAME}(?![a-z])[\s,.:;!?-]*", re.IGNORECASE)
_WAKE_NAME_ONLY = re.compile(rf"^\W*{_FILLER}{_NAME}(?![a-z])[\s,.:;!?-]*", re.IGNORECASE)

_STOP_WORDS = {
    "stop", "stop it", "stop that", "stop now", "stop please", "stop everything", "cancel", "cancel that",
    "abort", "halt", "never mind", "nevermind", "forget it", "enough",
}  # fmt: skip
# What speech models print for silence or noise (they were trained on subtitles).
_NOISE = {
    "thank you", "thanks", "thanks for watching", "thank you for watching", "you", "bye", "bye bye", "okay",
    "ok", "uh", "um", "hmm", "mm", "mhm", "the end", "so", "yeah", "oh",
}  # fmt: skip


@dataclass(frozen=True)
class Wake:
    command: str  # what was said after "hey Teto" (may be empty)


def _words(text):
    return re.sub(r"[^a-z0-9' ]+", " ", text.lower()).split()


def find_wake(text, *, needs_hey=True):
    """Wake(command) when the sentence starts with "hey Teto" (or just "Teto" when needs_hey is off)."""
    found = _WAKE.match(text)
    if found is None and not needs_hey:
        found = _WAKE_NAME_ONLY.match(text)
    if found is None:
        return None
    return Wake(text[found.end():].strip())


# -- English only: Vietnamese talk must never wake her --------------------------------------------------------
# The speech model is told the language is English, so Vietnamese speech comes out as English-looking nonsense, and the
# "Hey Teto" in its prompt pulls that nonsense towards her name. Two checks stop that, only for sentences that look
# like a call (or that arrive while she waits for a command), so ordinary talk costs nothing extra:
#   1. language: the model's own language guess says Vietnamese (or a neighbour it mixes Vietnamese up with, such as
#      Thai or Chinese) and English is not a likely answer either;
#   2. confidence: a real "hey Teto" is decoded with confidence, Vietnamese forced into English is not.
NOT_ENGLISH = frozenset({"vi", "th", "zh", "yue", "km", "lo", "my"})
ENGLISH_MIN = 0.4  # English at least this likely: not dropped, whatever else is more likely
MIN_WAKE_LOGPROB = -0.9  # average log-probability of the words; below it a call is not trusted
# Live 2026-10-20 (logs/voice_gate.log): the language guess on a short clip is flat and unreliable (a real "Hey Teto"
# came out as en 0.17, ja 0.47, ko 0.28), and the model copies the "Hey Teto" of its own hint onto family talk. So a
# call must also be (a) short enough to be a call and (b) heard AGAIN when the model gets no hint.
CALL_BASE_SECONDS = 2.2  # the clip holds about 1.2 s of lead-in and trailing quiet around the words
CALL_SECONDS_PER_WORD = 0.7


def sounds_foreign(language_probs, *, english_min=ENGLISH_MIN):
    """True when the language guess is Vietnamese (or one of its look-alikes) and English is not a likely answer."""
    try:
        probs = {str(language): float(chance) for language, chance in language_probs}
    except (TypeError, ValueError):
        return False
    if not probs:
        return False
    best = max(probs, key=probs.get)
    return best in NOT_ENGLISH and probs.get("en", 0.0) < english_min


def fits_a_call(text, seconds):
    """False when the clip is much longer than the words in it could need (a long stretch of talk echoing the hint)."""
    if seconds is None:
        return True
    return seconds <= CALL_BASE_SECONDS + CALL_SECONDS_PER_WORD * len(_words(text))


def summary(language_probs, logprob, seconds=None):
    """A short line for the gate log: the likeliest language, English, how sure the words are, how long the clip was.
    No speech text."""
    try:
        probs = {str(language): float(chance) for language, chance in language_probs}
    except (TypeError, ValueError):
        probs = {}
    best = max(probs, key=probs.get) if probs else "?"
    sure = "?" if logprob is None else f"{logprob:.2f}"
    length = "" if seconds is None else f", {seconds:.1f} s long"
    return f"language {best} {probs.get(best, 0.0):.2f}, english {probs.get('en', 0.0):.2f}, confidence {sure}{length}"


def gate(text, language_probs, logprob, *, english_only=True, waiting=False, seconds=None, confirm=None,
         speaker=None):
    """(text to pass on, why it was dropped or "", detail for the log).

    Only sentences that look like a call, or that arrive while she waits for a command, are checked.
    speaker: a function returning (how much the voice matches Dawid's voice print, the match needed) or None; when
    it answers, it alone decides (Dawid 2026-10-24: "only my voice wakes her"; the language guess below could not tell
    his accented English from his family's Vietnamese). Without it, the English-only checks:
    language_probs is a function (called only when needed, guessing the language costs time) returning
    [(language, chance), ...]. logprob: how sure the model was. seconds: length of the clip. confirm: a function
    returning what the model hears in the same clip WITHOUT the "Hey Teto" hint.
    While she waits for a command, a "Hey Teto" that only the hint put in front of the command is taken off instead of
    dropping the command (bug of 2026-10-24: "she doesn't understand what I said").
    """
    if not text:
        return text, "", ""
    wake = find_wake(text, needs_hey=False) is not None
    if not (wake or waiting):
        return text, "", ""
    if speaker is not None:
        try:
            match = speaker()
        except Exception:  # noqa: BLE001 - voice ID failed on this clip: the checks below decide instead
            match = None
        if match is not None:
            score, needed = match
            length = "" if seconds is None else f", {seconds:.1f} s long"
            detail = f"voice {score:.2f} (needs {needed:.2f}){length}"
            if score < needed:
                return "", "not your voice", detail
            return text, "", detail
    if not english_only:
        return text, "", ""
    try:
        probs = list(language_probs())
    except Exception:  # noqa: BLE001 - no language guess: do not block her
        probs = []
    detail = summary(probs, logprob, seconds)
    if sounds_foreign(probs):
        return "", "sounds like Vietnamese, not English", detail
    if wake and logprob is not None and logprob < MIN_WAKE_LOGPROB:
        return "", "not sure what was said", detail
    if wake and not fits_a_call(text, seconds):
        return "", "too long for a call", detail
    if wake and confirm is not None:
        try:
            again = confirm()
        except Exception:  # noqa: BLE001 - no second listen: do not block her
            again = None
        if again is not None and find_wake(again, needs_hey=False) is None:
            if waiting and again.strip():
                return again.strip(), "", detail  # the hint echoed "Hey Teto" onto his command: keep what he said
            return "", "not heard again without the hint", detail
    return text, "", detail


# -- answering her question with the voice (Dawid 2026-10-26: "i'm tired of clicking yes, can i say yes instead?") ----
# Only while her "Allow Teto to ...?" box is open (the window tells the worker with "ask"/"unask"), only with voice ID
# (a bare "yes" has no "Hey Teto" to anchor it, so the voice is the only proof it was him), only a short sentence that
# is NOTHING but a yes or a no. "ok"/"okay"/"sure" are not yes: they are what he says to himself and what a speech
# model invents out of noise. A "no" always works; a "yes" to something that could send, delete or spend does not.
YES_PHRASES = frozenset({"yes", "yeah", "yep", "yup", "yes please", "yes do it", "do it", "go ahead", "allow", "allow it"})
NO_PHRASES = frozenset({"no", "nope", "nah", "no thanks", "no thank you", "dont", "don't", "do not", "dont do it",
                        "don't do it", "deny", "cancel", "stop", "never mind"})  # fmt: skip
ANSWER_MAX_SECONDS = 3.5  # the clip holds about 1.2 s of lead-in and trailing quiet around the word
_ANSWER_NAME = re.compile(r"\b(?:hey\s+)?(?:teto|tetto|tito|tedo)\b", re.IGNORECASE)
_RISKY = re.compile(
    r"\b(?:delet\w*|remov\w*|eras\w*|format\w*|send\w*|repl(?:y|ies)|post\w*|publish\w*|submit\w*|pay\w*|buy\w*|"
    r"purchas\w*|order\w*|checkout|transfer\w*|(?:un)?install\w*|password\w*|log\s?out|sign\s?(?:in|out)|shut\w*|"
    r"restart\w*)\b",
    re.IGNORECASE,
)  # fmt: skip


def parse_answer(text):
    """True for a bare yes, False for a bare no, None for anything else ("yes, and open notepad" is not an answer)."""
    words = " ".join(_words(_ANSWER_NAME.sub(" ", text)))
    if words in YES_PHRASES:
        return True
    if words in NO_PHRASES:
        return False
    return None


def risky_for_voice(description):
    """True when a yes to this question must be a click: it could send, delete, pay or install. Enter is allowed (Dawid
    2026-10-26: "enter allowed, rest needs my hand"): a search is typed and sent with Enter all day."""
    return _RISKY.search(str(description)) is not None


def answer_gate(text, speaker, seconds=None):
    """(True / False / None, why it was dropped or "", detail for the log). speaker() -> (match, needed) or None.
    Without a working voice ID nothing is accepted: the box then waits for a click, as before."""
    answer = parse_answer(text)
    if answer is None:
        return None, "not a yes or a no", ""
    if seconds is not None and seconds > ANSWER_MAX_SECONDS:
        return None, "too long for an answer", f"{seconds:.1f} s long"
    if speaker is None:
        return None, "voice ID is off", ""
    try:
        match = speaker()
    except Exception:  # noqa: BLE001 - no voice check, no answer
        match = None
    if match is None:
        return None, "voice could not be checked", ""
    score, needed = match
    detail = f"voice {score:.2f} (needs {needed:.2f})" + ("" if seconds is None else f", {seconds:.1f} s long")
    if score < needed:
        return None, "not your voice", detail
    return answer, "", detail


def is_stop(text):
    return " ".join(_words(text)) in _STOP_WORDS


def is_noise(text):
    words = _words(text)
    return not words or " ".join(words) in _NOISE


# -- lines the speech model made up (Dawid 2026-11-09; the checks come from Capri AI, MIT, github.com/1ly4s0/capri-ai) --
# On noise, a TV or a room full of talk, whisper sometimes writes text nobody said: more words than fit in the clip,
# one word over and over, or the same few words looping. Such a line is dropped before it can wake Teto or run.
MAX_WORDS_PER_SECOND = 6.5  # fast speech is 3-5 words a second; the clip also holds ~1.2 s of quiet around them
MAX_SAME_IN_A_ROW = 5
LOOP_MIN_WORDS = 6
LOOP_MAX_VARIETY = 0.3  # different words / all words: a loop of two or three words over and over


def invented(text, seconds=None):
    """Why the line looks made up by the speech model ("" when it looks real). Any alphabet counts as words."""
    words = re.findall(r"[\w']+", (text or "").lower())
    if not words:
        return ""
    if seconds is not None and len(words) / max(seconds, 0.3) > MAX_WORDS_PER_SECOND:
        return f"{len(words)} words in {seconds:.1f} s, more than anyone can say"
    run = longest = 1
    for first, second in itertools.pairwise(words):
        run = run + 1 if first == second else 1
        longest = max(longest, run)
    if longest >= MAX_SAME_IN_A_ROW:
        return f"one word {longest} times in a row"
    if len(words) >= LOOP_MIN_WORDS and len(set(words)) / len(words) < LOOP_MAX_VARIETY:
        return f"{len(set(words))} different words looping ({len(words)} words)"
    return ""


class WakeFlow:
    """The conversation with the microphone, one transcribed utterance at a time.

    hear() and tick() return a list of event dicts:
      {"event": "wake"}                         "hey Teto" was heard: play the sound
      {"event": "listening", "seconds": N}      a lone "hey Teto": the next sentence is the command
      {"event": "command", "text": "..."}       a command to run
      {"event": "timeout"}                      nobody said anything after "hey Teto"
      {"event": "ignored"}                      speech that was not meant for Teto (its words are NOT passed on)
    """

    def __init__(self, *, wait=WAIT, needs_hey=True, clock=time.monotonic):
        self.wait = wait
        self.needs_hey = needs_hey
        self._clock = clock
        self._until = None  # when the window for the command closes (None: not waiting)

    @property
    def waiting(self):
        return self._until is not None

    def hear(self, text, now=None):
        now = self._clock() if now is None else now
        events = self.tick(now)
        text = text.strip()
        if is_noise(text):
            return events
        wake = find_wake(text, needs_hey=self.needs_hey)
        if wake is not None:
            events.append({"event": "wake"})
            if wake.command and not is_noise(wake.command):
                self._until = None
                events.append({"event": "command", "text": wake.command})
            else:
                self._until = now + self.wait
                events.append({"event": "listening", "seconds": self.wait})
            return events
        if self._until is not None:
            self._until = None
            events.append({"event": "command", "text": text})
            return events
        events.append({"event": "ignored"})
        return events

    def tick(self, now=None):
        """Call often: closes the window for the command when nobody spoke."""
        now = self._clock() if now is None else now
        if self._until is not None and now > self._until:
            self._until = None
            return [{"event": "timeout"}]
        return []


# -- the lines the worker prints --------------------------------------------------------------------------------
PREFIX = "@voice "


def encode(event):
    return PREFIX + json.dumps(event, ensure_ascii=False)


def decode(line):
    """The event dict in a worker line, or None for any other line (library warnings and so on)."""
    line = line.strip()
    if not line.startswith(PREFIX):
        return None
    try:
        event = json.loads(line[len(PREFIX):])
    except ValueError:
        return None
    return event if isinstance(event, dict) and isinstance(event.get("event"), str) else None


# -- cutting the microphone stream into sentences -------------------------------------------------------------
def rms(samples):
    """Loudness of a block of 16-bit samples (array('h'))."""
    if not samples:
        return 0.0
    return math.sqrt(sum(s * s for s in samples) / len(samples))


class Segmenter:
    """Feed it blocks of microphone sound; it returns an utterance (16-bit mono bytes) when a sentence ended.

    The first `calibrate` seconds only measure the room. A sentence starts when the sound gets clearly louder
    than the room (3x the background level, never below min_level), and ends after `silence` seconds of quiet
    or at max_seconds. Sounds shorter than min_voice (a click, a cough) are dropped. A little sound from before
    the start is kept so no first syllable is lost. Sound that never stops (a fan switching on, music) is not a
    sentence: when it hits max_seconds it is thrown away and the room level is raised to match it.
    """

    def __init__(self, rate=16000, *, min_level=350.0, factor=3.0, silence=0.8, min_voice=0.3, max_seconds=15.0,
                 pre_roll=0.35, calibrate=0.5):  # fmt: skip
        self.rate = rate
        self.min_level = min_level
        self.factor = factor
        self.silence = silence
        self.min_voice = min_voice
        self.max_seconds = max_seconds
        self._pre = collections.deque()
        self._pre_seconds = 0.0
        self._pre_limit = pre_roll
        self.noise = 0.0  # running estimate of the room's background level
        self._calibrate = calibrate
        self._heard = 0.0  # seconds of sound seen so far (the calibration period counts)
        self._reset_sentence()

    def _reset_sentence(self):
        self._parts = None  # None: between sentences
        self._voiced = 0.0
        self._quiet = 0.0
        self._length = 0.0
        self._level_sum = 0.0  # sum of block levels while a sentence runs (to tell speech from endless noise)
        self._blocks = 0

    @property
    def threshold(self):
        return max(self.min_level, self.noise * self.factor)

    @property
    def speaking(self):
        return self._parts is not None

    def feed(self, block):
        """block: bytes of 16-bit little-endian mono samples. Returns the finished sentence or None."""
        samples = array.array("h")
        samples.frombytes(block)
        seconds = len(samples) / self.rate
        level = rms(samples)
        learning = self._heard < self._calibrate
        self._heard += seconds
        loud = level > self.threshold and not learning
        if self._parts is None:
            if not loud:
                weight = 0.3 if learning else 0.03
                self.noise = level if self.noise == 0.0 else (1 - weight) * self.noise + weight * level
                self._pre.append((block, seconds))
                self._pre_seconds += seconds
                while self._pre_seconds > self._pre_limit and self._pre:
                    self._pre_seconds -= self._pre.popleft()[1]
                return None
            self._parts = [part for part, _ in self._pre]
            self._length = self._pre_seconds
            self._pre.clear()
            self._pre_seconds = 0.0
        self._parts.append(block)
        self._length += seconds
        self._level_sum += level
        self._blocks += 1
        if loud:
            self._voiced += seconds
            self._quiet = 0.0
        else:
            self._quiet += seconds
        if self._quiet >= self.silence or self._length >= self.max_seconds:
            done = b"".join(self._parts) if self._voiced >= self.min_voice else None
            if self._quiet < self.silence:  # cut by the limit while still loud: endless noise, not a sentence
                self.noise = max(self.noise, self._level_sum / max(1, self._blocks))
                done = None
            self._reset_sentence()
            return done
        return None

    def reset(self):
        self._pre.clear()
        self._pre_seconds = 0.0
        self._reset_sentence()


# -- the sound that answers "hey Teto" -----------------------------------------------------------------------
def make_chime(path, *, rate=22050):
    """Write a short two-note chime (a quick rising "ding-ding") as a wav file."""
    notes = ((880.0, 0.09), (1320.0, 0.16))
    samples = array.array("h")
    for frequency, length in notes:
        count = int(rate * length)
        for i in range(count):
            fade = min(1.0, i / (0.01 * rate)) * (1.0 - i / count) ** 1.5  # soft start, ringing end
            wave_value = math.sin(2 * math.pi * frequency * i / rate) + 0.3 * math.sin(4 * math.pi * frequency * i / rate)
            samples.append(int(9000 * fade * wave_value))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(samples.tobytes())
    return path


def wake_sound(root):
    """The wav to play on "hey Teto": sounds/teto.wav if Dawid put one there, else a generated chime."""
    root = Path(root)
    own = root / "sounds" / "teto.wav"
    if own.is_file():
        return own
    chime = root / "logs" / "teto_chime.wav"  # logs/ is git-ignored: generated files stay out of commits
    if not chime.is_file():
        make_chime(chime)
    return chime


def voice_python(root):
    """The python of the voice venv (.venv_voice next to the project), whether or not it exists yet."""
    scripts = Path(root) / ".venv_voice"
    return scripts / ("Scripts" if os.name == "nt" else "bin") / ("python.exe" if os.name == "nt" else "python")


# -- voice ID: only Dawid's voice wakes her (2026-10-24) ------------------------------------------------------------
# A speaker model (voice_worker.load_speaker, sherpa-onnx) turns a clip into a list of numbers that describe the VOICE,
# not the words or the language. His voice print is the average of his samples (setup_voice_id.py records them);
# a clip whose numbers point the same way (cosine) is his. No recording is kept, only the numbers.
ENROLL_PHRASES = (
    "Hey Teto", "Hey Teto, open notepad", "Hey Teto, what time is it?", "Hey Teto",
    "Hey Teto, search YouTube for lo-fi", "Stop", "Hey Teto, open Spotify", "Hey Teto, how are you?",
    "Hey Teto, close it", "Hey Teto", "Hey Teto, play some music", "Hey Teto, what's the weather?",
    "Hey Teto, open the browser", "Hey Teto", "Hey Teto, remember that I like techno",
)  # fmt: skip
VOICE_MIN_FLOOR = 0.25  # the match needed is never set lower than this (anyone would pass)
VOICE_MIN_CEILING = 0.55  # nor higher than this (he would not pass on a noisy day)
VOICE_MIN_MARGIN = 0.15  # below his own worst sample: a quieter room or another distance must still pass


def _unit(vector):
    length = math.sqrt(sum(value * value for value in vector))
    return [value / length for value in vector] if length else list(vector)


def cosine(first, second):
    """How much two voice descriptions point the same way: 1 = the same, about 0 = unrelated."""
    if not first or not second or len(first) != len(second):
        return 0.0
    return sum(a * b for a, b in zip(_unit(first), _unit(second), strict=True))


def make_profile(vectors):
    """(his voice print: the normalised average of the samples, each sample against the average of the OTHERS)."""
    units = [_unit(vector) for vector in vectors]
    if len(units) < 2:
        raise ValueError("at least two samples are needed for a voice print")
    size = len(units[0])
    if any(len(vector) != size for vector in units):
        raise ValueError("the samples do not have the same length")
    total = [sum(column) for column in zip(*units, strict=True)]
    scores = [cosine(vector, [t - v for t, v in zip(total, vector, strict=True)]) for vector in units]
    return _unit(total), scores


def pick_minimum(scores):
    """The match a clip needs: a margin below his own worst sample, kept between VOICE_MIN_FLOOR and _CEILING."""
    if not scores:
        return VOICE_MIN_CEILING
    return round(min(VOICE_MIN_CEILING, max(VOICE_MIN_FLOOR, min(scores) - VOICE_MIN_MARGIN)), 3)


def save_profile(path, vectors, *, model="", now=None):
    """Write the voice print (numbers only, never sound). Returns the profile dict."""
    vector, scores = make_profile(vectors)
    profile = {
        "kind": "teto-voice-id", "version": 1, "model": model, "samples": len(vectors),
        "made": now or time.strftime("%Y-%m-%d %H:%M:%S"), "self_scores": [round(s, 3) for s in scores],
        "minimum": pick_minimum(scores), "vector": [round(v, 6) for v in vector],
    }  # fmt: skip
    _write_profile(path, profile)  # a new voice print starts with no "not me" voices
    return profile


def _write_profile(path, profile):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(profile), encoding="utf-8")
    os.replace(temporary, path)


def load_profile(path):
    """The voice print, or None when there is none (or it is not one)."""
    try:
        profile = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(profile, dict) or profile.get("kind") != "teto-voice-id":
        return None
    vector = profile.get("vector")
    if not isinstance(vector, list) or len(vector) < 16 or not all(isinstance(v, (int, float)) for v in vector):
        return None
    try:
        profile["minimum"] = float(profile.get("minimum", VOICE_MIN_CEILING))
    except (TypeError, ValueError):
        profile["minimum"] = VOICE_MIN_CEILING
    others = profile.get("others")
    profile["others"] = [other for other in (others if isinstance(others, list) else [])
                         if isinstance(other, list) and len(other) == len(vector)
                         and all(isinstance(v, (int, float)) for v in other)]  # fmt: skip
    return profile


# -- "That wasn't me" (Dawid 2026-11-07: "sometimes my family still trigger the voice cmd") ----------------------
# One voice print and one number cannot always tell family members apart: their voices are close to his. So when a
# call that was not him gets through, the window's "Not my voice" button stores the voice description of that call
# (numbers only, never sound) next to his voice print. From then on a clip must match HIM better than any stored
# "not me" voice, by NOT_ME_MARGIN, as well as reach his own minimum. Teaching his voice again starts a new list.
NOT_ME_MARGIN = 0.05
NOT_ME_KEEP = 24  # the newest ones; older ones fall off


def needed_match(clip, minimum, others):
    """(the match a clip needs, its match with the closest "not me" voice or None when there are none)."""
    if not others:
        return minimum, None
    closest = max(cosine(clip, other) for other in others)
    return round(max(minimum, closest + NOT_ME_MARGIN), 3), closest


def add_not_me(path, clips, *, keep=NOT_ME_KEEP):
    """Store voice descriptions that are NOT Dawid in his profile; returns the profile. ValueError without one."""
    profile = load_profile(path)
    if profile is None:
        raise ValueError("there is no voice print yet (Jobs > Teach Teto your voice)")
    size = len(profile["vector"])
    others = profile["others"] + [[round(v, 6) for v in _unit(clip)] for clip in clips if clip and len(clip) == size]
    profile["others"] = others[-keep:]
    _write_profile(path, profile)
    return profile
