"""Turn an approved narration script into an MP3 with ElevenLabs.

Usage:
    python -P scripts/narrate.py SCRIPT.narration.md --dry-run
    python -P scripts/narrate.py SCRIPT.narration.md
    python -P scripts/narrate.py RECORDING.mp3.yaml          # regenerate

Options:
    --dry-run          check the script and show what would be sent; no API calls
    --config PATH      ElevenLabs settings (default: .secrets/elevenlabs.yaml in
                       this skill's folder, then in the current folder)
    --current-config   when regenerating from a .mp3.yaml, use today's voices and
                       model instead of the ones recorded at the last generation
    --no-cache         synthesise every chunk again even if a cached copy exists

Script format: see references/script-format.md.

Next to the MP3 this writes RECORDING.mp3.yaml, which records everything used
to make it (minus the API key) plus a snapshot of the script. Edit the
.narration.md and run this again: only chunks whose text changed are paid for.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path

import requests
import yaml

SKILL_ROOT = Path(__file__).resolve().parents[1]
TOOL_VERSION = "0.1.0"
MAX_CHUNK_CHARS = 4000      # ElevenLabs allows 10,000 for multilingual v2; stay well under
MAX_BREAK_SECONDS = 3.0     # longest <break> ElevenLabs honours
SAMPLE_RATE = 44100

DEFAULT_PAUSES = {
    "before_heading": {1: 2.0, 2: 1.6, 3: 1.2, 4: 1.0, 5: 1.0, 6: 1.0},
    "after_heading": 0.7,
    "after_intro": 1.2,
    "before_outro": 1.5,
}

DEFAULT_FRAMING = {
    "en": {
        "intro": "This is an AI-generated audio recording of {title}.",
        "outro": "This has been an AI-generated audio recording of {title}.",
    },
    "fr": {
        "intro": "Ceci est un enregistrement audio généré par intelligence artificielle de : {title}.",
        "outro": "Vous venez d'écouter un enregistrement audio généré par intelligence artificielle de : {title}.",
    },
}

UNPROCESSED_PATTERNS = [
    (r"\[\[(IMAGE|TABLE|/TABLE|STRUCK)", "extraction marker left in the script"),
    (r"~~", "struck-through text (ask whether it is deleted wording)"),
    (r"^\s*\|.*\|\s*$", "markdown table row"),
    (r"!\[[^\]]*\]\(", "markdown image"),
    (r"\]\((https?:|www\.|mailto:)", "markdown link (decide what is spoken)"),
    (r"https?://|www\.", "raw URL (write the spoken form instead)"),
    (r"<(?!break\b)[a-z/][^>]*>", "HTML or SSML tag other than <break>"),
]


# --------------------------------------------------------------------------
# Script parsing
# --------------------------------------------------------------------------

@dataclass(eq=False)
class Chunk:
    role: str                      # "announcer" or "narrator"
    text: str                      # what the listener hears, original spelling
    silence_before: float = 0.0    # real silence inserted before this chunk
    flows_on: bool = False         # the next chunk continues the same section
    spoken: str = ""               # text after pronunciation respellings
    key: str = ""
    cached: bool = False


@dataclass
class Script:
    path: Path
    meta: dict
    body: str
    raw: str
    problems: list[str] = field(default_factory=list)


def load_script_text(raw: str, path: Path) -> Script:
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", raw, re.S)
    if not m:
        sys.exit(f"{path}: missing YAML front matter (--- ... ---) at the top.")
    meta = yaml.safe_load(m.group(1)) or {}
    return Script(path=path, meta=meta, body=m.group(2), raw=raw)


def lint(script: Script) -> None:
    body = re.sub(r"<!--.*?-->", "", script.body, flags=re.S)
    for n, line in enumerate(body.splitlines(), start=1):
        for pattern, why in UNPROCESSED_PATTERNS:
            if re.search(pattern, line, re.I | re.M):
                script.problems.append(f"body line {n}: {why}: {line.strip()[:80]}")
    for key in ("title", "language"):
        if not script.meta.get(key):
            script.problems.append(f"front matter is missing '{key}'")


def strip_markup(text: str) -> str:
    text = re.sub(r"(\*\*|__)(.+?)\1", r"\2", text)
    text = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?!\w)", r"\1", text)
    text = re.sub(r"^\s*[-*+]\s+", "", text, flags=re.M)          # list bullets
    text = re.sub(r"`([^`]*)`", r"\1", text)
    return re.sub(r"[ \t]*\n[ \t]*", " ", text).strip()


def parse_body(body: str, pauses: dict) -> list[tuple[str, float]]:
    """Split the body into narrator units, each with the silence that precedes it.

    Each heading starts a new unit, so the pause before a heading is real
    silence (exact, and immune to break-tag instability) and an edit inside
    one section only invalidates that section's audio.
    """
    body = re.sub(r"<!--.*?-->", "", body, flags=re.S)
    units: list[tuple[str, float]] = []
    current: list[str] = []
    gap = 0.0

    def flush(next_gap: float) -> None:
        nonlocal current, gap
        carried = 0.0
        if current:
            text = "\n\n".join(current)
            # A break at the very end of a request is wasted: make it real silence.
            tail = re.search(r'\s*<break time="([\d.]+)s" />\s*$', text)
            if tail:
                carried = float(tail.group(1))
                text = text[: tail.start()]
            units.append((text, gap))
            gap = 0.0
        current = []
        gap = max(gap, next_gap, carried)

    for block in re.split(r"\n\s*\n", body):
        block = block.strip()
        if not block:
            continue
        pm = re.fullmatch(r"\[pause\s+([\d.]+)\s*s?\]", block, re.I)
        if pm:
            seconds = float(pm.group(1))
            if seconds > MAX_BREAK_SECONDS or not current:
                flush(seconds)
            else:
                current.append(f'<break time="{seconds:.1f}s" />')
            continue
        hm = re.match(r"^(#{1,6})\s+(.*)$", block, re.S)
        if hm:
            level = len(hm.group(1))
            first_line, _, rest = hm.group(2).partition("\n")
            flush(pauses["before_heading"].get(level, 1.0) if units or current else 0.0)
            heading = strip_markup(first_line).rstrip(":")
            if not heading.endswith((".", "?", "!", "…")):
                heading += "."
            current.append(heading + f' <break time="{pauses["after_heading"]:.1f}s" />')
            if rest.strip():
                current.append(strip_markup(rest))
            continue
        current.append(strip_markup(block))
    flush(0.0)
    return units


def split_long(text: str, limit: int = MAX_CHUNK_CHARS) -> list[str]:
    if len(text) <= limit:
        return [text]
    pieces, current = [], ""
    for para in text.split("\n\n"):
        candidates = [para] if len(para) <= limit else re.split(r"(?<=[.!?…])\s+", para)
        for part in candidates:
            joiner = "\n\n" if part is para else " "
            if current and len(current) + len(part) + 2 > limit:
                pieces.append(current)
                current = part
            else:
                current = f"{current}{joiner}{part}" if current else part
    if current:
        pieces.append(current)
    return pieces


# --------------------------------------------------------------------------
# Pronunciation guide
# --------------------------------------------------------------------------

def load_guides(script: Script, base: Path, snapshot: list | None = None,
                include_proposed: bool = False) -> list[dict]:
    """Approved guide entries. With include_proposed, unapproved ones too (dry-run preview only)."""
    if snapshot is not None:  # script file was lost: reproduce the last generation exactly
        return snapshot
    entries = []
    for rel in script.meta.get("pronunciations") or []:
        p = (base / rel).resolve()
        if not p.exists():
            script.problems.append(f"pronunciation guide not found: {rel}")
            continue
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        for e in data.get("entries") or []:
            caps = [t for t in re.split(r"[^\w]+", str(e.get("say") or "")) if len(t) >= 2 and t.isupper()]
            if caps:
                script.problems.append(
                    f"{rel}: '{e.get('term')}' respelling has capitalised syllables {caps}; ElevenLabs reads "
                    "those letter by letter. Use lowercase, or spaced single capitals to spell out (C B C).")
            if e.get("term") and e.get("say") is not None and e.get("status", "approved") == "approved":
                entries.append({"term": str(e["term"]), "say": str(e["say"]),
                                "case_sensitive": bool(e.get("case_sensitive", True)), "from": rel})
            elif e.get("term") and e.get("status") not in (None, "approved"):
                script.problems.append(f"{rel}: '{e['term']}' is still '{e['status']}' (approve or delete it)")
                if include_proposed and e.get("say") is not None:
                    entries.append({"term": str(e["term"]), "say": str(e["say"]), "proposed": True,
                                    "case_sensitive": bool(e.get("case_sensitive", True)), "from": rel})
    return entries


def apply_guide(text: str, entries: list[dict]) -> str:
    # Longest terms first so "SQL Server" wins over "SQL".
    for e in sorted(entries, key=lambda e: -len(e["term"])):
        flags = 0 if e["case_sensitive"] else re.I
        text = re.sub(rf"(?<![\w-]){re.escape(e['term'])}(?![\w-])", lambda _m, s=e["say"]: s, text, flags=flags)
    return text


# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------

def load_config(explicit: str | None) -> tuple[dict, Path | None]:
    candidates = [Path(explicit)] if explicit else []
    if os.environ.get("ELEVENLABS_CONFIG"):
        candidates.append(Path(os.environ["ELEVENLABS_CONFIG"]))
    candidates += [SKILL_ROOT / ".secrets" / "elevenlabs.yaml", Path.cwd() / ".secrets" / "elevenlabs.yaml"]
    for c in candidates:
        if c.is_file():
            return yaml.safe_load(c.read_text(encoding="utf-8")) or {}, c
    return {}, None


def resolve_settings(cfg: dict, script: Script, recorded: dict | None) -> dict:
    lang = script.meta["language"]
    if recorded:
        return {k: recorded[k] for k in ("model", "output_format", "bitrate", "voices", "voice_settings")}
    voices = dict((cfg.get("voices") or {}).get(lang) or {})
    voices.update(script.meta.get("voices") or {})
    return {
        "model": script.meta.get("model") or cfg.get("model") or "eleven_multilingual_v2",
        "output_format": cfg.get("output_format") or "mp3_44100_128",
        "bitrate": cfg.get("bitrate") or "128k",
        "voices": voices,
        "voice_settings": cfg.get("voice_settings") or None,
    }


# --------------------------------------------------------------------------
# Synthesis and assembly
# --------------------------------------------------------------------------

def chunk_key(chunk: Chunk, settings: dict) -> str:
    fields = {
        "text": chunk.spoken, "voice": settings["voices"].get(chunk.role), "model": settings["model"],
        "format": settings["output_format"], "voice_settings": settings["voice_settings"],
    }
    if chunk.role == "narrator":
        # How the request was framed changes the audio, so it is part of the key.
        # (Narrator audio from before this field existed was made with next_text
        # at every section end, and must not be reused.)
        fields["ending"] = "flows-on" if chunk.flows_on else "section-end"
    payload = json.dumps(fields, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def context_text(text: str, tail: bool) -> str:
    plain = re.sub(r"<break[^>]*/>", " ", text)
    plain = re.sub(r"\s+", " ", plain).strip()
    return plain[-400:] if tail else plain[:400]


def synthesize(chunk: Chunk, settings: dict, cfg: dict, prev: str | None, nxt: str | None) -> bytes:
    api_key = os.environ.get("ELEVENLABS_API_KEY") or cfg.get("api_key")
    if not api_key or "PASTE" in str(api_key).upper():
        sys.exit("No ElevenLabs API key. Set api_key in .secrets/elevenlabs.yaml or ELEVENLABS_API_KEY.")
    base = (cfg.get("base_url") or "https://api.elevenlabs.io/v1").rstrip("/")
    body = {"text": chunk.spoken, "model_id": settings["model"]}
    if prev:
        body["previous_text"] = prev
    if nxt:
        body["next_text"] = nxt
    if settings["voice_settings"]:
        body["voice_settings"] = settings["voice_settings"]
    url = f"{base}/text-to-speech/{settings['voices'][chunk.role]}?output_format={settings['output_format']}"
    for attempt in range(4):
        r = requests.post(url, json=body, headers={"xi-api-key": api_key}, timeout=300)
        if r.status_code == 200 and r.content:
            return r.content
        if r.status_code in (429, 500, 502, 503, 504) and attempt < 3:
            time.sleep(5 * (attempt + 1))
            continue
        sys.exit(f"ElevenLabs returned {r.status_code}: {r.text[:500]}")
    raise AssertionError("unreachable")


def write_silence(path: Path, seconds: float) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(b"\x00\x00" * int(SAMPLE_RATE * seconds))


def ffmpeg(*args: str) -> None:
    r = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args], capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"ffmpeg failed: {r.stderr.strip()}")


def assemble(chunks: list[Chunk], cache: Path, out_mp3: Path, settings: dict, title: str, lang: str) -> float:
    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)
        listing = []
        for i, c in enumerate(chunks):
            if c.silence_before > 0:
                s = tmpdir / f"{i:04d}-silence.wav"
                write_silence(s, c.silence_before)
                listing.append(s)
            w = tmpdir / f"{i:04d}.wav"
            ffmpeg("-i", str(cache / f"{c.key}.mp3"), "-ar", str(SAMPLE_RATE), "-ac", "1", "-c:a", "pcm_s16le", str(w))
            listing.append(w)
        lst = tmpdir / "list.txt"
        lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in listing), encoding="utf-8")
        tmp_out = tmpdir / "out.mp3"
        ffmpeg("-f", "concat", "-safe", "0", "-i", str(lst), "-c:a", "libmp3lame", "-b:a", settings["bitrate"],
               "-ar", str(SAMPLE_RATE), "-ac", "1", "-id3v2_version", "3",
               "-metadata", f"title={title}", "-metadata", f"language={lang}",
               "-metadata", "comment=AI-generated narration", str(tmp_out))
        shutil.move(str(tmp_out), out_mp3)
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out_mp3)],
                           capture_output=True, text=True)
    try:
        return round(float(probe.stdout.strip()), 1)
    except ValueError:
        return 0.0


# --------------------------------------------------------------------------

def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--config")
    ap.add_argument("--current-config", action="store_true")
    ap.add_argument("--no-cache", action="store_true")
    args = ap.parse_args()

    path = Path(args.path).resolve()
    recorded = None
    guide_snapshot = None
    if path.name.endswith(".mp3.yaml"):
        sidecar = yaml.safe_load(path.read_text(encoding="utf-8"))
        script_path = (path.parent / sidecar["script"]).resolve()
        if script_path.is_file():
            script = load_script_text(script_path.read_text(encoding="utf-8"), script_path)
        else:
            print(f"Script {script_path.name} not found; using the snapshot stored in {path.name}.")
            script = load_script_text(sidecar["script_snapshot"], script_path)
            guide_snapshot = sidecar.get("pronunciation_entries")
        if not args.current_config:
            recorded = sidecar["settings"]
    else:
        script = load_script_text(path.read_text(encoding="utf-8"), path)

    lint(script)
    meta = script.meta
    base = script.path.parent
    lang = meta.get("language", "en")
    title = meta.get("title", "")
    pauses = {**DEFAULT_PAUSES, **(meta.get("pauses") or {})}
    pauses["before_heading"] = {**DEFAULT_PAUSES["before_heading"],
                                **{int(k): v for k, v in (pauses.get("before_heading") or {}).items()}}
    framing = DEFAULT_FRAMING.get(lang, DEFAULT_FRAMING["en"])
    intro = meta.get("intro", framing["intro"].format(title=title)) or ""
    outro = meta.get("outro", framing["outro"].format(title=title)) or ""

    guide = load_guides(script, base, guide_snapshot, include_proposed=args.dry_run)
    cfg, cfg_path = load_config(args.config)
    settings = resolve_settings(cfg, script, recorded)

    chunks: list[Chunk] = []
    if intro.strip():
        chunks.append(Chunk("announcer", intro.strip()))
    for i, (unit, gap) in enumerate(parse_body(script.body, pauses)):
        if i == 0 and chunks:
            gap = max(gap, pauses["after_intro"])
        pieces = split_long(unit)
        for j, piece in enumerate(pieces):
            # flows_on: this piece is cut mid-section, so the next piece carries on directly.
            chunks.append(Chunk("narrator", piece, gap if j == 0 else 0.4, flows_on=j + 1 < len(pieces)))
    if outro.strip():
        chunks.append(Chunk("announcer", outro.strip(), pauses["before_outro"]))

    for c in chunks:
        c.spoken = apply_guide(c.text, guide)
        if c.spoken.count("<break") > 6:
            script.problems.append(f"a chunk has {c.spoken.count('<break')} break tags; ElevenLabs gets unstable "
                                   "with many. Move long pauses to [pause N] between sections.")
    for role in {c.role for c in chunks}:
        if not settings["voices"].get(role):
            script.problems.append(f"no {role} voice configured for language '{lang}'"
                                   + ("" if cfg_path else " (no .secrets/elevenlabs.yaml found)"))

    out_mp3 = (base / (meta.get("output") or (script.path.name.replace(".narration.md", "") + ".mp3"))).resolve()
    cache = out_mp3.parent / ".narration-cache"
    for c in chunks:
        c.key = chunk_key(c, settings)
        c.cached = (cache / f"{c.key}.mp3").is_file() and not args.no_cache

    total = sum(len(c.spoken) for c in chunks)
    to_pay = sum(len(c.spoken) for c in chunks if not c.cached)
    print(f"Script:  {script.path}")
    print(f"Output:  {out_mp3}")
    print(f"Config:  {cfg_path or 'none found'}   model {settings['model']}   language {lang}")
    print(f"Chunks:  {len(chunks)}   characters {total:,}   to synthesise now {to_pay:,} "
          f"({sum(not c.cached for c in chunks)} chunks not cached)")
    n_proposed = sum(1 for e in guide if e.get("proposed"))
    print(f"Guide:   {len(guide) - n_proposed} approved pronunciation entries"
          + (f", {n_proposed} proposed (shown in this preview only; refused for generation)" if n_proposed else ""))
    if script.problems:
        print("\nPROBLEMS (fix these before generating):")
        for p in script.problems:
            print(f"  - {p}")

    if args.dry_run:
        print("\n--- text that would be sent, after pronunciation respellings ---")
        for i, c in enumerate(chunks, start=1):
            print(f"\n[{i}] {c.role}  silence before {c.silence_before:.1f}s  {len(c.spoken)} chars"
                  f"{'  (cached)' if c.cached else ''}")
            print(c.spoken)
        sys.exit(1 if script.problems else 0)

    if script.problems:
        sys.exit(1)
    if not shutil.which("ffmpeg"):
        sys.exit("ffmpeg is required to join the audio. Install it and try again.")

    cache.mkdir(parents=True, exist_ok=True)
    narrator = [c for c in chunks if c.role == "narrator"]
    for i, c in enumerate(chunks, start=1):
        if c.cached:
            continue
        prev = nxt = None
        if c.role == "narrator":
            k = narrator.index(c)
            prev = context_text(narrator[k - 1].spoken, tail=True) if k > 0 else None
            # Only give the following text when this piece is cut mid-section. At a
            # section end it makes the voice breathe in and carry on instead of
            # finishing the thought, and the cut to silence then sounds abrupt.
            nxt = context_text(narrator[k + 1].spoken, tail=False) if c.flows_on else None
        print(f"  synthesising chunk {i}/{len(chunks)} ({c.role}, {len(c.spoken)} chars)...", flush=True)
        (cache / f"{c.key}.mp3").write_bytes(synthesize(c, settings, cfg, prev, nxt))

    duration = assemble(chunks, cache, out_mp3, settings, title, lang)

    sidecar_path = out_mp3.with_name(out_mp3.name + ".yaml")
    sidecar = {
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "tool_version": TOOL_VERSION,
        "regenerate_with": f'python -P "{Path(__file__).resolve()}" "{sidecar_path}"',
        "title": title,
        "language": lang,
        "source": meta.get("source"),
        "script": os.path.relpath(script.path, out_mp3.parent).replace("\\", "/"),
        "script_sha256": hashlib.sha256(script.raw.encode("utf-8")).hexdigest(),
        "duration_seconds": duration,
        "characters": total,
        "settings": settings,
        "pauses": pauses,
        "intro": intro,
        "outro": outro,
        "pronunciation_entries": guide,
        "chunks": [{"role": c.role, "chars": len(c.spoken), "silence_before": c.silence_before, "cache_key": c.key}
                   for c in chunks],
        "script_snapshot": script.raw,
    }
    sidecar_path.write_text(yaml.safe_dump(sidecar, allow_unicode=True, sort_keys=False, width=100), encoding="utf-8")
    print(f"\nWrote {out_mp3} ({duration:.0f} s) and {sidecar_path.name}")


if __name__ == "__main__":
    main()
