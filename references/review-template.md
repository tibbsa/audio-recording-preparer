# Review file template (`<stem>.review.md`)

Write the review in this shape. Every section appears, even if it only says "None".
Number every item so the user can answer in chat by number ("3: say it as a word;
7: describe it").

```markdown
# Audio review: <title>

Source: <file name>   Language: <en|fr>   Length: <word_count> words, about <estimated_minutes> min (from inventory.json)

## Opening and closing (announcer)

Start from the defaults in adapting-for-audio.md ("Announcer lines").

- Intro: "<exact line>"
- Outro: "<exact line>"
- Suggested additions found in the document: <organisation / author / date, or "none">
- First heading: <dropped because it repeats the title | kept because …>
- Anything to add? (author, date, organisation, where to find the written version,
  copyright or funding acknowledgement) **<- needs your answer**

## Pronunciations (also in <stem>.pronunciations.yaml, all `proposed`)

| # | Term | Proposed | Why / how sure |
|---|---|---|---|
| 1 | SSHRC | S S H R C | Acronym, normally spelled out |
| 2 | Lévesque | lay-veck | Surname, usual Québec pronunciation; please confirm |

## Tables

| # | Table | Size | Proposal |
|---|---|---|---|
| 3 | Quarterly spending by region (p. 2) | 13 × 6, numeric | Summary: "<exact wording>". Alternative: "see the table" line |

## Images

| # | Image | Proposal |
|---|---|---|
| 4 | i2, bar chart (p. 1) | Describe: "<exact wording>" |
| 5 | i1, decorative divider | Omit |
| 6 | i5, photo of people at an event | **Unsure. Describe it, or omit?** |

## Links and QR codes

| # | Where | Target | Proposal |
|---|---|---|---|
| 7 | "Learn more" (p. 1) | example.org | Say "example dot org" |
| 8 | QR code (p. 2) | survey URL, 140 characters with token | Drop URL; say "the printed version has a QR code for the survey" |

## Other changes

| # | What | Proposal |
|---|---|---|
| 9 | Running footer and page numbers | Removed |
| 10 | Table of contents | Removed |
| 11 | Citation markers [1]–[24] and reference list | Markers removed; list replaced by one line |

## Questions

Collect every item marked **needs your answer** or **Unsure** here, by number.
```

Rules for filling it in:

- Quote the exact proposed wording for every summary, description and spoken link.
  "Summarise the table" with no wording is not reviewable.
- Say how sure you are about each pronunciation. Guesses go in Questions.
- Keep it to decisions. Don't paste the document text.
