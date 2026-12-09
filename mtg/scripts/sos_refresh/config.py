"""Path constants and conventions for the SOS 17Lands refresh orchestrator.

Operates in two modes, auto-detected from where the script lives:

  LOCAL mode  - script is inside the ClaudeProjects source tree.
                ClaudeProjects is the source-of-truth; sync-to-github-pages.ps1
                copies the result into a separate MTG-GitHub-Pages folder,
                which lives beside ClaudeProjects (override with the
                MTG_GITHUB_PAGES_ROOT environment variable).

Never hard-code a user-profile path in this file: it is published verbatim to
the public repo, and the folder name after Users\\ is the local username.

  CI mode     - script is inside the public MTG-GitHub-Pages repo (e.g. when
                a GitHub Action runs `python mtg/scripts/refresh_sos_17lands.py`).
                There is no separate ClaudeProjects folder; everything lives in
                one repo and the modified files get committed back directly.

The LOCAL paths and CI paths diverge in one place: in ClaudeProjects, the
HTML pages live under `mtg/ratings-project/...` (source-tree layout), while in
MTG-GitHub-Pages they're flattened to `mtg/underover-rated/...` (deployed layout).
Everything else (scripts, shared CSVs, JSON references) is identical.
"""

import os
from pathlib import Path

# This file is at <repo>/mtg/scripts/sos_refresh/config.py, so parents[3] = repo root.
_THIS_REPO_ROOT = Path(__file__).resolve().parents[3]

# Detect mode. CI mode if either:
#   1. We're being run by a GitHub Actions runner, OR
#   2. The current repo lacks a ClaudeProjects-style ratings-project tree (i.e.
#      we're inside MTG-GitHub-Pages directly).
_IS_CI = (
    os.environ.get('GITHUB_ACTIONS') == 'true'
    or not (_THIS_REPO_ROOT / 'mtg' / 'ratings-project' / 'underover-rated').exists()
)

if _IS_CI:
    # ----- CI mode: everything lives in MTG-GitHub-Pages -----
    CLAUDE_PROJECTS_ROOT = _THIS_REPO_ROOT
    GITHUB_PAGES_ROOT = _THIS_REPO_ROOT

    LANDS_EXPORTS_DIR = _THIS_REPO_ROOT / "mtg" / "shared-data" / "17lands exports"
    LANDS_EXPORTS_DIR_GH = LANDS_EXPORTS_DIR

    SOS_BETA_HTML = _THIS_REPO_ROOT / "mtg" / "underover-rated" / "sos" / "sos-beta.html"
    SOS_BETA_HTML_GH = SOS_BETA_HTML

    ARCHETYPE_HTML = _THIS_REPO_ROOT / "mtg" / "underover-rated" / "sos" / "ARCHETYPE_ANALYSIS.html"
    ARCHETYPE_HTML_GH = ARCHETYPE_HTML
    ARCHETYPE_PY = _THIS_REPO_ROOT / "mtg" / "ratings-project" / "sos" / "analyze_archetypes.py"

    QUIZ_BETA_HTML = _THIS_REPO_ROOT / "17lands-quiz" / "quiz-beta.html"

    SCRYFALL_REFERENCE_JSON = _THIS_REPO_ROOT / "mtg" / "shared-data" / "data" / "sos" / "scryfall_reference.json"
    SOS_TYPES_MAPPING_JSON = _THIS_REPO_ROOT / "mtg" / "quiz-project" / "sos-types-mapping.json"

    REPORTS_DIR = _THIS_REPO_ROOT / "tmp" / "sos_refresh_reports"

    # "main" (production) pages. The daily refresh updates these INDEPENDENTLY of
    # the beta files (data only); --promote (manual) copies beta over them to ship code.
    SOS_INDEX_HTML = _THIS_REPO_ROOT / "mtg" / "underover-rated" / "sos" / "sos-index.html"
    # None since 2026-12-09: it was 17lands-quiz/data/index-data.js, production's own
    # data file from 2026-11-06, but since 11-08 every quiz page reads data/quiz-data.js
    # (refresh_quiz_data.py), so nothing read it and it was retired from the site.
    # Every user of this name skips a None.
    QUIZ_INDEX_HTML = None

    # MSH quiz refresh (quiz-only; no MSH ratings/archetype consumers in this pipeline).
    # If this file is absent in CI, quiz_updater falls back to the types already
    # embedded in the quiz HTML, so ongoing GIH-WR refreshes still work.
    MSH_SCRYFALL_REFERENCE_JSON = _THIS_REPO_ROOT / "mtg" / "shared-data" / "data" / "msh" / "msh-scryfall-full.json"

    # HOB (The Hobbit) quiz refresh — same quiz-only shape as MSH.
    HOB_SCRYFALL_REFERENCE_JSON = _THIS_REPO_ROOT / "mtg" / "shared-data" / "data" / "hob" / "hob-scryfall-full.json"

    # FRA (Reality Fracture) quiz refresh — same quiz-only shape as MSH/HOB.
    FRA_SCRYFALL_REFERENCE_JSON = _THIS_REPO_ROOT / "mtg" / "shared-data" / "data" / "fra" / "fra-scryfall-full.json"

    # P1P1 pack quiz (beta only — no production pack page yet). Same updater/
    # anchors as the card quiz; refreshed as an extra quiz target when present.
    PACK_BETA_HTML = _THIS_REPO_ROOT / "17lands-quiz" / "pack-beta.html"

    # Card data for the quiz pages that no longer embed it (quiz-beta, pack-beta
    # since 2026-10-24). Written only by refresh_quiz_data.py.
    QUIZ_DATA_JS = _THIS_REPO_ROOT / "17lands-quiz" / "data" / "quiz-data.js"
