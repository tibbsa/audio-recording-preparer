"""Extract a document into reviewable pieces for narration planning.

Usage:
    python -P scripts/extract.py SOURCE OUTDIR

SOURCE may be a PDF, or anything pandoc reads (docx, odt, pptx, epub, html,
md, rtf). OUTDIR receives:

    content.md       document text in reading order, with real heading levels,
                     and [[IMAGE id]] / [[TABLE id]] markers where those sit
    inventory.json   title, language guess, links, images, tables, QR codes,
                     pronunciation candidates and symbols found
    images/          every embedded raster image, as files you can look at
    pages/           (PDF only) one render per page, for checking reading
                     order, charts drawn as vectors, and text inside images

Everything here is mechanical. Judgement (what to keep, describe, summarise
or drop) belongs to whoever reads these files.
"""

from __future__ import annotations

import collections
import contextlib
import io
import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

try:
    import pymupdf
except ImportError:  # older installs only expose the legacy name
    import fitz as pymupdf  # type: ignore

try:
    import zxingcpp
    from PIL import Image
except ImportError:
    zxingcpp = None
    Image = None


# --------------------------------------------------------------------------
# Shared analysis
# --------------------------------------------------------------------------

URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>\"')\]]+", re.I)
EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")

STOPWORDS = {
    "en": {"the", "and", "of", "to", "is", "in", "that", "for", "with", "are", "this", "be", "on"},
    "fr": {"le", "la", "les", "et", "des", "du", "est", "une", "pour", "dans", "que", "qui", "sur", "au"},
}

SYMBOLS = "%&/±≥≤×÷°µ~§¶†‡#@*=<>→←≈€£$¥©®™½¼¾"


def guess_language(text: str) -> str:
    words = re.findall(r"[a-zà-ÿ]+", text.lower())
    scores = {lang: sum(1 for w in words if w in sw) for lang, sw in STOPWORDS.items()}
    return max(scores, key=scores.get) if any(scores.values()) else "unknown"


def assess_url(url: str) -> dict:
    """Mechanical guess at whether a listener could reasonably type this URL."""
    raw = url.strip().rstrip(".,;:")
    parts = urlsplit(raw if "://" in raw else "http://" + raw)
    host = parts.netloc.lower().removeprefix("www.")
    path = parts.path.rstrip("/")
    segments = [s for s in path.split("/") if s]
    spoken = host + (("/" + "/".join(segments)) if segments else "")
    reasons = []
    if parts.query:
        reasons.append("has a query string")
    if parts.fragment:
        reasons.append("has a #fragment")
    if len(segments) > 2:
        reasons.append(f"{len(segments)} path segments")
    if len(spoken) > 30:
        reasons.append(f"{len(spoken)} characters without scheme")
    if re.search(r"[0-9a-f]{12,}|[A-Za-z0-9_-]{24,}", path + parts.query, re.I):
        reasons.append("contains a long code or hash")
    if re.search(r"(bit\.ly|tinyurl|t\.co|goo\.gl|ow\.ly)$", host):
        reasons.append("shortened link (opaque)")
    return {"url": raw, "spoken_form_basis": spoken, "typeable_guess": not reasons, "reasons": reasons}


def pronunciation_candidates(text: str) -> list[dict]:
    """Tokens a speech engine commonly gets wrong. A starting list, not a complete one."""
    text = URL_RE.sub(" ", EMAIL_RE.sub(" ", text))
    found: dict[str, dict] = {}

    def add(token: str, why: str) -> None:
        entry = found.setdefault(token, {"term": token, "why": why, "count": 0})
        entry["count"] += 1

    for tok in re.findall(r"\b[\w'’&.-]+\b", text):
        core = tok.strip(".-'’")
        if len(core) < 2:
            continue
        letters = re.sub(r"[^A-Za-zÀ-ÿ]", "", core)
        if re.fullmatch(r"[A-ZÀ-Ý0-9&.-]{2,}", core) and sum(c.isalpha() for c in core) >= 2:
            add(core, "all capitals (acronym or initialism?)")
        elif re.search(r"[a-zà-ÿ][A-ZÀ-Ý]", core):
            add(core, "internal capital (brand or name?)")
        elif re.search(r"[A-Za-z]", core) and re.search(r"\d", core):
            add(core, "mixes letters and digits")
        elif letters and re.search(r"[À-ÿ]", letters) and core[0].isupper():
            add(core, "accented capitalised word (name? foreign word?)")
    roman = re.findall(r"\b(?=[MDCLXVI]{2,}\b)M{0,3}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})\b", text)
    for r in roman:
        if r in found:
            found[r]["why"] += "; may be a Roman numeral"
    return sorted(found.values(), key=lambda e: (-e["count"], e["term"].lower()))


