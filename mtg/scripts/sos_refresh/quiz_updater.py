#!/usr/bin/env python3
"""
quiz_updater.py — Regenerate a set's <SET>_CARDS array and metadata in the quiz.

Single responsibility: given a set code, a new 17Lands CSV and a data date string,
replace the <SET>_CARDS JS array in quiz-beta.html and patch
SET_CONFIG.<SET>.dataDate / dataTimestamp, QUIZ_VERSION, LAST_UPDATE, and the changelog.

The module is set-agnostic: pass set_code='SOS' (default) or set_code='MSH'. Per-set
paths (Scryfall snapshot, types mapping) come from config.SET_REFRESH[set_code].

Public API:
    update_quiz(quiz_html_path, new_csv_path, new_data_date, dry_run=False,
                set_code='SOS') -> dict
"""

import json
import re
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from sos_refresh.csv_loader import load_sos_csv
from sos_refresh import config
from sos_refresh.fetch_17lands import images_sidecar_filename
from sos_refresh.underover_updater import increment_version


# ---------------------------------------------------------------------------
# Type resolution helpers
# ---------------------------------------------------------------------------

def _load_types(set_code: str) -> dict:
    """Load the set's types-mapping.json -> {card_name: type_line}, if configured.
    Returns {} when no mapping file is configured or present (e.g. MSH)."""
    p = config.SET_REFRESH.get(set_code, {}).get('types_mapping')
    if p and Path(p).exists():
        return json.loads(Path(p).read_text(encoding='utf-8'))
    return {}


def _load_scryfall_reference(set_code: str) -> dict:
    """Load the set's Scryfall snapshot -> {card_name: card_obj}.

    Handles the three shapes we store snapshots in:
      - a bare list of card objects,
      - {"cards": [...]} (the fetch-*-cards.js snapshot shape, used by MSH),
      - {name: card_obj} already keyed by name.
    For double-faced cards ("Front // Back") the front-face name is also registered
    as a key, because 17Lands reports DFCs under the front-face name only.
    Returns {} if the snapshot file is absent (CI falls back to embedded types).
    """
    p = config.SET_REFRESH.get(set_code, {}).get('scryfall_reference')
    if not p or not Path(p).exists():
        return {}
    raw = json.loads(Path(p).read_text(encoding='utf-8'))

    if isinstance(raw, dict) and 'cards' in raw:
        cards = raw['cards']
    elif isinstance(raw, list):
        cards = raw
    else:
        # Already a {name: card_obj} dict
        cards = list(raw.values())

    ref: dict = {}
    for card in cards:
        name = card.get('name')
        if not name:
            continue
        ref[name] = card
        # 17Lands uses the front-face name for DFCs; register it too.
        if ' // ' in name:
            ref.setdefault(name.split(' // ')[0], card)
    return ref


def _extract_cards_array_block(html: str, set_code: str) -> str:
    """Return the raw text between 'const <SET>_CARDS = [' and its matching ']',
    or '' if the array isn't present in html. Shared by _extract_existing_types
    and _extract_existing_imgs so both tolerate whatever extra fields (e.g. img)
    the per-card object literals happen to contain."""
    m = re.search(rf'const {set_code}_CARDS\s*=\s*\[', html)
    if not m:
        return ''
    start = m.end()
    # Find the end of the array (bracket-balanced)
    depth = 1
    pos = start
    while pos < len(html) and depth > 0:
        ch = html[pos]
        if ch == '[':
            depth += 1
        elif ch == ']':
            depth -= 1
        pos += 1
    return html[start:pos]


def _extract_existing_types(html: str, set_code: str) -> dict:
    """
    Parse <SET>_CARDS from the HTML to build {name: type} fallback dict.
    Matches both double-quoted and single-quoted object literals.
    """
    types = {}
    block = _extract_cards_array_block(html, set_code)
    if not block:
        return types

    name_re = re.compile(r'name:\s*"((?:[^"\\]|\\.)*)"')
    type_re = re.compile(r'type:\s*"((?:[^"\\]|\\.)*)"')

    for obj_match in re.finditer(r'\{[^{}]*\}', block):
        obj = obj_match.group()
        nm = name_re.search(obj)
        tp = type_re.search(obj)
        if nm:
            types[nm.group(1)] = tp.group(1) if tp else ''

    return types