else:
    # ----- LOCAL mode: ClaudeProjects + MTG-GitHub-Pages as separate folders -----
    # Both roots are derived, never spelled out (see the module docstring).
    # _THIS_REPO_ROOT is ClaudeProjects itself; the Pages mirror is its
    # sibling folder unless MTG_GITHUB_PAGES_ROOT says otherwise.
    CLAUDE_PROJECTS_ROOT = _THIS_REPO_ROOT
    GITHUB_PAGES_ROOT = Path(os.environ.get(
        'MTG_GITHUB_PAGES_ROOT',
        str(_THIS_REPO_ROOT.parent / "MTG-GitHub-Pages"),
    ))

    # Shared 17Lands data folder (CSVs live here)
    LANDS_EXPORTS_DIR = CLAUDE_PROJECTS_ROOT / "mtg" / "shared-data" / "17lands exports"
    LANDS_EXPORTS_DIR_GH = GITHUB_PAGES_ROOT / "mtg" / "shared-data" / "17lands exports"

    # Consumer 1: SOS Over/Under-Rated page
    SOS_BETA_HTML = CLAUDE_PROJECTS_ROOT / "mtg" / "ratings-project" / "underover-rated" / "sos" / "sos-beta.html"
    SOS_BETA_HTML_GH = GITHUB_PAGES_ROOT / "mtg" / "underover-rated" / "sos" / "sos-beta.html"

    # Consumer 2: SOS Archetype Analysis (HTML lives in ClaudeProjects/scripts; the analyser script
    # is in ClaudeProjects/sos)
    ARCHETYPE_HTML = CLAUDE_PROJECTS_ROOT / "mtg" / "ratings-project" / "scripts" / "ARCHETYPE_ANALYSIS.html"
    ARCHETYPE_HTML_GH = GITHUB_PAGES_ROOT / "mtg" / "underover-rated" / "sos" / "ARCHETYPE_ANALYSIS.html"
    ARCHETYPE_PY = CLAUDE_PROJECTS_ROOT / "mtg" / "ratings-project" / "sos" / "analyze_archetypes.py"

    # Consumer 3: SOS Quiz (data refresh applies to beta AND index independently)
    QUIZ_BETA_HTML = GITHUB_PAGES_ROOT / "17lands-quiz" / "quiz-beta.html"

    # Quiz generation dependencies
    SCRYFALL_REFERENCE_JSON = CLAUDE_PROJECTS_ROOT / "mtg" / "quiz-project" / "17lands-quiz-root" / "scryfall_reference.json"
    SOS_TYPES_MAPPING_JSON = CLAUDE_PROJECTS_ROOT / "mtg" / "quiz-project" / "sos-types-mapping.json"

    # Reports output
    REPORTS_DIR = CLAUDE_PROJECTS_ROOT / "mtg" / "scripts" / "sos_refresh_reports"

    # "main" (production) pages. Refreshed independently by the daily updaters;
    # --promote (MANUAL only) copies beta over these to ship code changes.
    SOS_INDEX_HTML = CLAUDE_PROJECTS_ROOT / "mtg" / "ratings-project" / "underover-rated" / "sos" / "sos-index.html"
    QUIZ_INDEX_HTML = None  # retired 2026-12-09, see the CI branch above

    # MSH quiz refresh: local Scryfall snapshot supplies card types for the quiz.
    MSH_SCRYFALL_REFERENCE_JSON = CLAUDE_PROJECTS_ROOT / "mtg" / "shared-data" / "data" / "msh" / "msh-scryfall-full.json"

    # HOB (The Hobbit) quiz refresh — same quiz-only shape as MSH.
    HOB_SCRYFALL_REFERENCE_JSON = CLAUDE_PROJECTS_ROOT / "mtg" / "shared-data" / "data" / "hob" / "hob-scryfall-full.json"

    # FRA (Reality Fracture) quiz refresh — same quiz-only shape as MSH/HOB.
    FRA_SCRYFALL_REFERENCE_JSON = CLAUDE_PROJECTS_ROOT / "mtg" / "shared-data" / "data" / "fra" / "fra-scryfall-full.json"

    # P1P1 pack quiz (beta only — no production pack page yet). Same updater/
    # anchors as the card quiz; refreshed as an extra quiz target when present.
    PACK_BETA_HTML = GITHUB_PAGES_ROOT / "17lands-quiz" / "pack-beta.html"

    # Card data for the quiz pages that no longer embed it. Like the quiz pages
    # above, the live copy is the mirror's (the daily Action owns it).
    QUIZ_DATA_JS = GITHUB_PAGES_ROOT / "17lands-quiz" / "data" / "quiz-data.js"

