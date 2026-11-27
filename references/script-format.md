# Narration script format (`<stem>.narration.md`)

A Markdown file with YAML front matter. Everything in the body is spoken exactly as
written, apart from the markup below. Keep real spelling. Pronunciation respellings
live in the guide and are applied only to the text sent to ElevenLabs.

```markdown
---
title: Annual Report 2025              # what the announcer calls the document
language: en                           # en or fr; selects the voice pair
source: ../annual-report-2025.pdf      # for the record; relative to this file
output: annual-report-2025.mp3         # relative to this file
intro: "This is an AI-generated audio recording of the Annual Report 2025."
outro: "This has been an AI-generated audio recording of the Annual Report 2025."
pronunciations:                        # applied in order; relative to this file
  - annual-report-2025.pronunciations.yaml
# Optional:
# pauses: {before_heading: {1: 2.0, 2: 1.6, 3: 1.2}, after_heading: 0.7, after_intro: 1.2, before_outro: 1.5}
# voices: {narrator: VOICE_ID, announcer: VOICE_ID}   # override config for this recording
# model: eleven_multilingual_v2
---

# Annual Report 2025

## Message from the Chair

First paragraph.

Second paragraph.

[pause 2]

<!-- Comments are never spoken. Use them to record decisions, e.g.
     "Table 3 summarised, approved 2026-11-27". -->
```

## Rules

- **Headings** `#` to `######` are spoken followed by a full stop and a short pause.
  Each heading starts a new chunk, preceded by real silence sized by level.
- **Paragraphs** are separated by a blank line. Line breaks inside a paragraph are
  joined.
- **`[pause N]`** on its own line inserts N seconds of silence (decimals allowed).
- **`<!-- … -->`** comments are removed before synthesis.
- `**bold**`, `*italic*`, backticks and list bullets are stripped. Write lists as
  sentences or as one item per paragraph. Numbered list items can keep their
  numbers ("First, … Second, …" usually sounds better).
- **Not allowed** (the dry run refuses them): tables, images, markdown links, raw
  URLs, `[[IMAGE]]`/`[[TABLE]]` markers, and HTML or SSML tags other than `<break>`.
- `intro` / `outro`: set to `""` to omit the announcer at that end. Leave a key out
  to get the default line for the language.

## Pronunciation guide (`<stem>.pronunciations.yaml`)

```yaml
language: en
entries:
  - term: SSHRC            # matched as a whole word, case-sensitive by default
    say: S S H R C         # replacement sent to ElevenLabs
    status: proposed       # proposed -> approved only after the user confirms
    note: research council; spoken as letters
  - term: Lévesque
    say: lay-veck
    case_sensitive: false
    status: approved
```

Longer terms win over shorter ones ("SQL Server" before "SQL"). Entries apply
inside the announcer lines too. A guide can be reused: list it in `pronunciations`
of any later script.

## Sidecar (`<stem>.mp3.yaml`)

Written by `narrate.py` after every successful generation, and never edited by
hand. It records: time, title, language, source, the script path and its SHA-256,
duration, character count, model, voice ids, output format, pauses, the intro and
outro as spoken, every applied pronunciation entry, the chunk list, and a full
snapshot of the script. The API key is not stored. If the `.narration.md` is lost,
running `narrate.py` on the sidecar uses the snapshot.
