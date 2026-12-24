# 17Lands Card Evaluation Quiz

Guess which Magic: The Gathering cards win more in Limited, using real 17Lands data.

- Card quiz: https://toskicologist.github.io/MTG-draft-sets-infographics/17lands-quiz/
- P1P1 Pack Quiz (pick the best card in a draft pack): https://toskicologist.github.io/MTG-draft-sets-infographics/17lands-quiz/pack.html

Add a set code to the address to open that set, for example `17lands-quiz/#TRK`.

## Files

| File | What it is |
|---|---|
| `index.html` | The card quiz |
| `pack.html` | The P1P1 Pack Quiz |
| `data/quiz-data.js` | Card data for every set, loaded by both pages |
| `quiz-beta.html`, `pack-beta.html` | Redirects for old links |

`data/quiz-data.js` is refreshed by a daily GitHub Action (`.github/workflows/update-sos.yml`). Don't edit it by hand.
The two pages are built from source files kept outside this repository, so changes made to them here get overwritten.

## Sources

Win rates: [17Lands](https://www.17lands.com). Card images: [Scryfall](https://scryfall.com).
