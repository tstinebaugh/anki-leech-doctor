"""Rebuilds kanjidic_data.json from KANJIDIC2 (EDRDG, CC BY-SA 4.0).

Usage:  python scripts/build_kanjidic.py [path/to/kanjidic2.xml.gz]

Without a path it downloads the current kanjidic2.xml.gz from the EDRDG. The licence asks
for a way to keep the data up to date: run this again to refresh it.
Source and licence details: DATA_SOURCES.md.

Kept per kanji: English meanings, on and kun readings, frequency rank and school grade.
Nothing else is copied; in particular not the SKIP codes, which have a separate
non-commercial licence.
"""
import gzip
import io
import json
import os
import sys
import urllib.request
import xml.etree.ElementTree as ET

URL = "https://www.edrdg.org/kanjidic/kanjidic2.xml.gz"
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "kanjidic_data.json")
LICENCE = ("KANJIDIC2 by the Electronic Dictionary Research and Development Group (EDRDG), "
           "https://www.edrdg.org/edrdg/licence.html, CC BY-SA 4.0. Extract: meanings, readings, "
           "frequency and grade only.")


def read_source(path: str) -> bytes:
    if path:
        with open(path, "rb") as f:
            raw = f.read()
    else:
        with urllib.request.urlopen(URL, timeout=120) as resp:
            raw = resp.read()
    return gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw


def main() -> None:
    xml = read_source(sys.argv[1] if len(sys.argv) > 1 else "")
    header, kanji = {}, {}
    for _, el in ET.iterparse(io.BytesIO(xml), events=("end",)):
        if el.tag in ("file_version", "database_version", "date_of_creation"):
            header[el.tag] = (el.text or "").strip()
        if el.tag != "character":
            continue
        literal = el.findtext("literal")
        entry = {}
        meanings = [m.text.strip() for m in el.iter("meaning") if m.text and not m.get("m_lang")]
        on = [r.text.strip() for r in el.iter("reading") if r.get("r_type") == "ja_on" and r.text]
        kun = [r.text.strip() for r in el.iter("reading") if r.get("r_type") == "ja_kun" and r.text]
        if meanings:
            entry["m"] = meanings
        if on:
            entry["on"] = on
        if kun:
            entry["kun"] = kun
        for tag, key in (("freq", "f"), ("grade", "g")):
            value = el.findtext(f"misc/{tag}")
            if value and value.isdigit():
                entry[key] = int(value)
        if literal and ("m" in entry or "on" in entry or "kun" in entry):
            kanji[literal] = entry
        el.clear()

    out = {"source": {"licence": LICENCE, **header}, "kanji": dict(sorted(kanji.items()))}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    print(f"Wrote {len(kanji):,} kanji (KANJIDIC2 {header.get('database_version', '?')}) to {OUT}")


if __name__ == "__main__":
    main()