def symbols_found(text: str) -> dict:
    counts = collections.Counter(ch for ch in text if ch in SYMBOLS)
    return dict(counts.most_common())


def scan_qr(path: Path) -> list[dict]:
    if zxingcpp is None:
        return []
    try:
        with Image.open(path) as img:
            results = zxingcpp.read_barcodes(img.convert("RGB"))
    except Exception:
        return []
    out = []
    for r in results:
        item = {"format": str(r.format).split(".")[-1], "text": r.text}
        if URL_RE.match(r.text):
            item["url_assessment"] = assess_url(r.text)
        out.append(item)
    return out


def table_stats(rows: list[list[str]]) -> dict:
    cells = [c for row in rows for c in row if c and c.strip()]
    numeric = [c for c in cells if re.fullmatch(r"[\s$€£%()+\-–.,0-9]+", c.strip())]
    return {
        "rows": len(rows),
        "cols": max((len(r) for r in rows), default=0),
        "numeric_cell_ratio": round(len(numeric) / len(cells), 2) if cells else 0,
    }


def md_table(rows: list[list[str]]) -> str:
    clean = [[(c or "").replace("\n", " ").replace("|", "/").strip() for c in r] for r in rows]
    width = max((len(r) for r in clean), default=0)
    clean = [r + [""] * (width - len(r)) for r in clean]
    if not clean:
        return ""
    lines = ["| " + " | ".join(clean[0]) + " |", "|" + "---|" * width]
    lines += ["| " + " | ".join(r) + " |" for r in clean[1:]]
    return "\n".join(lines)


# --------------------------------------------------------------------------
# PDF
# --------------------------------------------------------------------------

def _norm_furniture(text: str) -> str:
    return re.sub(r"\d+", "#", text.strip().lower())


