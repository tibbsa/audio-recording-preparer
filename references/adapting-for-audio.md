# Adapting a document for audio

The test for every decision: *would a listener, hearing this once at normal speed
with no page in front of them, understand it and lose nothing they need?*

## Pronunciation

Start from `pronunciation_candidates` in the inventory, then read the text yourself
for what the heuristics miss:

- personal names, place names, organisation names
- acronyms and initialisms
- words borrowed from another language
- brand names with unusual spelling
- technical and scientific terms
- words whose pronunciation depends on meaning ("lead", "read", "live", "minute")
- Roman numerals ("Part II", "World War II", "Louis XIV")

Decide how each acronym is said:

- **Letters:** `say: S S H R C`. Spaced capitals are the most reliable way to make
  ElevenLabs spell something out.
- **Word:** `say: nay-toh` for NATO. Only needed if the engine would otherwise spell
  it.
- **Expansion:** only if the document itself expands it and the user prefers that.

**Respellings are all lowercase.** ElevenLabs reads any capitalised syllable as
letters: `KOH-ler` came out as "K O H ler" and `toh-RON-toh` as "toh R O N toh". Use
capitals only for letters that should be spelled out (`C B C`).

- Use plain-English syllables with hyphens between them: `Siobhán → shiv-awn`,
  `Nguyen → win`. Stress can't be marked, so choose spellings that push it the
  right way, or use a sound-alike real word (`guy-yard` for Gaillard).
- In French scripts, respell with French spelling conventions instead.

**Translate before you respell.** In an English recording, an institution with an
established English name is easier to follow in English, and an English voice
says it correctly: Université Laval → Laval University, Faculté de
médecine → Faculty of Medicine. That is a wording change in the script, not a
guide entry, so propose it in the review under "Other changes". Keep the original
name only when the user prefers it, or when there is no common English form.

**Test before the full run.** If the guide has respellings of names the voice has
never been heard saying, propose a test clip first. Make a short script in a
`pronunciation-test/` subfolder that uses the same guide and contains each tricky
term once. It costs a few hundred characters, not the whole document.

Put every proposal in the guide with `status: proposed` and a short `note` giving
the reason or source. When you are guessing (an unfamiliar surname, for example),
say so in the note and in the review. The user may know how the person says it.

Don't add entries for ordinary words the engine will get right. A long guide of
trivial entries hides the ones that matter.

## Headings, structure and pauses

- Keep the document's heading levels. `narrate.py` turns them into silence: about
  2 s before a top-level heading, shorter for lower levels, and a short pause after
  each heading.
- Section numbers ("3.2.1 Methods") are fine to keep if the document refers to them
  ("see section 3.2"). Otherwise drop them, since a string of numbers is noise in
  audio.
- **Drop:**
  - running headers and footers
  - page numbers
  - "continued on next page"
  - tables of contents
  - indexes
  - "click here"
  - navigation and breadcrumb text
  - repeated legal footers

  Record each removal in the review.
