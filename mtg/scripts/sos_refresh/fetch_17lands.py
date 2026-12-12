"""Fetch SOS card data from 17Lands JSON API and save as CSV.

The 17Lands page at https://www.17lands.com/card_data?expansion=SOS&format=PremierDraft
backs onto a public JSON endpoint. We hit that directly instead of automating a
browser, which is faster, more reliable, and avoids any browser dependencies.

Output CSV matches byte-for-byte the format of CSVs the user manually exported
from the 17Lands "Export Data" button:
  - UTF-8 with BOM
  - LF line endings
  - All fields quoted
  - 19 columns in the documented order
  - Empty cells for cards with insufficient sample size
"""

from __future__ import annotations

import csv
import io
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

from . import config


CSV_HEADERS = [
    "Name", "Color", "Rarity", "# Seen", "ALSA", "# Picked", "ATA",
    "# GP", "% GP", "GP WR", "# OH", "OH WR", "# GD", "GD WR",
    "# GIH", "GIH WR", "# GNS", "GNS WR", "IIH",
]

RARITY_MAP = {"mythic": "M", "rare": "R", "uncommon": "U", "common": "C"}


def _fmt_int(v) -> str:
    if v is None:
        return ""
    return str(int(v))


def _fmt_float2(v) -> str:
    """Two decimal places, e.g. 1.75. Empty if None."""
    if v is None:
        return ""
    return f"{v:.2f}"


def _fmt_pct1(v) -> str:
    """Format a 0-1 fraction as 'XX.X%'. Empty if None."""
    if v is None:
        return ""
    return f"{v * 100:.1f}%"


def _fmt_pp1(v) -> str:
    """Format a 0-1 fraction as 'X.Xpp' (percentage points). Empty if None."""
    if v is None:
        return ""
    return f"{v * 100:.1f}pp"


def _row_from_json(card: dict) -> list[str]:
    """Convert one JSON card object into a list of CSV cells (strings)."""
    return [
        card.get("name", ""),
        card.get("color", ""),
        RARITY_MAP.get(card.get("rarity", ""), card.get("rarity", "")),
        _fmt_int(card.get("seen_count")),
        _fmt_float2(card.get("avg_seen")),
        _fmt_int(card.get("pick_count")),
        _fmt_float2(card.get("avg_pick")),
        _fmt_int(card.get("game_count")),
        _fmt_pct1(card.get("play_rate")),
        _fmt_pct1(card.get("win_rate")),
        _fmt_int(card.get("opening_hand_game_count")),
        _fmt_pct1(card.get("opening_hand_win_rate")),
        _fmt_int(card.get("drawn_game_count")),
        _fmt_pct1(card.get("drawn_win_rate")),
        _fmt_int(card.get("ever_drawn_game_count")),
        _fmt_pct1(card.get("ever_drawn_win_rate")),
        _fmt_int(card.get("never_drawn_game_count")),
        _fmt_pct1(card.get("never_drawn_win_rate")),
        _fmt_pp1(card.get("drawn_improvement_win_rate")),
    ]


def _build_url(expansion: str, fmt: str, start_date: str) -> str:
    # 17Lands' new /api/card_data endpoint (2026-07) takes event_type +
    # time_period instead of format + start_date. start_date is kept in the
    # signature so callers/config stay unchanged, but ALL_TIME supersedes it
    # (our start dates were the sets' release dates, i.e. all-time anyway).
    del start_date
    qs = urllib.parse.urlencode({
        "expansion": expansion,
        "event_type": fmt,
        "time_period": "ALL_TIME",
    })
    return f"{config.LANDS_API_URL}?{qs}"


# Characters no real card name/color/rarity contains (0 hits across 112k rows of
# every export on disk, 2026-10-25) but which would let a bad upstream value break
# out of the HTML/JS this data is spliced into. The daily Action publishes these
# files unreviewed, so a hit stops the refresh for that set instead.
_UNSAFE_TEXT_RE = re.compile(r'[<>"`\\\x00-\x1f\x7f  ]')