def extract_pdf(src: Path, out: Path) -> dict:
    doc = pymupdf.open(src)
    (out / "pages").mkdir(parents=True, exist_ok=True)
    (out / "images").mkdir(parents=True, exist_ok=True)

    pages = []
    size_chars: collections.Counter = collections.Counter()
    for page in doc:
        try:
            with contextlib.redirect_stdout(io.StringIO()):  # silences a pymupdf advert
                found_tables = [t for t in page.find_tables().tables if len(t.extract() or []) >= 2]
        except Exception:
            found_tables = []
        table_rects = [pymupdf.Rect(t.bbox) for t in found_tables]
        d = page.get_text("dict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE)
        blocks = []
        for b in d["blocks"]:
            if b.get("type") != 0:
                continue
            r = pymupdf.Rect(b["bbox"])
            centre = pymupdf.Point((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2)
            if any(tr.contains(centre) for tr in table_rects):
                continue
            lines, sizes, bold_chars, chars = [], [], 0, 0
            for line in b["lines"]:
                spans = [s for s in line["spans"] if s["text"].strip()]
                if not spans:
                    continue
                lines.append("".join(s["text"] for s in line["spans"]).strip())
                for s in spans:
                    n = len(s["text"].strip())
                    sizes.append((round(s["size"], 1), n))
                    chars += n
                    if s["flags"] & 16 or "bold" in s["font"].lower():
                        bold_chars += n
            if not lines:
                continue
            for size, n in sizes:
                size_chars[size] += n
            dominant = max(sizes, key=lambda t: t[1])[0]
            blocks.append({"bbox": b["bbox"], "lines": lines, "size": dominant,
                           "bold": chars and bold_chars / chars > 0.6})
        pages.append({"page": page, "blocks": blocks, "tables": found_tables})

    body_size = size_chars.most_common(1)[0][0] if size_chars else 10

    # Running headers/footers: text in the top/bottom 10% that repeats across pages.
    furniture: collections.Counter = collections.Counter()
    for p in pages:
        h = p["page"].rect.height
        for b in p["blocks"]:
            if b["bbox"][1] < h * 0.10 or b["bbox"][3] > h * 0.90:
                furniture[_norm_furniture(" ".join(b["lines"]))] += 1
    repeat_threshold = max(2, int(len(pages) * 0.4))
    page_number_re = re.compile(r"^(page\s*)?#(\s*(of|/|de|sur)\s*#)?$", re.I)

    heading_sizes = sorted({s for s in size_chars if s >= body_size * 1.15}, reverse=True)[:4]

    def heading_level(block) -> int | None:
        text = " ".join(block["lines"])
        if len(text) > 150 or (text.endswith((".", ",", ";")) and len(text.split()) > 6):
            return None
        if block["size"] in heading_sizes:
            return heading_sizes.index(block["size"]) + 1
        if block["bold"] and len(text) < 90 and len(block["lines"]) <= 2 and abs(block["size"] - body_size) < 0.6:
            return len(heading_sizes) + 1
        return None

    md: list[str] = []
    images, tables, links, qr_codes = [], [], [], []
    xref_seen: dict[int, dict] = {}
    dropped_furniture = collections.Counter()
    low_text_pages: list[int] = []
    all_text = []

    for pno, p in enumerate(pages, start=1):
        page = p["page"]
        h = page.rect.height
        page_area = page.rect.width * h

        render = out / "pages" / f"page-{pno:03d}.png"
        page.get_pixmap(dpi=150).save(render)
        for q in scan_qr(render):
            q["page"] = pno
            qr_codes.append(q)

        items = []  # (y, x, kind, payload)

        for t in p["tables"]:
            rows = t.extract()
            tid = f"t{len(tables) + 1}"
            stats = table_stats(rows)
            tables.append({"id": tid, "page": pno, **stats})
            items.append((t.bbox[1], t.bbox[0], "table", (tid, rows)))

        for info in page.get_image_info(xrefs=True):
            xref = info.get("xref") or 0
            bbox = pymupdf.Rect(info["bbox"])
            if bbox.get_area() < page_area * 0.004 or info["width"] < 24 or info["height"] < 24:
                continue
            if xref and xref in xref_seen:
                xref_seen[xref]["pages"].append(pno)
                continue
            iid = f"i{len(images) + 1}"
            path = out / "images" / f"{iid}.png"
            try:
                if xref:
                    pix = pymupdf.Pixmap(doc, xref)
                    if pix.alpha or pix.n - pix.alpha > 3:
                        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
                    pix.save(path)
                else:
                    page.get_pixmap(dpi=150, clip=bbox).save(path)
            except Exception:
                page.get_pixmap(dpi=150, clip=bbox).save(path)
            entry = {"id": iid, "file": f"images/{iid}.png", "pages": [pno],
                     "width": info["width"], "height": info["height"],
                     "share_of_page": round(bbox.get_area() / page_area, 3),
                     "alt_text": None, "qr": scan_qr(path)}
            images.append(entry)
            if xref:
                xref_seen[xref] = entry
            items.append((bbox.y0, bbox.x0, "image", iid))

        for b in p["blocks"]:
            rect = pymupdf.Rect(b["bbox"])
            text = _join_lines(b["lines"])
            in_margin = rect.y0 < h * 0.10 or rect.y1 > h * 0.90
            norm = _norm_furniture(text)
            if in_margin and (furniture[norm] >= repeat_threshold or page_number_re.match(norm)):
                dropped_furniture[re.sub(r"\d+", "N", text)] += 1
                continue
            items.append((rect.y0, rect.x0, "text", (text, heading_level(b))))

        for ln in page.get_links():
            if ln.get("kind") == pymupdf.LINK_URI and ln.get("uri"):
                r = ln["from"]
                words = [w[4] for w in page.get_text("words")
                         if r.contains(pymupdf.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2))]
                anchor = " ".join(words)
                links.append({"page": pno, "anchor_text": anchor, **assess_url(ln["uri"])})

        if sum(len(" ".join(b["lines"])) for b in p["blocks"]) < 40:
            low_text_pages.append(pno)
        md.append(f"<!-- page {pno} -->")
        for _, _, kind, payload in sorted(items, key=lambda t: (round(t[0]), t[1])):
            if kind == "text":
                text, level = payload
                all_text.append(text)
                md.append(("#" * level + " " + text) if level else text)
            elif kind == "table":
                tid, rows = payload
                md.append(f"[[TABLE {tid}]]\n{md_table(rows)}\n[[/TABLE {tid}]]")
                all_text.append(" ".join(c or "" for r in rows for c in r))
            else:
                md.append(f"[[IMAGE {payload}]]")

    for e in images:
        e["repeats_on_pages"] = len(e["pages"])

    meta_title = (doc.metadata or {}).get("title") or ""
    text_blob = "\n".join(all_text)
    _bare_url_links(text_blob, links)
    return {
        "source_type": "pdf",
        "page_count": len(pages),
        "title_metadata": meta_title.strip(),
        "content_text": text_blob,
        "markdown": "\n\n".join(md),
        "images": images,
        "tables": tables,
        "links": links,
        "qr_codes": qr_codes,
        "dropped_running_text": [{"text": t, "times": n} for t, n in dropped_furniture.most_common()],
        "body_font_size": body_size,
        "pages_with_little_text": low_text_pages,
    }


def _join_lines(lines: list[str]) -> str:
    out = ""
    for line in lines:
        if out.endswith("-") and line[:1].islower():
            out = out[:-1] + line
        elif out:
            out += " " + line
        else:
            out = line
    return re.sub(r"\s+", " ", out).strip()


def _bare_url_links(text: str, links: list[dict]) -> None:
    known = {l["url"].rstrip("/") for l in links}
    for m in URL_RE.finditer(text):
        a = assess_url(m.group(0))
        if a["url"].rstrip("/") not in known:
            known.add(a["url"].rstrip("/"))
            links.append({"page": None, "anchor_text": "(bare URL in text)", **a})
    for m in EMAIL_RE.finditer(text):
        if "mailto:" + m.group(0) in known:
            continue
        known.add("mailto:" + m.group(0))
        links.append({"page": None, "anchor_text": "(email address)", "url": "mailto:" + m.group(0),
                      "spoken_form_basis": m.group(0), "typeable_guess": len(m.group(0)) <= 35, "reasons": []})


# --------------------------------------------------------------------------
# Everything pandoc reads
# --------------------------------------------------------------------------

def _office_title(src: Path) -> str:
    try:
        with zipfile.ZipFile(src) as z:
            xml = z.read("docProps/core.xml").decode("utf-8", "replace")
        m = re.search(r"<dc:title>(.*?)</dc:title>", xml, re.S)
        return m.group(1).strip() if m else ""
    except Exception:
        return ""


def extract_pandoc(src: Path, out: Path) -> dict:
    if not shutil.which("pandoc"):
        sys.exit("pandoc is required for non-PDF sources. Install it, or convert the file to PDF first.")
    media = out / "media"
    raw = subprocess.run(
        ["pandoc", str(src), "-t", "gfm", "--wrap=none", f"--extract-media={media}"],
        capture_output=True, text=True, encoding="utf-8", check=True,
    ).stdout
    meta = json.loads(subprocess.run(
        ["pandoc", str(src), "-t", "json"], capture_output=True, text=True, encoding="utf-8", check=True,
    ).stdout).get("meta", {})
    title = _office_title(src) or _meta_text(meta.get("title"))

    (out / "images").mkdir(parents=True, exist_ok=True)
    images, tables, links, qr_codes = [], [], [], []

    def image_sub(alt: str, target: str) -> str:
        target = target.split()[0].strip("<>")
        iid = f"i{len(images) + 1}"
        source_file = Path(target)
        entry = {"id": iid, "original": target, "alt_text": alt or None, "pages": [], "repeats_on_pages": 1}
        if source_file.exists():
            ext = source_file.suffix.lower()
            dest = out / "images" / f"{iid}{ext}"
            shutil.copyfile(source_file, dest)
            entry["file"] = f"images/{dest.name}"
            entry["viewable"] = ext in {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}
            if entry["viewable"]:
                entry["qr"] = scan_qr(dest)
                qr_codes.extend({"image": iid, **q} for q in entry["qr"])
            else:
                entry["note"] = f"{ext} is not a raster image; open the original document to see it"
        images.append(entry)
        return f"[[IMAGE {iid}]]"

    def html_img(m: re.Match) -> str:
        tag = m.group(0)
        src_attr = re.search(r'src="([^"]+)"', tag)
        alt_attr = re.search(r'alt="([^"]*)"', tag)
        return image_sub(alt_attr.group(1) if alt_attr else "", src_attr.group(1)) if src_attr else tag

    text = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)(\{[^}]*\})?", lambda m: image_sub(m.group(1), m.group(2)), raw)
    text = re.sub(r"<img\b[^>]*>", html_img, text)
    text = re.sub(
        r"<figure>\s*(.*?)\s*(?:<figcaption[^>]*>(.*?)</figcaption>)?\s*</figure>",
        lambda m: m.group(1) + (f"\nCaption: {re.sub(r'<[^>]+>', '', m.group(2)).strip()}" if m.group(2) else ""),
        text, flags=re.S,
    )

    # Struck-through text is usually deleted wording that was never removed.
    # Mark it so it can't be read by accident; the user decides.
    struck = []

    def strike_sub(m: re.Match) -> str:
        struck.append(re.sub(r"\s+", " ", m.group(1)).strip())
        return f"[[STRUCK s{len(struck)}: {struck[-1]}]]"

    text = re.sub(r"~~(.+?)~~", strike_sub, text, flags=re.S)

    # Wrap pipe tables and HTML tables in markers so they cannot be missed.
    # Promote paragraphs that are entirely bold (headings typed as bold text,
    # not Word heading styles) to headings, and drop empty bold runs.
    pseudo_headings = []
    blocks = re.split(r"\n{2,}", text)
    for i, block in enumerate(blocks):
        bare = re.sub(r"</?u>", "", block.strip())
        bold = re.fullmatch(r"\*\*(.*?)\*\*", bare, re.S)
        if bold and not bold.group(1).strip(" \\\n"):
            blocks[i] = ""
            continue
        if bold and "\n" not in bold.group(1).strip() and len(bold.group(1)) <= 120:
            heading = bold.group(1).strip()
            pseudo_headings.append(heading)
            blocks[i] = f"## {heading}"
            continue
        if re.match(r"^\|.*\|\s*\n\|[\s:|-]+\|", block) or block.lstrip().startswith("<table"):
            tid = f"t{len(tables) + 1}"
            if block.lstrip().startswith("<table"):
                rows = [re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", r, re.S)
                        for r in re.findall(r"<tr[^>]*>(.*?)</tr>", block, re.S)]
            else:
                rows = [[c.strip() for c in ln.strip().strip("|").split("|")]
                        for ln in block.splitlines() if not re.match(r"^\|[\s:|-]+\|$", ln.strip())]
            tables.append({"id": tid, **table_stats(rows)})
            blocks[i] = f"[[TABLE {tid}]]\n{block}\n[[/TABLE {tid}]]"
    text = "\n\n".join(b for b in blocks if b)

    for m in re.finditer(r"(?<!!)\[([^\]]+)\]\(([^)\s]+)\)", text):
        if m.group(2).startswith(("http", "www", "mailto:")):
            links.append({"page": None, "anchor_text": m.group(1), **assess_url(m.group(2))})
    plain = re.sub(r"\]\([^)]+\)", "]", text)
    _bare_url_links(plain, links)

    shutil.rmtree(media, ignore_errors=True)
    return {
        "source_type": src.suffix.lower().lstrip("."),
        "title_metadata": title,
        "content_text": plain,
        "markdown": text,
        "images": images,
        "tables": tables,
        "links": links,
        "qr_codes": qr_codes,
        "pseudo_headings": pseudo_headings,
        "struck_through": struck,
    }


