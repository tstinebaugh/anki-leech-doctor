# Bundled data sources

The application code in this repository is MIT licensed (see `LICENSE`).
The kanji datasets below come from third parties and keep their own licenses.
The conversion steps are listed so the files can be reproduced.

## `kanjidic_data.json`

English meanings, on- and kun-readings, frequency rank and school grade for 12,633 kanji, used
by meaning-first mnemonics: a meaning for kanji that aren't in the learner's RTK deck, and
splitting a word's reading over its kanji (`kanjidic.py`).

- **Source:** KANJIDIC2 (`kanjidic2.xml.gz`), database version 2026-340 (created 2026-12-06),
  from the [KANJIDIC Project](https://www.edrdg.org/wiki/index.php/KANJIDIC_Project).
- **Copyright:** James William Breen and the
  [Electronic Dictionary Research and Development Group](https://www.edrdg.org/) (EDRDG).
- **License:** **Creative Commons Attribution-ShareAlike 4.0 (CC BY-SA 4.0)**, under the
  EDRDG's [licence statement](https://www.edrdg.org/edrdg/licence.html). `kanjidic_data.json`
  is an adaptation of KANJIDIC2 and is distributed under the same licence. The share-alike
  condition covers this data file only. The application code that reads it stays MIT.
- **Not included:** the SKIP codes and every other field. The SKIP codes have their own
  non-commercial licence.
- **Conversion:** [`scripts/build_kanjidic.py`](scripts/build_kanjidic.py) rebuilds the file:
  - keeps each kanji's English meanings (entries without `m_lang`), `ja_on` and `ja_kun` readings, `freq` and `grade`;
  - keeps only kanji that have at least one of those;
  - writes the KANJIDIC2 version and this notice into the file's `source` key.
- **Updates:** the licence asks software that bundles the data to have a way to keep it
  current. Run `python scripts/build_kanjidic.py` (it downloads the current file) and commit
  the result.

## `kanji_ids_data.json`

Ideographic Description Sequences (IDS) for 27,584 CJK characters, used to break
kanji into components for the visual-similarity part of the Collision Radar.

- **Source:** `ids_lv1.txt` from [yi-bai/ids](https://github.com/yi-bai/ids) by Yi Bai,
  commit `2597437` (2026-10-31).
- **License:** **MIT**, Copyright (c) 2021 Yi Bai. Same terms as the MIT text quoted for
  `kanji_similar.json` below.
- **Conversion:** [`scripts/build_kanji_ids.py`](scripts/build_kanji_ids.py) rebuilds the file:
  - keeps CJK Unified Ideographs (U+4E00–U+9FFF) and Extension A (U+3400–U+4DBF);
  - picks the Japanese (`J`) form where one is marked, else the default form;
  - strips variant notes in `()`, `[]` and `{}`, and writes unencoded parts as `#`;
  - keeps the 214 Kangxi radicals (木, 口, 日, ...) whole.

Earlier versions of this repository used CJKVI-IDS (derived from CHISE IDS, GPL-2.0-or-later).
It was replaced so every bundled file is under a permissive license.

## `kanji_similar.json`

Look-alike kanji for 2,902 characters (e.g. 鳥/烏, 日/白, 大/犬), used by the Collision Radar.

- **Source:** [siikamiika/similar-kanji](https://github.com/siikamiika/similar-kanji),
  files `kanji.tgz_similars.ut8` and `book-similars.txt`.
- **License:** **MIT**, Copyright (c) 2017 siikamiika:

  > Permission is hereby granted, free of charge, to any person obtaining a copy of this
  > software and associated documentation files (the "Software"), to deal in the Software
  > without restriction, including without limitation the rights to use, copy, modify,
  > merge, publish, distribute, sublicense, and/or sell copies of the Software, and to
  > permit persons to whom the Software is furnished to do so, subject to the following
  > conditions:
  >
  > The above copyright notice and this permission notice shall be included in all copies
  > or substantial portions of the Software.
  >
  > THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED,
  > INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A
  > PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT
  > HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF
  > CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE
  > OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

- **Upstream note:** the similar-kanji project started from `kanji.tgz_similars.ut8` in
  [My JWPce](http://ppcenter.webou.net/my_jwpce/), whose page says its look-alike list was
  taken from kanji.free.fr. `book-similars.txt` has no stated origin. Neither upstream
  states a license.
- **Conversion:** each line of `kanji.tgz_similars.ut8` (`kanji/similar/similar/…/`) and each
  group in `book-similars.txt` was turned into pairs of single characters, made symmetric
  (if A lists B, B lists A), and saved as `{kanji: [sorted look-alikes]}`.

If you maintain one of these datasets and want the attribution changed, please open an issue.