# Same minus the double quote, for card NAMES on the quiz-data path only
# (2026-12-09, user OK): Star Trek has `Dr. Leonard "Bones" McCoy`, and the strict
# check kept TRK out of the quiz. That path is safe with quotes: quiz_data.py
# writes names with json.dumps and the quiz pages render them through React.
# The SOS/MSH/HOB pages splice names into innerHTML, so they stay strict.
_UNSAFE_NAME_QUOTES_OK_RE = re.compile(_UNSAFE_TEXT_RE.pattern.replace('"', ''))


def _check_text_fields(cards: list[dict], url: str, allow_quotes_in_names: bool = False) -> None:
    for card in cards:
        for field in ("name", "color", "rarity"):
            v = card.get(field)
            rx = (_UNSAFE_NAME_QUOTES_OK_RE if allow_quotes_in_names and field == "name"
                  else _UNSAFE_TEXT_RE)
            if isinstance(v, str) and rx.search(v):
                raise ValueError(
                    f"Refusing 17Lands data from {url}: {field} {v!r} contains "
                    "characters no card name should (possible HTML/script injection)")


def _fetch_json(url: str, timeout: int = 60, attempts: int = 3,
                allow_quotes_in_names: bool = False) -> list[dict]:
    """GET a 17Lands card-data URL. Retries transient failures (network errors,
    timeouts, 429/5xx, a non-JSON body such as a Cloudflare challenge page) with
    backoff, and checks the response is a list of card objects before returning,
    so a changed or broken endpoint fails loudly instead of yielding bad data."""
    last_exc: Exception | None = None
    for attempt in range(attempts):
        if attempt:
            time.sleep(5 * 3 ** (attempt - 1))  # 5 s, then 15 s
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                payload = json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code == 429 or exc.code >= 500:
                continue
            raise
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
            last_exc = exc
            continue
        # New endpoint wraps the card list: {"data": [...]}. Old endpoint returned
        # a bare list; accept both so a rollback of LANDS_API_URL keeps working.
        cards = payload.get("data") if isinstance(payload, dict) else payload
        if not isinstance(cards, list) or not all(isinstance(c, dict) and "name" in c for c in cards):
            raise ValueError(f"Unexpected 17Lands response shape from {url}")
        _check_text_fields(cards, url, allow_quotes_in_names)
        return cards
    raise RuntimeError(f"17Lands fetch failed after {attempts} attempts: {last_exc}")


def _build_csv_text(cards: list[dict]) -> str:
    """Render the list of card dicts as a CSV string in the exact 17Lands format."""
    buf = io.StringIO(newline="")
    # csv.QUOTE_ALL makes every field quoted, matching 17Lands export style.
    writer = csv.writer(buf, quoting=csv.QUOTE_ALL, lineterminator="\n")
    writer.writerow(CSV_HEADERS)
    for card in cards:
        writer.writerow(_row_from_json(card))
    return buf.getvalue()


def _make_filename(prefix: str = "SOS", now: datetime | None = None) -> str:
    """Filename pattern matches the user's preferred convention:
        <PREFIX> card-ratings-YYYY-MM-DD THHMM.csv
    e.g. "SOS card-ratings-2026-05-02 T1553.csv" or "MSH card-ratings-...".
    """
    now = now or datetime.now()
    return f"{prefix} card-ratings-{now:%Y-%m-%d} T{now:%H%M}.csv"


def images_sidecar_filename(csv_filename: str) -> str:
    """Derive the images-sidecar filename from a card-ratings CSV filename.

    Same basename, "card-ratings" -> "card-images", ".csv" -> ".json", e.g.
        "SOS card-ratings-2026-07-11 T1200.csv" -> "SOS card-images-2026-07-11 T1200.json"

    Exposed (no leading underscore) because quiz_updater.py also uses this
    transform to locate the sidecar for an arbitrary CSV path.
    Raises ValueError if csv_filename doesn't match the expected pattern
    (e.g. a user-downloaded CSV with a different name).
    """
    if not csv_filename.endswith('.csv'):
        raise ValueError(f"Expected a .csv filename, got: {csv_filename!r}")
    stem = csv_filename[:-4]
    if 'card-ratings' not in stem:
        raise ValueError(f"Expected 'card-ratings' in filename, got: {csv_filename!r}")
    return stem.replace('card-ratings', 'card-images', 1) + '.json'