def analysis_text(text: str) -> str:
    """Text with markup and extraction markers removed, for counting words, symbols and candidates."""
    text = re.sub(r"\[\[[^\]]*\]\]", " ", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\]\([^)]*\)", "]", text)
    text = re.sub(r"^\s*(#{1,6}|>|[-*+])\s+", "", text, flags=re.M)
    text = re.sub(r"^\|?[\s:|-]+\|?$", " ", text, flags=re.M)
    return re.sub(r"[*_~|\[\]]", " ", text)


def _meta_text(node) -> str:
    if not node:
        return ""
    if isinstance(node, dict):
        if node.get("t") == "Str":
            return node["c"]
        if node.get("t") == "Space":
            return " "
        return _meta_text(node.get("c"))
    if isinstance(node, list):
        return "".join(_meta_text(n) for n in node)
    return str(node) if isinstance(node, str) else ""


# --------------------------------------------------------------------------

PANDOC_EXT = {".docx": "docx", ".odt": "odt", ".epub": "epub", ".html": "html", ".htm": "html",
              ".md": "markdown", ".markdown": "markdown", ".rtf": "rtf", ".pptx": "pptx", ".txt": "markdown"}


def pandoc_reads(src: Path) -> bool:
    fmt = PANDOC_EXT.get(src.suffix.lower())
    if not fmt or not shutil.which("pandoc"):
        return False
    formats = subprocess.run(["pandoc", "--list-input-formats"], capture_output=True, text=True).stdout.split()
    return fmt in formats


