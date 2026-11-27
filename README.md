# audio-recording-preparer

A [Claude Code](https://docs.claude.com/en/docs/claude-code) skill that turns a
document (PDF, Word, PowerPoint, HTML, Markdown, EPUB) into a narrated MP3 using
[ElevenLabs](https://elevenlabs.io), in English or French.

It doesn't just read the text aloud. Before any audio is generated, it prepares a
script written for the ear and asks you to approve:

- **Pronunciations** for names, acronyms and foreign words. They are kept in a
  reusable guide.
- **Tables**: small ones are read as sentences. Large or numeric ones are
  summarised, or replaced with "see the table in the written version".
- **Images**: meaningful ones get a short spoken description and decorative ones
  are skipped. When it isn't clear which an image is, you're asked.
- **Links and QR codes**: kept only if a listener could reasonably type them in
  ("example dot org"). Long tracking URLs are not read out.
- **Structure**: headings get pauses. Page numbers, running headers, tables of
  contents and citation markers are removed.

The recording uses two voices. An **announcer** says at the start and end that
this is an AI-generated recording of the document, and a **narrator** reads the
document itself. Every MP3 gets a `.mp3.yaml` file next to it that records how it
was made, so you can edit the script and regenerate it. Only the sections you
changed are paid for again.

## Requirements

- Python 3.11 or later
- [ffmpeg](https://ffmpeg.org) on your PATH
- [pandoc](https://pandoc.org) on your PATH, for non-PDF sources. PowerPoint needs a
  pandoc version that reads `.pptx`, or LibreOffice, or a PDF export.
- An ElevenLabs API key

## Install

```sh
git clone https://github.com/tibbsa/audio-recording-preparer ~/.claude/skills/audio-recording-preparer
cd ~/.claude/skills/audio-recording-preparer
python -m pip install -r requirements.txt
mkdir .secrets
cp elevenlabs.example.yaml .secrets/elevenlabs.yaml   # then add your key and voice ids
```

`.secrets/` is git-ignored. You can also set `ELEVENLABS_API_KEY` in the
environment instead of storing the key in the file.

## Use

In Claude Code, ask something like *"Make an audio recording of
~/Documents/annual-report.pdf"*. The skill extracts the document, writes a review
file with its proposals, asks you about anything uncertain, writes the script,
shows a dry run with the character count, and then asks before it spends credits.

The scripts can also be run directly:

```sh
python -P scripts/extract.py report.pdf report-audio/extract
python -P scripts/narrate.py report-audio/report.narration.md --dry-run
python -P scripts/narrate.py report-audio/report.narration.md
python -P scripts/narrate.py report-audio/report.mp3.yaml        # regenerate after edits
```

See [`references/script-format.md`](references/script-format.md) for the script
format, and [`examples/`](examples/) for a sample script and pronunciation guide.

## Tests

```sh
python -P tests/make_fixtures.py                     # builds tests/out/fixture.pdf and .docx
python -P scripts/extract.py tests/out/fixture.pdf tests/out/x-pdf
python -P scripts/narrate.py examples/annual-report.narration.md --dry-run
```

## License

MIT. See [LICENSE](LICENSE).