def _extract_existing_imgs(html: str, set_code: str) -> dict:
    """
    Parse <SET>_CARDS from the HTML to build {name: uuid} fallback dict, mirroring
    _extract_existing_types. Only cards with a non-empty existing 'img: "..."'
    field are included.
    """
    imgs = {}
    block = _extract_cards_array_block(html, set_code)
    if not block:
        return imgs

    name_re = re.compile(r'name:\s*"((?:[^"\\]|\\.)*)"')
    img_re = re.compile(r'img:\s*"((?:[^"\\]|\\.)*)"')

    for obj_match in re.finditer(r'\{[^{}]*\}', block):
        obj = obj_match.group()
        nm = name_re.search(obj)
        im = img_re.search(obj)
        if nm and im and im.group(1):
            imgs[nm.group(1)] = im.group(1)

    return imgs


def _images_sidecar_path(csv_path: Path) -> Path | None:
    """Return the expected images-sidecar Path for a card-ratings CSV path
    (same directory; name transform via fetch_17lands.images_sidecar_filename).
    Returns None if csv_path's name doesn't match the expected pattern (e.g. a
    user-downloaded CSV, which never has a sidecar)."""
    try:
        return csv_path.with_name(images_sidecar_filename(csv_path.name))
    except ValueError:
        return None


def _load_images_sidecar(csv_path: Path) -> dict:
    """Load the {name: uuid} images sidecar for a given CSV path. Returns {}
    if there is no matching sidecar file (e.g. user-downloaded CSVs) or if it
    fails to parse."""
    sidecar_path = _images_sidecar_path(csv_path)
    if not sidecar_path or not sidecar_path.exists():
        return {}
    try:
        data = json.loads(sidecar_path.read_text(encoding='utf-8'))
    except (json.JSONDecodeError, OSError):
        return {}
    if not isinstance(data, dict):
        return {}
    # csv_loader drops double quotes from names (TRK's `Dr. Leonard "Bones"
    # McCoy` comes out as `Dr. Leonard Bones McCoy`), but the sidecar keeps
    # 17Lands' name. Add the quote-free spelling so the image still matches.
    for name, uuid in list(data.items()):
        if '"' in name:
            data.setdefault(name.replace('"', ''), uuid)
    return data


def _resolve_img(name: str, sidecar: dict, existing_imgs: dict, scryfall: dict) -> str:
    """
    Img (Scryfall UUID) fallback chain:
      1. images sidecar (freshest — from the same 17Lands fetch as this CSV)
      2. existing quiz HTML img
      3. scryfall reference card object's id (checks both 'id' and 'scryfall_id'
         keys, since snapshot shapes vary across sets)
      4. '' (unresolved; omitted from emitted JS)
    """
    if sidecar.get(name):
        return sidecar[name]
    if existing_imgs.get(name):
        return existing_imgs[name]
    card = scryfall.get(name)
    if card:
        img_id = card.get('id') or card.get('scryfall_id')
        if img_id:
            return img_id
    return ''


def _resolve_type(name: str, types_map: dict, scryfall: dict, existing: dict) -> str:
    """
    Type fallback chain matching generate-card-data.js:
      1. <set>-types-mapping.json
      2. scryfall snapshot (type_line or type)
      3. existing quiz HTML types
      4. empty string (+ warning)
    """
    if name in types_map:
        return types_map[name]
    if name in scryfall:
        card = scryfall[name]
        t = card.get('type_line') or card.get('type') or ''
        if t:
            return t
    if name in existing:
        t = existing[name]
        if t:
            return t
    # No type found
    print(f"WARNING: No type found for {name}")
    return ''


SCRYFALL_COLLECTION_URL = "https://api.scryfall.com/cards/collection"


# Extra per-card fields the quiz pages use that 17Lands doesn't supply:
# num/printSet (collector number + Scryfall set of the img printing, for the
# grading "Set Order" mode) and altImg (OM1's Omenpaths print). Carried over
# from the existing array so a refresh never drops them.
_EXTRA_FIELDS = ('num', 'printSet', 'altImg', 'imgV', 'altImgV')
# Callers that refresh these themselves (the local quiz build) switch this off.
REFRESH_SCRYFALL_EXTRAS = True