def convert_to_pdf(src: Path, out: Path) -> Path:
    """For formats pandoc can't read (.pptx on older pandoc, .doc, .ppt), go through LibreOffice."""
    soffice = shutil.which("soffice") or next(
        (p for p in (r"C:\Program Files\LibreOffice\program\soffice.exe",
                     "/Applications/LibreOffice.app/Contents/MacOS/soffice") if Path(p).is_file()), None)
    if not soffice:
        sys.exit(f"Can't read {src.suffix} files here: pandoc doesn't support this format and LibreOffice isn't "
                 f"installed. Save the document as PDF (File > Save As > PDF) and run this on the PDF.")
    subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", str(out), str(src)],
                   check=True, capture_output=True)
    pdf = out / (src.stem + ".pdf")
    if not pdf.is_file():
        sys.exit(f"LibreOffice could not convert {src.name} to PDF. Save it as PDF manually and try again.")
    print(f"  converted {src.name} to PDF with LibreOffice")
    return pdf


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    src, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    if not src.is_file():
        sys.exit(f"Source not found: {src}")
    out.mkdir(parents=True, exist_ok=True)

    original = src
    if src.suffix.lower() != ".pdf" and not pandoc_reads(src):
        src = convert_to_pdf(src, out)
    result = extract_pdf(src, out) if src.suffix.lower() == ".pdf" else extract_pandoc(src, out)

    first_heading = re.search(r"^#\s+(.+)$", result["markdown"], re.M)
    text = analysis_text(result.pop("content_text"))
    (out / "content.md").write_text(result.pop("markdown") + "\n", encoding="utf-8")

    inventory = {
        "source": str(original),
        "title_candidates": list(dict.fromkeys(
            t.strip() for t in [result.get("title_metadata"), first_heading and first_heading.group(1)] if t)),
        "language_guess": guess_language(text),
        "word_count": len(re.findall(r"\w+", text)),
        "estimated_minutes": round(len(re.findall(r"\w+", text)) / 150, 1),
        **result,
        "pronunciation_candidates": pronunciation_candidates(text),
        "symbols_found": symbols_found(text),
        "qr_decoder_available": zxingcpp is not None,
    }
    (out / "inventory.json").write_text(json.dumps(inventory, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Wrote {out / 'content.md'} and {out / 'inventory.json'}")
    print(f"  language guess: {inventory['language_guess']}; title candidates: {inventory['title_candidates']}")
    print(f"  {len(inventory['images'])} images, {len(inventory['tables'])} tables, "
          f"{len(inventory['links'])} links, {len(inventory['qr_codes'])} QR codes, "
          f"{len(inventory['pronunciation_candidates'])} pronunciation candidates")
    if inventory.get("struck_through"):
        print(f"  WARNING: {len(inventory['struck_through'])} struck-through passage(s), marked [[STRUCK ...]] in "
              "content.md. Probably deleted wording: ask the user whether to omit them.")
    if inventory.get("pseudo_headings"):
        print(f"  NOTE: {len(inventory['pseudo_headings'])} bold paragraphs were promoted to '## ' headings. "
              "Check them and set the real levels.")
    if inventory.get("pages_with_little_text"):
        print(f"  WARNING: pages {inventory['pages_with_little_text']} have almost no extractable text. If they are "
              "scanned or image-only, read them from the page renders (or OCR the PDF first).")
    if zxingcpp is None:
        print("  WARNING: zxing-cpp is not installed, so QR codes were not decoded (pip install zxing-cpp pillow)")


if __name__ == "__main__":
    main()
