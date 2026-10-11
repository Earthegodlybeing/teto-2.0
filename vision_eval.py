"""vision_eval.py - measures how well a vision model picks numbered overlay elements.

Why: the control layer's last-resort tier shows a vision model a screenshot with numbered
boxes and asks "which number is X?". Measure that on your own screen before trusting it.

    python vision_eval.py record youtube --delay 5   # save one screen (png + elements)
    python vision_eval.py show youtube               # write youtube.overlay.png to look at
    python vision_eval.py run --model teto           # score a model on every saved screen
    python vision_eval.py run --model miku
    python vision_eval.py run --model miku --mode text   # element list only, no image
    python vision_eval.py run --model none --mode match  # no AI: matching.py alone (baseline)
    python vision_eval.py report                     # compare all saved runs

Screens live in snapshots/ (git-ignored: they contain whatever was on your screen).

Test cases come from three places:
  named     - the elements UI Automation named; the model must find the box with that label
  negative  - one request per screen for something that is NOT there; the right answer is 0
  manual    - optional snapshots/<name>.cases.json:
              [{"query": "the search box", "expect": 12}, {"query": "...", "expect": [3, 4]}]
              Use this for icons without names, which is what the vision tier is really for.
"""
import argparse
import json
import random
import re
import statistics
import sys
import time
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from PIL import Image

import llm
import matching
import picker
import screen
from picker import CHOICE_SCHEMA, describe_elements, parse_choice

SNAP_DIR = Path("snapshots")
RESULT_DIR = SNAP_DIR / "results"
MAX_CONSECUTIVE_ERRORS = 3
NEGATIVE_QUERY = 'the element labelled "Zebra Quarterly Finance Report"'
SYSTEM = (
    "You are looking at a screenshot. Every clickable element has a coloured box with a "
    "number in its top-left corner. Answer with JSON only: the number of the box that "
    'matches the request, for example {"id": 12}. If no box matches, answer {"id": 0}. '
    "Never guess a number you cannot see."
)
MODES = ("image", "text", "both", "match")
_NAME = re.compile(r"[A-Za-z0-9_-]{1,40}")


@dataclass
class Loaded:
    name: str
    image: Image.Image
    elements: list
    meta: dict


@dataclass(frozen=True)
class Case:
    snapshot: str
    query: str
    expect: tuple  # acceptable element numbers; (0,) means "nothing matches"
    source: str  # named, negative or manual


def _check_name(name):
    if not _NAME.fullmatch(name):
        raise ValueError(f"bad name {name!r}: use letters, digits, _ and - (max 40)")
    return name


# ---------------------------------------------------------------- saving and loading


def save_snapshot(name, snap, *, foreground="", directory=SNAP_DIR):
    _check_name(name)
    directory.mkdir(parents=True, exist_ok=True)
    snap.image.save(directory / f"{name}.png")
    meta = {
        "name": name,
        "created": datetime.now(UTC).isoformat(timespec="seconds"),
        "size": list(snap.size),
        "foreground": foreground,
        "truncated": snap.truncated,
        "elements": [
            {"id": e.id, "name": e.name, "kind": e.kind, "rect": list(e.rect)}
            for e in snap.elements
        ],
    }
    text = json.dumps(meta, indent=1, ensure_ascii=False)
    (directory / f"{name}.json").write_text(text, encoding="utf-8")


def load_snapshot(name, directory=SNAP_DIR):
    _check_name(name)
    meta = json.loads((directory / f"{name}.json").read_text(encoding="utf-8"))
    with Image.open(directory / f"{name}.png") as opened:
        image = opened.convert("RGB")
    elements = [
        screen.Element(e["id"], e["name"], e["kind"], tuple(e["rect"]))
        for e in meta["elements"]
    ]
    return Loaded(name, image, elements, meta)


def list_snapshots(directory=SNAP_DIR):
    if not directory.is_dir():
        return []
    return sorted(
        path.stem
        for path in directory.glob("*.json")
        if not path.name.endswith(".cases.json") and path.with_suffix(".png").exists()
    )


# ---------------------------------------------------------------- cases


def _manual_cases(name, valid_ids, directory):
    path = directory / f"{name}.cases.json"
    if not path.exists():
        return []
    cases = []
    for item in json.loads(path.read_text(encoding="utf-8")):
        query, expect = item.get("query"), item.get("expect")
        ids = tuple(expect) if isinstance(expect, list) else (expect,)
        if not isinstance(query, str) or not query.strip() or not ids:
            raise ValueError(f"{path.name}: every case needs a 'query' and an 'expect'")
        for number in ids:
            if type(number) is not int:  # also rules out True/False
                raise ValueError(f"{path.name}: expect must be whole numbers, got {number!r}")
            if number != 0 and number not in valid_ids:
                raise ValueError(f"{path.name}: there is no element #{number} in {name}")
        cases.append(Case(name, query.strip(), ids, "manual"))
    return cases