def _extract_existing_extras(html: str, set_code: str) -> dict:
    extras = {}
    block = _extract_cards_array_block(html, set_code)
    if not block:
        return extras
    name_re = re.compile(r'name:\s*"((?:[^"\\]|\\.)*)"')
    for obj_match in re.finditer(r'\{[^{}]*\}', block):
        obj = obj_match.group()
        nm = name_re.search(obj)
        if not nm:
            continue
        found = {}
        for field in _EXTRA_FIELDS:
            m = re.search(field + r':\s*"((?:[^"\\]|\\.)*)"', obj)
            if m:
                found[field] = m.group(1)
        if found:
            extras[nm.group(1)] = found
    return extras


def _refresh_scryfall_extras(cards: list[dict]) -> None:
    """Collector number, set and image version (imgV, the ?NNN on Scryfall's
    image URL) for every card with an img. Refreshed every run because the
    version changes when Scryfall replaces a scan - an unversioned CDN URL can
    keep serving the old one (e.g. a Japanese placeholder). Best effort: a
    failure keeps the carried-over values rather than failing the refresh."""
    missing = [c for c in cards if c.get('img')]
    for i in range(0, len(missing), 75):
        batch = missing[i:i + 75]
        body = json.dumps({"identifiers": [{"id": c['img']} for c in batch]}).encode()
        req = urllib.request.Request(SCRYFALL_COLLECTION_URL, data=body, headers={
            "Content-Type": "application/json", "Accept": "application/json",
            "User-Agent": "MTG-draft-sets-quiz-updater/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                found = json.loads(resp.read()).get('data', [])
        except Exception as exc:  # noqa: BLE001 - never fail the daily refresh on this
            print(f"WARNING: Scryfall number/image-version lookup failed ({exc})")
            break
        by_id = {d.get('id'): d for d in found}
        for c in batch:
            d = by_id.get(c['img'])
            if d and d.get('collector_number'):
                c['num'] = d['collector_number']
                c['printSet'] = d.get('set', '')
                uris = d.get('image_uris') or ((d.get('card_faces') or [{}])[0].get('image_uris') or {})
                ver = re.search(r'\?(\d+)$', uris.get('normal', ''))
                if ver:
                    c['imgV'] = ver.group(1)
        time.sleep(0.1)


def _fill_missing_types(cards: list[dict]) -> None:
    """Last resort for cards no local source could type: look the type line up
    on Scryfall by the card's image id (the id in the 17Lands images sidecar is
    the Scryfall card id). A blank type hides a card from every Type filter,
    which is how 519 cards in older sets ended up untyped. Best effort: a network
    failure leaves the blanks (with a warning) rather than failing the refresh."""
    missing = [c for c in cards if not c['type'] and c.get('img')]
    for i in range(0, len(missing), 75):
        batch = missing[i:i + 75]
        body = json.dumps({"identifiers": [{"id": c['img']} for c in batch]}).encode()
        req = urllib.request.Request(SCRYFALL_COLLECTION_URL, data=body, headers={
            "Content-Type": "application/json", "Accept": "application/json",
            "User-Agent": "MTG-draft-sets-quiz-updater/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                found = json.loads(resp.read()).get('data', [])
        except Exception as exc:  # noqa: BLE001 - never fail the daily refresh on this
            print(f"WARNING: Scryfall type lookup failed ({exc})")
            break
        type_by_id = {d.get('id'): d.get('type_line', '') for d in found}
        for c in batch:
            c['type'] = type_by_id.get(c['img'], '') or c['type']
        time.sleep(0.1)  # Scryfall asks for 50-100 ms between requests
    for c in cards:
        if not c['type']:
            print(f"WARNING: {c['name']} still has no type (hidden from Type filters)")


# ---------------------------------------------------------------------------
# JS array formatting
# ---------------------------------------------------------------------------

def _format_card_js(card: dict, set_code: str, extended: bool = False) -> str:
    """
    Format one card dict as a JS object literal matching the existing <SET>_CARDS style:
      {name: "...", color: "...", type: "...", rarity: "...", gihWr: X.X, alsa: X.XX, set: "<SET>"}
    When card['img'] is a resolved Scryfall UUID, an 'img: "<uuid>", ' field is inserted
    right before 'set: "..."'; when unresolved (falsy), the field is omitted entirely.

    extended=True (pack page): gihWr may be None -> emitted as null; adds
    'gihN: <int>' after alsa on every card, and 'gpWr'/'gpN' auxiliary stats on
    GIH-suppressed cards where 17Lands still serves a Games Played win rate.
    """
    def js_str(s: str) -> str:
        # Escape backslash and double-quotes; leave apostrophes as-is (JS double-quoted string).
        # '<' too, so no value can close the inline <script> it is spliced into, plus the
        # line breaks a JS string literal cannot hold. Real card names contain none of these.
        return (s.replace('\\', '\\\\').replace('"', '\\"').replace('<', '\\u003c')
                 .replace('\n', '\\n').replace('\r', '\\r')
                 .replace('\u2028', '\\u2028').replace('\u2029', '\\u2029'))

    name = js_str(card['name'])
    color = js_str(card['color'])
    type_ = js_str(card['type'])
    rarity = js_str(card['rarity'])
    img = card.get('img') or ''

    gih_wr = card['gihWr']
    alsa = card['alsa']

    # Format matching existing: e.g. 51.4, 5.71; strip a trailing ".0" like the file does.
    # None -> null (extended mode only; classic targets never receive None here).
    if gih_wr is None:
        gih_str = "null"
    else:
        gih_str = f"{gih_wr:.1f}"
        if gih_str.endswith('.0'):
            gih_str = gih_str[:-2]

    # None -> JS null: 17Lands reports no ALSA for special-slot cards; the
    # quiz pages guard with `c.alsa != null` (a 0.00 would read as best-possible).
    alsa_str = f"{alsa:.2f}" if alsa is not None else "null"

    extra = ''
    if extended:
        extra = f'gihN: {int(card.get("gihN") or 0)}, '
        if gih_wr is None and card.get('gpWr') is not None:
            gp_str = f"{card['gpWr']:.1f}"
            if gp_str.endswith('.0'):
                gp_str = gp_str[:-2]
            extra += f'gpWr: {gp_str}, gpN: {int(card.get("gpN") or 0)}, '

    img_part = f'img: "{js_str(img)}", ' if img else ''
    for field in _EXTRA_FIELDS:
        if card.get(field):
            img_part += f'{field}: "{js_str(card[field])}", '

    return (
        f'  {{name: "{name}", color: "{color}", type: "{type_}", '
        f'rarity: "{rarity}", gihWr: {gih_str}, alsa: {alsa_str}, {extra}{img_part}set: "{set_code}"}}'
    )


def _build_cards_block(cards: list[dict], set_code: str, extended: bool = False) -> str:
    """Build the full const <SET>_CARDS = [...]; block."""
    lines = [f'const {set_code}_CARDS = [']
    for i, card in enumerate(cards):
        suffix = ',' if i < len(cards) - 1 else ''
        lines.append(_format_card_js(card, set_code, extended) + suffix)
    lines.append('];')
    return '\n'.join(lines)


# ---------------------------------------------------------------------------
# HTML splicing helpers
# ---------------------------------------------------------------------------

def _find_cards_span(html: str, set_code: str) -> tuple[int, int]:
    """
    Return (start, end) character offsets for the entire <SET>_CARDS declaration,
    from 'const <SET>_CARDS = [' through the matching '];'.
    Raises ValueError if not found.
    """
    open_m = re.search(rf'const {set_code}_CARDS\s*=\s*\[', html)
    if not open_m:
        raise ValueError(f"Cannot find 'const {set_code}_CARDS = [' in quiz HTML")

    decl_start = open_m.start()
    array_open = open_m.end() - 1  # index of '['

    depth = 0
    pos = array_open
    while pos < len(html):
        ch = html[pos]
        if ch == '[':
            depth += 1
        elif ch == ']':
            depth -= 1
            if depth == 0:
                semi = html.index(';', pos)
                return decl_start, semi + 1
        pos += 1

    raise ValueError(f"Could not find closing '];' for {set_code}_CARDS array")


def _find_config_block_span(html: str, set_code: str) -> tuple[int, int]:
    """Return (start, end) for the <SET>: { ... } block within SET_CONFIG.
    Finds the block that contains 'dataDate' (not e.g. an SVG icon block)."""
    for m in re.finditer(rf'\b{set_code}:\s*\{{', html):
        brace_open = html.index('{', m.start())
        depth = 0
        pos = brace_open
        while pos < len(html):
            if html[pos] == '{':
                depth += 1
            elif html[pos] == '}':
                depth -= 1
                if depth == 0:
                    block = html[m.start():pos + 1]
                    if 'dataDate' in block:
                        return m.start(), pos + 1
                    break  # wrong block, try next match
            pos += 1
    raise ValueError(f"Could not find SET_CONFIG {set_code} block containing 'dataDate'")


def _patch_set_config(html: str, set_code: str, new_data_date: str, new_timestamp: str) -> str:
    """Replace dataDate and dataTimestamp inside the SET_CONFIG.<SET> block."""
    start, end = _find_config_block_span(html, set_code)
    block = html[start:end]

    block = re.sub(r"dataDate:\s*'[^']*'", f"dataDate: '{new_data_date}'", block, count=1)
    block = re.sub(r"dataTimestamp:\s*'[^']*'", f"dataTimestamp: '{new_timestamp}'", block, count=1)

    return html[:start] + block + html[end:]


def _patch_quiz_version(html: str) -> tuple[str, str, str]:
    """Find and patch-bump QUIZ_VERSION. Returns (new_html, old_version, new_version)."""
    m = re.search(r"const QUIZ_VERSION\s*=\s*'([^']+)';", html)
    if not m:
        raise ValueError("Cannot find 'const QUIZ_VERSION' in quiz HTML")
    old_ver = m.group(1)
    new_ver = increment_version(old_ver)
    new_html = html[:m.start()] + f"const QUIZ_VERSION = '{new_ver}';" + html[m.end():]
    return new_html, old_ver, new_ver


def _patch_last_update(html: str, new_timestamp: str) -> tuple[str, str, str]:
    """Find and update LAST_UPDATE. Returns (new_html, old_value, new_value)."""
    m = re.search(r"const LAST_UPDATE\s*=\s*'([^']+)';", html)
    if not m:
        return html, '', new_timestamp
    old_val = m.group(1)
    new_html = html[:m.start()] + f"const LAST_UPDATE = '{new_timestamp}';" + html[m.end():]
    return new_html, old_val, new_timestamp


def _add_changelog_entry(html: str, set_code: str, new_version: str, csv_path: Path,
                         card_count: int, today: str) -> tuple[str, str]:
    """
    Prepend a one-line entry after 'CHANGELOG:'.
      vX.Y.Z (YYYY-MM-DD UTC): DATA: Refresh <SET> to <CSV filename> (<N> cards).
    Returns (new_html, entry_text).
    """
    m = re.search(r'(CHANGELOG:\s*\n)', html)
    if not m:
        raise ValueError("Cannot find 'CHANGELOG:' block in quiz HTML")

    entry = (f"  v{new_version} ({today} UTC): DATA: Refresh {set_code} to "
             f"{csv_path.name} ({card_count} cards).")
    insert_pos = m.end()
    new_html = html[:insert_pos] + entry + '\n' + html[insert_pos:]
    return new_html, entry


# ---------------------------------------------------------------------------
# Card building (shared by update_quiz and quiz_data.refresh_set)
# ---------------------------------------------------------------------------

def build_cards(new_csv_path: Path, set_code: str, existing_types: dict,
                existing_imgs: dict, existing_extras: dict,
                include_no_data: bool = False) -> list[dict]:
    """Card dicts for one set from a 17Lands CSV, sorted by name.

    existing_* are what the current copy already knows ({name: type}, {name: img
    uuid}, {name: {extra field: value}}); they fill gaps the CSV and the local
    Scryfall snapshot leave. Raises ValueError if fewer than 150 cards are scored.
    """
    new_csv_path = Path(new_csv_path)
    types_map = _load_types(set_code)
    scryfall = _load_scryfall_reference(set_code)
    images_sidecar = _load_images_sidecar(new_csv_path)

    csv_cards = load_sos_csv(new_csv_path, min_gih=0, include_no_data=include_no_data)
    # Guard: 17Lands sometimes returns all-zero stats after a format rotates out
    # (SOS did this 2026-07-07: 340 rows, every GIH WR blank -> 0 valid cards),
    # which would silently wipe the embedded card arrays. A real draft set never
    # has fewer than ~250 rated cards once data exists. Counts SCORED cards only
    # so include_no_data can't mask an all-blank export.
    scored_count = sum(1 for c in csv_cards if c['gih_wr'] is not None)
    if scored_count < 150:
        raise ValueError(
            f"Only {scored_count} valid cards parsed from {new_csv_path.name} — "
            f"refusing to rewrite card data (17Lands likely exporting empty stats)")

    new_cards = []
    for row in csv_cards:
        name = row['name']
        card = {
            'name': name,
            'color': row['color'],
            'type': _resolve_type(name, types_map, scryfall, existing_types),
            'rarity': row['rarity'],
            'gihWr': round(row['gih_wr'], 1) if row['gih_wr'] is not None else None,
            'alsa': round(row['alsa'], 2) if row['alsa'] is not None else None,
            'img': _resolve_img(name, images_sidecar, existing_imgs, scryfall),
        }
        if include_no_data:
            card['gihN'] = row.get('gih_count', 0)
            card['gpWr'] = round(row['gp_wr'], 1) if row.get('gp_wr') is not None else None
            card['gpN'] = row.get('gp_count', 0)
        card.update(existing_extras.get(name, {}))
        new_cards.append(card)

    if any(not c['type'] for c in new_cards):
        _fill_missing_types(new_cards)

    if REFRESH_SCRYFALL_EXTRAS:
        _refresh_scryfall_extras(new_cards)

    new_cards.sort(key=lambda c: c['name'])
    return new_cards


def has_cards_array(path: Path, set_code: str) -> bool:
    """True if a quiz page still embeds const <SET>_CARDS (the production page
    does until it is promoted; the beta pages read data/quiz-data.js instead)."""
    return bool(re.search(rf'const {set_code}_CARDS\s*=\s*\[',
                          Path(path).read_text(encoding='utf-8')))


# ---------------------------------------------------------------------------
# Main public function
# ---------------------------------------------------------------------------

def update_quiz(
    quiz_html_path: Path,
    new_csv_path: Path,
    new_data_date: str,
    dry_run: bool = False,
    set_code: str = 'SOS',
    include_no_data: bool = False,
) -> dict:
    """
    Regenerate <SET>_CARDS and update <SET> metadata in the quiz HTML.

    Returns a dict with card counts, added/removed, old/new dates, versions, the
    changelog entry, and 'changes_applied'.
    Raises ValueError if <SET>_CARDS or SET_CONFIG.<SET> or QUIZ_VERSION can't be located.
    """
    quiz_html_path = Path(quiz_html_path)
    new_csv_path = Path(new_csv_path)

    # --- Read HTML ---
    html = quiz_html_path.read_text(encoding='utf-8')

    # --- What the page already knows about each card (fallbacks for build_cards) ---
    existing_types = _extract_existing_types(html, set_code)
    existing_imgs = _extract_existing_imgs(html, set_code)
    existing_extras = _extract_existing_extras(html, set_code)

    # --- Parse existing <SET>_CARDS for old_count and added/removed diff ---
    old_names: set[str] = set(existing_types.keys())
    cards_old_count = len(old_names)

    # --- Extract old metadata for result dict ---
    try:
        config_start, block_end = _find_config_block_span(html, set_code)
    except ValueError as e:
        raise ValueError(f"Cannot find SET_CONFIG.{set_code} block: {e}") from e
    set_block = html[config_start:block_end]

    date_m = re.search(r"dataDate:\s*'([^']*)'", set_block)
    ts_m = re.search(r"dataTimestamp:\s*'([^']*)'", set_block)
    old_data_date = date_m.group(1) if date_m else ''
    old_data_timestamp = ts_m.group(1) if ts_m else ''

    ver_m = re.search(r"const QUIZ_VERSION\s*=\s*'([^']+)';", html)
    if not ver_m:
        raise ValueError("Cannot find QUIZ_VERSION in quiz HTML")
    old_quiz_version = ver_m.group(1)

    new_cards = build_cards(new_csv_path, set_code, existing_types, existing_imgs,
                            existing_extras, include_no_data)

    new_names: set[str] = {c['name'] for c in new_cards}
    cards_added = sorted(new_names - old_names)
    cards_removed = sorted(old_names - new_names)
    cards_new_count = len(new_cards)

    # --- Compute new metadata ---
    now_utc = datetime.now(timezone.utc)
    today = now_utc.strftime('%Y-%m-%d')
    new_data_timestamp = new_data_date  # use caller-supplied date as timestamp too
    new_version = increment_version(old_quiz_version)

    changelog_entry = (
        f"v{new_version} ({today} UTC): DATA: Refresh {set_code} to "
        f"{new_csv_path.name} ({cards_new_count} cards)."
    )

    result = {
        'set_code': set_code,
        'cards_old_count': cards_old_count,
        'cards_new_count': cards_new_count,
        'cards_added': cards_added,
        'cards_removed': cards_removed,
        'old_data_date': old_data_date,
        'new_data_date': new_data_date,
        'old_data_timestamp': old_data_timestamp,
        'new_data_timestamp': new_data_timestamp,
        'old_quiz_version': old_quiz_version,
        'new_quiz_version': new_version,
        'changelog_entry': changelog_entry,
        'changes_applied': False,
    }

    if dry_run:
        return result

    # --- Build new <SET>_CARDS JS block ---
    new_block = _build_cards_block(new_cards, set_code, extended=include_no_data)

    # --- Splice <SET>_CARDS into HTML ---
    span_start, span_end = _find_cards_span(html, set_code)

    # Same cards and same data date (e.g. fetch_17lands reused an identical
    # CSV, 2026-12-09): leave the file alone - no version bump, no changelog
    # line - so a day with no new 17Lands data commits nothing.
    if html[span_start:span_end] == new_block and old_data_date == new_data_date:
        result['new_quiz_version'] = old_quiz_version
        result['unchanged'] = True
        return result

    html = html[:span_start] + new_block + html[span_end:]

    # --- Patch SET_CONFIG.<SET> ---
    html = _patch_set_config(html, set_code, new_data_date, new_data_timestamp)

    # --- Bump QUIZ_VERSION ---
    html, _old_ver, _new_ver = _patch_quiz_version(html)
    assert _old_ver == old_quiz_version, f"Version mismatch: {_old_ver!r} vs {old_quiz_version!r}"
    assert _new_ver == new_version

    # --- Update LAST_UPDATE ---
    html, _old_lu, _new_lu = _patch_last_update(html, new_data_date)

    # --- Add changelog entry ---
    html, _entry = _add_changelog_entry(html, set_code, new_version, new_csv_path,
                                        cards_new_count, today)
    assert _entry.strip() == changelog_entry.strip()

    # --- Write to disk ---
    quiz_html_path.write_text(html, encoding='utf-8', newline='')
    result['changes_applied'] = True

    # --- Validate splice integrity (Python-side; node --check rejects .html in Node 24+) ---
    written = quiz_html_path.read_text(encoding='utf-8')
    cards_match = re.search(rf'const {set_code}_CARDS\s*=\s*\[', written)
    if not cards_match:
        raise ValueError(f"Validation failed: const {set_code}_CARDS not found after write.")
    start = cards_match.end()
    depth = 1
    i = start
    n = len(written)
    while i < n and depth > 0:
        c = written[i]
        if c == '[':
            depth += 1
        elif c == ']':
            depth -= 1
        i += 1
    if depth != 0:
        raise ValueError(
            f"Validation failed: {set_code}_CARDS array brackets unbalanced after splice."
        )
    cards_block = written[start:i - 1]
    actual_card_count = len(re.findall(r'\{name:', cards_block))
    if actual_card_count != len(new_cards):
        raise ValueError(
            f"Validation failed: expected {len(new_cards)} cards in {set_code}_CARDS, "
            f"found {actual_card_count}."
        )
    for needed in ('const QUIZ_VERSION', 'const SET_CONFIG', f'{set_code}:'):
        if needed not in written:
            raise ValueError(f"Validation failed: '{needed}' missing after write.")

    return result


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

if __name__ == '__main__':
    import sys
    import json as _json

    args = sys.argv[1:]
    if len(args) < 3:
        print(
            "Usage: python -m sos_refresh.quiz_updater <quiz_html> <csv_path> "
            "<data_date> [--dry-run] [--set CODE]"
        )
        sys.exit(1)

    set_code = 'SOS'
    if '--set' in args:
        set_code = args[args.index('--set') + 1]

    result = update_quiz(
        quiz_html_path=Path(args[0]),
        new_csv_path=Path(args[1]),
        new_data_date=args[2],
        dry_run='--dry-run' in args,
        set_code=set_code,
    )
    print(_json.dumps(result, indent=2))