# Module mode flag — useful for log output and conditional behavior in updaters.
IS_CI = _IS_CI


def refuse_local_writes(script, *, apply=False, promote=False, fetch=False, data_path=None):
    """Stop a refresh run on a PC before it writes published files (2026-11-01).

    Only the GitHub Action may write. On a PC, LOCAL mode points the quiz pages,
    quiz-data.js and other targets at the Pages mirror, so --apply or --promote
    would change files in MTG-GitHub-Pages outside the allowlist and the sync,
    and the next push would publish them (and could overwrite the Action's newer
    data, since the push auto-resolve keeps local hunks for these files). A
    copy of this script run from inside the mirror on a PC (CI mode without
    GitHub) would write the mirror on every write, --fetch included.

    Dry runs stay allowed. refresh_quiz_data.py --apply is also allowed when
    --data points outside the mirror (writing a test copy).
    """
    if os.environ.get('GITHUB_ACTIONS') == 'true':
        return
    if _IS_CI:
        if apply or promote or fetch:
            raise SystemExit(
                f"REFUSED: {script} is running from inside the Pages mirror on a PC, "
                f"so --fetch/--apply/--promote would write published files directly. "
                f"Run the ClaudeProjects copy for a dry run. To refresh the live pages "
                f"sooner than the daily run: GitHub -> Actions -> Daily 17Lands Data "
                f"Refresh -> Run workflow.")
        return
    if data_path is not None and apply and not promote:
        target = Path(data_path).resolve()
        if GITHUB_PAGES_ROOT.resolve() not in (target, *target.parents):
            return
    if apply or promote:
        raise SystemExit(
            f"REFUSED: {script} --apply/--promote only runs in the GitHub Action. On "
            f"a PC its targets include files in the Pages mirror ({GITHUB_PAGES_ROOT}), "
            f"so it would change published files outside the allowlist and the sync. "
            f"A dry run (no --apply) is fine. To refresh the live pages sooner than "
            f"the daily run: GitHub -> Actions -> Daily 17Lands Data Refresh -> Run "
            f"workflow. Code changes ship via promotion in source; see "
            f"docs/SOS_AUTO_UPDATE_PIPELINE.md and docs/PUBLISHING.md.")

# Filter threshold matches analyze_archetypes.py default
MIN_GIH = 500

# Glob pattern for SOS 17Lands exports (used to discover newest CSV when --csv omitted)
SOS_CSV_GLOB = "SOS card-ratings-*.csv"

# 17Lands API config for automated CSV fetching
# 2026-07-11: 17Lands replaced /card_ratings/data with /api/card_data
# (params: expansion, event_type, time_period). The old endpoint still answers
# but silently serves a truncated window (blanked most cards' stats from
# 2026-07-07, which wiped SOS and degraded MSH in the quiz until restored).
LANDS_API_URL = "https://www.17lands.com/api/card_data"
SOS_EXPANSION = "SOS"
SOS_FORMAT = "PremierDraft"
SOS_START_DATE = "2026-04-21"  # SOS Premier Draft release date

# MSH (Marvel Super Heroes) — quiz auto-refresh
MSH_EXPANSION = "MSH"
MSH_FORMAT = "PremierDraft"
MSH_START_DATE = "2026-06-24"  # MSH Premier Draft opened at digital release
MSH_CSV_GLOB = "MSH card-ratings-*.csv"