def build_cases(loaded, per_snap=8, seed=0, directory=SNAP_DIR):
    """Deterministic cases for one screen: named elements, one negative, manual ones."""
    names = [e.name.lower() for e in loaded.elements]
    unique = [
        e for e in loaded.elements
        if e.name and len(e.name) <= 60 and names.count(e.name.lower()) == 1
    ]  # fmt: skip
    rng = random.Random(f"{seed}:{loaded.name}")
    picked = sorted(rng.sample(unique, min(per_snap, len(unique))), key=lambda e: e.id)
    cases = [
        Case(loaded.name, f'the element labelled "{e.name}"', (e.id,), "named")
        for e in picked
    ]
    cases.append(Case(loaded.name, NEGATIVE_QUERY, (0,), "negative"))
    valid_ids = {e.id for e in loaded.elements}
    return cases + _manual_cases(loaded.name, valid_ids, directory)


# ---------------------------------------------------------------- asking and scoring


def build_messages(query, listing=None, with_image=True):
    """listing adds the text element list; with_image=False means no picture is sent."""
    if not with_image:
        return picker.build_messages(query, listing)
    question = (
        f"Which numbered box is {query}? "
        'Reply with JSON like {"id": 12}, or {"id": 0} if there is none.'
    )
    if listing:
        question = f"Elements:\n{listing}\n\n{question}"
    return [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": question},
    ]


def match_choice(query, elements):
    """The no-AI baseline: what matching.py would pick (0 when unsure or ambiguous)."""
    quoted = re.search(r'"([^"]+)"', query)
    result = matching.resolve(quoted.group(1) if quoted else query, elements)
    return result.best.element.id if result.status == "ok" else 0


def _result(case, chosen, outcome, seconds, error=None):
    record = {
        "snapshot": case.snapshot,
        "source": case.source,
        "query": case.query,
        "expect": list(case.expect),
        "chosen": chosen,
        "outcome": outcome,
        "seconds": seconds,
    }
    if error:
        record["error"] = error
    return record


def score_case(chosen, expect, valid_ids):
    """correct, missed (said none), wrong_click (a real box, wrong one) or invalid."""
    if chosen is None:
        return "invalid"
    if chosen in expect:
        return "correct"
    if chosen == 0:
        return "missed"
    if chosen not in valid_ids:
        return "invalid"
    return "wrong_click"


def summarize(results):
    counts = Counter(r["outcome"] for r in results)
    total = len(results)
    warm = [r["seconds"] for r in results[1:] if r.get("seconds") is not None]
    by_source = {}
    for source in sorted({r["source"] for r in results}):
        group = [r for r in results if r["source"] == source]
        by_source[source] = {
            "n": len(group),
            "correct": sum(r["outcome"] == "correct" for r in group),
        }
    return {
        "n": total,
        "correct": counts["correct"],
        "wrong_click": counts["wrong_click"],
        "missed": counts["missed"],
        "invalid": counts["invalid"],
        "error": counts["error"],
        "accuracy": counts["correct"] / total if total else 0.0,
        # The first call may include a 20 s model load, so it is left out of the median.
        "median_seconds": statistics.median(warm) if warm else None,
        "by_source": by_source,
    }


