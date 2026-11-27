"""Exercise chunking, assembly, the sidecar and regeneration without calling ElevenLabs.

    python -P tests/test_offline.py

Pre-fills the chunk cache with short tones, so narrate.py finds every chunk
cached and never needs an API key. Needs ffmpeg.
"""

import shutil
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import narrate  # noqa: E402

WORK = ROOT / "tests" / "out" / "offline"
CONFIG = WORK / "config.yaml"


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-P", str(ROOT / "scripts" / "narrate.py"), *args, "--config", str(CONFIG)],
                          capture_output=True, text=True, encoding="utf-8")


def fill_cache(script_path: Path) -> int:
    """Compute chunk keys the way narrate.py does and drop a tone file for each."""
    out = run(str(script_path), "--dry-run")
    assert out.returncode == 0, out.stdout + out.stderr
    script = narrate.load_script_text(script_path.read_text(encoding="utf-8"), script_path)
    cfg, _ = narrate.load_config(str(CONFIG))
    settings = narrate.resolve_settings(cfg, script, None)
    guide = narrate.load_guides(script, script_path.parent)
    pauses = {**narrate.DEFAULT_PAUSES}
    texts = [("announcer", script.meta["intro"])]
    texts += [("narrator", piece) for unit, _ in narrate.parse_body(script.body, pauses) for piece in narrate.split_long(unit)]
    texts += [("announcer", script.meta["outro"])]
    cache = script_path.parent / ".narration-cache"
    cache.mkdir(exist_ok=True)
    for i, (role, text) in enumerate(texts):
        c = narrate.Chunk(role, text, flows_on=False)
        c.spoken = narrate.apply_guide(text, guide)
        key = narrate.chunk_key(c, settings)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                        f"sine=frequency={300 + 60 * i}:duration=0.5", "-ac", "1", str(cache / f"{key}.mp3")], check=True)
    return len(texts)


def main() -> None:
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)
    for name in ("annual-report.narration.md", "annual-report.pronunciations.yaml"):
        shutil.copy(ROOT / "examples" / name, WORK / name)
    CONFIG.write_text(yaml.safe_dump({"api_key": "offline-test", "voices": {"en": {"narrator": "N", "announcer": "A"}}}))
    script = WORK / "annual-report.narration.md"

    n = fill_cache(script)
    out = run(str(script))
    assert out.returncode == 0, out.stdout + out.stderr
    mp3, sidecar = WORK / "annual-report.mp3", WORK / "annual-report.mp3.yaml"
    assert mp3.is_file() and sidecar.is_file()
    meta = yaml.safe_load(sidecar.read_text(encoding="utf-8"))
    assert len(meta["chunks"]) == n and meta["settings"]["voices"]["narrator"] == "N"
    assert "offline-test" not in sidecar.read_text(encoding="utf-8"), "API key leaked into sidecar"
    # 7 chunks x 0.5 s of tone plus the pauses between them
    expected = n * 0.5 + sum(c["silence_before"] for c in meta["chunks"])
    assert abs(meta["duration_seconds"] - expected) < 0.6, (meta["duration_seconds"], expected)
    print(f"generate: OK ({meta['duration_seconds']} s, {n} chunks)")

    # Edit one section: only that chunk should need synthesis.
    text = script.read_text(encoding="utf-8").replace("Learn more at example dot org.", "Learn more at example dot org today.")
    script.write_text(text, encoding="utf-8")
    dry = run(str(sidecar), "--dry-run")
    assert "(1 chunks not cached)" in dry.stdout, dry.stdout
    print("regenerate from sidecar after one edit: OK (1 chunk to synthesise)")

    # Lost script: the sidecar snapshot still works.
    script.unlink()
    dry = run(str(sidecar), "--dry-run")
    assert dry.returncode == 0 and "snapshot" in dry.stdout, dry.stdout
    print("regenerate from snapshot when script is missing: OK")

    # Guard rails: an unprocessed table and a proposed pronunciation are refused.
    bad = WORK / "bad.narration.md"
    bad.write_text("---\ntitle: T\nlanguage: en\npronunciations: [bad.yaml]\n---\n# T\n\n| a | b |\n\nSee https://example.org/x?y=1\n",
                   encoding="utf-8")
    (WORK / "bad.yaml").write_text("entries:\n  - {term: T, say: tee, status: proposed}\n", encoding="utf-8")
    dry = run(str(bad), "--dry-run")
    assert dry.returncode == 1
    for needle in ("markdown table row", "raw URL", "still 'proposed'"):
        assert needle in dry.stdout, needle
    print("guard rails: OK")


if __name__ == "__main__":
    main()