# HOB (The Hobbit) — quiz auto-refresh. Paper release 2026-08-14, Arena/MTGO
# 2026-08-11, so Premier Draft data starts on the digital release date.
HOB_EXPANSION = "HOB"
HOB_FORMAT = "PremierDraft"
HOB_START_DATE = "2026-08-11"  # HOB Premier Draft opened at digital release
HOB_CSV_GLOB = "HOB card-ratings-*.csv"

# FRA (Reality Fracture) — quiz auto-refresh. Paper release 2026-10-02, Arena/MTGO
# 2026-09-29 (WotC "Collecting Reality Fracture", see mtg/fra-project/FRA_PLAN.md).
# The API call uses ALL_TIME, so the start date is informational only.
FRA_EXPANSION = "FRA"
FRA_FORMAT = "PremierDraft"
FRA_START_DATE = "2026-09-29"  # FRA Premier Draft opened at digital release
FRA_CSV_GLOB = "FRA card-ratings-*.csv"

# Per-set refresh descriptors. The quiz_updater and the fetch/orchestrator layers
# read these so the same code path serves any set: pick the descriptor by set code.
# Note: SOS keeps its dedicated multi-consumer orchestrator (refresh_sos_17lands.py);
# MSH is quiz-only (refresh_msh_quiz.py).
SET_REFRESH = {
    "SOS": {
        "expansion": SOS_EXPANSION,
        "format": SOS_FORMAT,
        "start_date": SOS_START_DATE,
        "csv_glob": SOS_CSV_GLOB,
        "scryfall_reference": SCRYFALL_REFERENCE_JSON,
        "types_mapping": SOS_TYPES_MAPPING_JSON,
    },
    "MSH": {
        "expansion": MSH_EXPANSION,
        "format": MSH_FORMAT,
        "start_date": MSH_START_DATE,
        "csv_glob": MSH_CSV_GLOB,
        "scryfall_reference": MSH_SCRYFALL_REFERENCE_JSON,
        "types_mapping": None,  # no MSH types-mapping.json; Scryfall snapshot + embedded types cover it
    },
    "HOB": {
        "expansion": HOB_EXPANSION,
        "format": HOB_FORMAT,
        "start_date": HOB_START_DATE,
        "csv_glob": HOB_CSV_GLOB,
        "scryfall_reference": HOB_SCRYFALL_REFERENCE_JSON,
        "types_mapping": None,  # no HOB types-mapping.json; Scryfall snapshot + embedded types cover it
    },
    "FRA": {
        "expansion": FRA_EXPANSION,
        "format": FRA_FORMAT,
        "start_date": FRA_START_DATE,
        "csv_glob": FRA_CSV_GLOB,
        "scryfall_reference": FRA_SCRYFALL_REFERENCE_JSON,
        # The snapshot lacks the 10 Special Guests (spg); embedded types and the
        # Scryfall-by-image-id fill cover them.
        "types_mapping": None,
    },
}

# ---------------------------------------------------------------------------
# Quiz data file (data/quiz-data.js) - refresh_quiz_data.py
# ---------------------------------------------------------------------------
# Refresh this many sets daily: the newest by 17Lands start date. Older sets'
# all-time numbers barely move, so they keep their last refresh.
QUIZ_REFRESH_NEWEST = 4
# New-set discovery: a set 17Lands lists with Premier Draft data, whose data
# started within this many days, is added once it clears the embargo below and
# has 150+ scored cards.
LANDS_FILTERS_URL = "https://www.17lands.com/data/filters"
QUIZ_DISCOVER_MAX_AGE_DAYS = 120
# 17Lands usage guidelines: third-party tools wait 12 days after a set's release
# before showing its data. Counted from the later of 17Lands' start date and the
# Scryfall release date.
QUIZ_EMBARGO_DAYS = 12
# Scryfall set types that are real draft sets (not Alchemy, promos, tokens...).
QUIZ_DISCOVER_SET_TYPES = ("expansion", "core", "draft_innovation", "masters")
# 17Lands codes never to add automatically (add one here to opt a set out).
QUIZ_DISCOVER_IGNORE: tuple[str, ...] = ()

# Diff report flag thresholds
DIFF_FLAGS = {
    # GIH WR mean shift in percentage points that should flag for review
    "mean_shift_pp": 0.5,
    # GIH WR SD shift in percentage points
    "sd_shift_pp": 0.2,
    # Z-score change for an individual card to flag
    "card_zscore_shift": 2.0,
    # How many top-N to track for under/overrated reshuffles
    "top_n": 20,
}