def run_model(
    model,
    loaded,
    *,
    per_snap=8,
    seed=0,
    max_side=1600,
    max_tokens=2048,
    mode="image",
    directory=SNAP_DIR,
    chat=llm.chat,
    clock=time.perf_counter,
    progress=lambda line: None,
):
    """Ask the model every case on every screen. Returns a list of result dicts."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    with_image = mode in ("image", "both")
    results = []
    streak = 0
    for item in loaded:
        valid_ids = {e.id for e in item.elements}
        cases = build_cases(item, per_snap=per_snap, seed=seed, directory=directory)
        images = None
        if with_image:
            overlay = screen.draw_overlay(item.image, item.elements)
            images = [screen.to_jpeg_b64(overlay, max_side=max_side)]
        listing = describe_elements(item.elements) if mode in ("text", "both") else None
        for case in cases:
            if mode == "match":
                chosen = match_choice(case.query, item.elements)
                outcome = score_case(chosen, case.expect, valid_ids)
                progress(f"{case.snapshot} [{case.source}]: {outcome}")
                results.append(_result(case, chosen, outcome, 0.0))
                continue
            started = clock()
            chosen = None
            error = None
            try:
                reply = chat(
                    build_messages(case.query, listing, with_image),
                    model=model,
                    images=images,
                    temperature=0.0,
                    max_tokens=max_tokens,
                    json_schema=CHOICE_SCHEMA,
                    timeout=180,
                )
            except llm.LLMError as exc:
                outcome, seconds, streak = "error", None, streak + 1
                error = str(exc)
                progress(f"{case.snapshot}: error: {exc}")
            else:
                streak = 0
                seconds = clock() - started
                try:
                    chosen = parse_choice(reply)
                except ValueError:
                    chosen = None
                outcome = score_case(chosen, case.expect, valid_ids)
                progress(f"{case.snapshot} [{case.source}]: {outcome} ({seconds:.1f}s)")
            results.append(_result(case, chosen, outcome, seconds, error))
            if streak >= MAX_CONSECUTIVE_ERRORS:
                raise llm.LLMError(
                    f"{streak} model errors in a row; stopping "
                    "(is LM Studio's server running and can it load the model?)"
                )
    return results


# ---------------------------------------------------------------- command line


def _record(args):
    if args.delay > 0:
        print(f"Recording in {args.delay:g}s - switch to the window you want now.")
        time.sleep(args.delay)
    hwnds = None
    if args.title:
        found = screen.find_windows(args.title)
        if not found:
            print(f"[error] no visible window matches {args.title!r}")
            return 1
        hwnds = [handle for handle, _ in found]
    snap = screen.snapshot(hwnds=hwnds)
    save_snapshot(args.name, snap, foreground=screen.foreground_title())
    print(f"Saved {args.name}: {snap.size[0]}x{snap.size[1]}, {len(snap.elements)} elements.")
    if len(snap.elements) < 5:
        print("Few elements: this window exposes little to UI Automation (Electron app?).")
    return 0


def _show(args):
    item = load_snapshot(args.name)
    path = SNAP_DIR / f"{args.name}.overlay.png"
    screen.draw_overlay(item.image, item.elements).save(path)
    print(f"Wrote {path}. Open it to see the numbers, then add {args.name}.cases.json.")
    return 0


def _run(args):
    names = args.only.split(",") if args.only else list_snapshots()
    if not names:
        print("[error] no saved screens yet; run: python vision_eval.py record <name>")
        return 1
    loaded = [load_snapshot(name.strip()) for name in names]
    print(f"Model {args.model} ({args.mode}): {len(loaded)} screens, max side {args.max_side}px.")
    print("The first call may take 20+ s while LM Studio loads the model.")
    results = run_model(
        args.model, loaded,
        per_snap=args.per_snap, max_side=args.max_side,
        max_tokens=args.max_tokens, mode=args.mode, progress=print,
    )  # fmt: skip
    summary = summarize(results)
    RESULT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    path = RESULT_DIR / f"{args.model}-{args.mode}-{stamp}.json"
    report = {
        "model": args.model,
        "max_side": args.max_side,
        "per_snap": args.per_snap,
        "max_tokens": args.max_tokens,
        "mode": args.mode,
        "summary": summary,
        "results": results,
    }
    path.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    print()
    print(format_summary(args.model, args.max_side, summary, args.mode))
    print(f"Saved {path}")
    return 0


def format_summary(model, max_side, summary, mode="image"):
    median = summary["median_seconds"]
    speed = f"{median:.1f}s" if median is not None else "n/a"
    parts = ", ".join(
        f"{src} {stats['correct']}/{stats['n']}" for src, stats in summary["by_source"].items()
    )
    return (
        f"{model} {mode} @{max_side}px: {summary['correct']}/{summary['n']} correct "
        f"({summary['accuracy']:.0%}), wrong_click {summary['wrong_click']}, "
        f"missed {summary['missed']}, invalid {summary['invalid']}, "
        f"error {summary['error']}, median {speed}  [{parts}]"
    )


def _report(_args):
    files = sorted(RESULT_DIR.glob("*.json")) if RESULT_DIR.is_dir() else []
    if not files:
        print("[error] no results yet; run: python vision_eval.py run --model teto")
        return 1
    for path in files:
        data = json.loads(path.read_text(encoding="utf-8"))
        line = format_summary(
            data["model"], data["max_side"], data["summary"], data.get("mode", "image")
        )
        print(f"{path.stem}: {line}")
    return 0


def _build_parser():
    parser = argparse.ArgumentParser(description="Measure a vision model on your screen.")
    sub = parser.add_subparsers(dest="command", required=True)
    record = sub.add_parser("record", help="save the current screen")
    record.add_argument("name")
    record.add_argument("--delay", type=float, default=5.0, help="seconds to wait first")
    record.add_argument("--title", help="read the window whose title matches this regex")
    show = sub.add_parser("show", help="write a numbered overlay image of a saved screen")
    show.add_argument("name")
    run = sub.add_parser("run", help="score a model on every saved screen")
    run.add_argument("--model", required=True, help="teto, miku, neru or an exact model id")
    run.add_argument("--per-snap", type=int, default=8, help="named cases per screen")
    run.add_argument("--max-side", type=int, default=1600, help="longest image side sent")
    run.add_argument(
        "--max-tokens", type=int, default=2048,
        help="reply budget; thinking models (Gemma, Qwen3) spend it on thinking first",
    )
    run.add_argument(
        "--mode", choices=MODES, default="image",
        help="image: boxes only; text: element list only; both: image and list",
    )
    run.add_argument("--only", help="comma-separated screen names")
    sub.add_parser("report", help="print every saved result")
    return parser


def _main(argv):
    args = _build_parser().parse_args(argv)
    commands = {"record": _record, "show": _show, "run": _run, "report": _report}
    try:
        return commands[args.command](args)
    except (screen.ScreenError, llm.LLMError, OSError, ValueError, KeyError) as exc:
        print(f"[error] {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