- **Lists:** short items read well as sentences ("There are three options:
  bus, train, or car."). Long items become one paragraph each, optionally with
  "First, … Second, …".
- **Footnotes and endnotes:** fold short ones into the sentence ("…in 2019, according
  to the national census."). Drop citation markers like `[12]` or superscript
  numbers.
- **Reference lists and bibliographies:** propose replacing them with one line, such
  as "The reference list is available in the written document." Ask the user.
- **Sidebars, callouts, pull quotes:** place them where they make sense in the
  reading order, introduced briefly ("A note on eligibility: …"). Drop pull quotes
  that repeat body text.
- Use `[pause N]` sparingly: before a major change of topic, or after a dense
  passage.

## Tables

Look at `tables` in the inventory (rows, columns, `numeric_cell_ratio`) and at the
table itself.

| Table | Propose |
|---|---|
| Up to about 4 rows × 3 columns, mostly words | Read as sentences: "Office hours are 9 to 5 on weekdays and 10 to 2 on Saturdays." |
| Contact details or schedules people act on | Read the entries as sentences |
| Large, or mostly numbers | Either (a) a 1–3 sentence summary of what the table *shows*, or (b) "Table 2, quarterly spending by region, is available in the written document." |
| Layout tables (used only to position text) | Read the content in reading order; never mention a table |

A summary states only what the data shows: highest, lowest, totals, a direction
everyone can see ("rose in every quarter"). It must not explain causes or draw
conclusions the document doesn't draw. Put the exact proposed wording in the review.
When both (a) and (b) are reasonable, ask.

## Images

Open every image file, and look at the page renders for charts drawn as vectors.
Sort each one:

- **Meaningful** carries information the text doesn't fully give: charts, diagrams,
  maps, photos of a specific person, place or object the text talks about, and
  images containing text. Write a concise description:
  - charts: the key takeaway plus the main numbers
  - diagrams: what connects to what
  - text in an image: read the text

  Use existing alt text and captions as a starting point, but check them against
  the image. If the surrounding text already says everything the image shows, a
  short mention is enough ("as the chart shows").
- **Decorative** adds nothing a listener needs:
  - logos (except where identifying the organisation matters, and then once at most)
  - dividers and borders
  - background textures
  - generic stock photos
  - icons beside text that already says the same thing
  - images repeated on many pages (`repeats_on_pages` > 1 is a strong hint)

  Omit these, and list them in the review.
- **Unsure:** anything where you can't tell whether the author meant it to inform,
  such as a photo of unnamed people at an event, an illustration that might carry
  tone, or a screenshot. **Ask before describing it.**

Keep descriptions short, usually one sentence and two for complex charts.
Introduce them naturally ("Figure 2, a bar chart, shows…"). Never start with
"Image of".

## Links, URLs, email addresses and QR codes

Keep a link in audio only if a listener could reasonably type it from hearing it
once. `typeable_guess` in the inventory is a starting point. Decide for yourself:

- **Typeable:** a short domain with at most a short, word-like path:
  `example.org`, `example.org/donate`. No query string, codes or hashes.
- **Not typeable:**
  - long paths
  - query strings (`?utm_source=…`)
  - tracking tokens
  - hexadecimal or random-looking codes
  - shortened links (`bit.ly/3xYz`), which are short but opaque

How to speak a typeable URL:

- Drop `https://` and `www.`.
- Say "dot", "slash" and "dash". In French, say "point", "barre oblique" and
  "tiret".
- Spell out a domain part letter by letter if it isn't a pronounceable word:
  `ab-cd.ca` → "A B dash C D dot C A". If it is a word, say it: `example.org` →
  "example dot org".
- Country and short TLDs: ".ca" → "dot C A", ".org" → "dot org", ".com" → "dot com".
- Email: "info at example dot org" ("info arobase example point org" in French).

For links that are not typeable:

- Keep the meaning and drop the URL: "You can complete the survey using the link in
  the written version."
- Don't invent a shorter URL. If the same document also gives a typeable home page,
  you may point to it, but only that address.

**QR codes:**

- The extractor decodes them (`qr_codes`, and `qr` on each image). Apply the same
  test to the decoded text.
- If the target is not typeable, say what the code is for and where it is: "The
  printed version has a QR code for the registration form."
- If the QR code adds nothing the text doesn't already say, drop it.
- A QR code is never "described" as an image.

Link text that only makes sense visually ("click here", "this page") must be
rewritten to say where it goes.

## Numbers, symbols and abbreviations

ElevenLabs handles most ordinary numbers, but rewrite anything ambiguous. Write it
the way a careful human reader would say it:

- `%` → "percent" (fr: "pour cent")
- `$1.2M` → "1.2 million dollars"
- `±` → "plus or minus"
- `≥` → "at least" or "greater than or equal to"
- `°C` → "degrees Celsius"
- `&` → "and", unless it is part of a name ("AT&T" → guide entry)
- `/` → "or", "per" or "and" as the meaning requires, never "slash" except in URLs
- Ranges: `2019–2023` → "2019 to 2023", `pp. 4–7` → "pages 4 to 7"
- Dates: write them unambiguously ("March 4, 2025"). Never leave `04/03/25`.
- Times: `14:30` → "2:30 p.m." (en) or "14 h 30" (fr)
- Phone numbers: group them with commas so they are read in clusters:
  "555, 0100".
- Abbreviations: `e.g.` → "for example", `i.e.` → "that is", `etc.` → "and so on",
  `approx.` → "approximately", `No.` → "number", `Dr.` → "Doctor"
- Check `symbols_found` in the inventory so none are missed.

## Announcer lines

Defaults (also built into `narrate.py` for a script that leaves `intro`/`outro` out):

| | English | French |
|---|---|---|
| Intro | This is an AI-generated audio recording of {title}. | Ceci est un enregistrement audio généré par intelligence artificielle de : {title}. |
| Outro | This has been an AI-generated audio recording of {title}. | Vous venez d'écouter un enregistrement audio généré par intelligence artificielle de : {title}. |

- Write `intro` and `outro` out in full in the script. Don't rely on the built-in
  default.
- Fit the title into the sentence the way it would be said: "…recording of *the*
  Annual Report 2025", or "…recording of the guide *Getting Started*".
- Anything the user asks to add goes into the same line or a following sentence,
  for example the organisation, author, date, or where to find the written
  version.
- The organisation or author often appears only in running headers and footers,
  which the extractor removed. Check `dropped_running_text` and the first page
  render, and suggest them as additions.
- **Title read twice:** the announcer says the title, so if the document's first
  heading is just the title, drop it (record that in a comment). Keep it when it
  adds something, such as a subtitle or edition.

## French

- Announcer defaults: see the table above.
- Abbreviations:
  - `M.` → "Monsieur", `Mme` → "Madame"
  - `p. ex.` → "par exemple"
  - `n°` / `no` → "numéro"
  - `1er` → "premier", `2e` → "deuxième"
  - `etc.` → "et cetera"
- Numbers: `1 000` and `1 000,5` are normal French. Keep them. `%` → "pour cent".
  `14 h 30` is fine as written.
- Letter-by-letter acronyms need French letter names. Spaced capitals work: `say:
  O N U`. Many French acronyms are said as words (OTAN, UNESCO). Check each.
- English words in a French document (and the reverse) are prime candidates for
  the pronunciation guide.
- Guillemets « » are fine. Don't add quotation marks just to show emphasis.

## Language detection

`language_guess` in the inventory is a stopword count, so confirm it with the user.
A bilingual document needs a decision: one recording per language (the usual
choice), or one recording in the main language with the other parts summarised.
Ask.