# Matches the Scryfall image UUID out of a cards.scryfall.io URL, e.g.
#   https://cards.scryfall.io/normal/front/7/5/75961d36-acf6-425f-9698-0bf52af74f31.jpg?1775937223
# or out of 17Lands' own mirror of it (seen from TRK, 2026-12), same Scryfall id:
#   https://cards.17landscapes.com/display/front/0/2/02080f42-863a-471b-992b-67e35ef1b7b7.webp?1786005780
# Matching only .jpg left TRK with an empty sidecar, so no images on the pack quiz.
_IMAGE_UUID_RE = re.compile(
    r'/([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})\.(?:jpg|webp)'
)


def _extract_images(cards: list[dict]) -> dict[str, str]:
    """Map card name -> bare Scryfall image UUID, parsed from each card's 'url'.
    Skips cards with a missing/empty url or a url that doesn't match the expected
    cards.scryfall.io pattern."""
    images: dict[str, str] = {}
    for card in cards:
        name = card.get("name")
        url = card.get("url")
        if not name or not url:
            continue
        m = _IMAGE_UUID_RE.search(url)
        if not m:
            continue
        images[name] = m.group(1)
    return images


def fetch_and_save(
    output_dir: Path | None = None,
    start_date: str | None = None,
    expansion: str | None = None,
    fmt: str | None = None,
    allow_quotes_in_names: bool = False,
) -> Path:
    """Download 17Lands data for one expansion and save as CSV. Returns the saved Path.

    The CSV filename is prefixed with the expansion code (e.g. "MSH card-ratings-..."),
    matching the set-prefixed convention used across mtg/shared-data/17lands exports/.
    allow_quotes_in_names: only refresh_quiz_data.py passes True (see
    _UNSAFE_NAME_QUOTES_OK_RE); every page-splicing caller keeps the strict check.
    """
    output_dir = output_dir or config.LANDS_EXPORTS_DIR
    start_date = start_date or config.SOS_START_DATE
    expansion = expansion or config.SOS_EXPANSION
    fmt = fmt or config.SOS_FORMAT

    output_dir.mkdir(parents=True, exist_ok=True)

    url = _build_url(expansion, fmt, start_date)
    print(f"Fetching: {url}")

    cards = _fetch_json(url, allow_quotes_in_names=allow_quotes_in_names)
    print(f"  Got {len(cards)} cards")

    csv_text = _build_csv_text(cards)
    # Match the user's manually-exported format exactly: no trailing newline.
    csv_text = csv_text.rstrip("\n")
    # UTF-8 BOM + LF line endings to match the user's manually-exported files exactly.
    csv_bytes = b"\xef\xbb\xbf" + csv_text.encode("utf-8")
    images = _extract_images(cards)

    # Reuse the newest saved export for this set when 17Lands' data has not
    # changed (2026-12-09). Before, every daily run wrote a new CSV + sidecar
    # pair even when byte-identical, and the consumers then bumped versions and
    # changelogs for no new data. Names sort by date and time
    # ("<SET> card-ratings-YYYY-MM-DD THHMM.csv"), checkout mtimes do not.
    previous = sorted(output_dir.glob(f"{expansion} card-ratings-*.csv"), key=lambda p: p.name)
    if previous and previous[-1].read_bytes() == csv_bytes:
        out_path = previous[-1]
        print(f"  Unchanged since {out_path.name} - reusing it, no new file written")
        images_path = output_dir / images_sidecar_filename(out_path.name)
        # Also rewrite a sidecar an older run left empty (the .jpg-only regex above).
        if not images_path.exists() or (images and images_path.read_text(encoding="utf-8").strip() in ("", "{}")):
            images_path.write_text(json.dumps(images, ensure_ascii=False, sort_keys=True),
                                   encoding="utf-8")
        return out_path

    out_path = output_dir / _make_filename(prefix=expansion)
    with open(out_path, "wb") as f:
        f.write(csv_bytes)

    print(f"  Saved: {out_path.name}")

    # Sidecar: name -> bare Scryfall image UUID, same timestamp/name base as the CSV.
    images_path = output_dir / images_sidecar_filename(out_path.name)
    images_json = json.dumps(images, ensure_ascii=False, sort_keys=True)
    images_path.write_text(images_json, encoding="utf-8")
    print(f"  Saved images sidecar: {images_path.name} ({len(images)} cards)")

    return out_path


if __name__ == "__main__":
    fetch_and_save()
