---
name: question-banks
description: >-
  Where every game's cards live, what makes a good card, and how new cards reach the live site. Use
  when adding, replacing or reviewing questions, words, clues or theme packs, or when a player
  suggests one.
---

# Question Banks

| Game | Bank | Themes |
| :--- | :--- | :--- |
| `great-minds` | `server/prompts.py` | `server/theme_packs.py` |
| `quick-bluff` | `server/quick_bluff_bank.py` | same file |
| `trivia-showdown` | `server/trivia_bank.py` | `server/theme_packs.py` |
| `most-likely-to` | `server/most_likely_bank.py` | same file |
| `mind-dial` | `server/mind_dial_bank.py` | same file |
| `starshot` | `server/starshot_bank*.py` | |
| `melody-movie-maestro` | `server/melody_bank.py` | |
| `flag-quest` | `server/flag_bank.py` | |
| `imposter-word` | `server/imposter_bank.py` | word packs |
| `english-codenames` | `server/english_words.py` | |
| `telugu-codenames` | `server/telugu_words.py`, `server/telugu_clues.py` | |

## A good card
- Read aloud once, everyone understands it, from age 6 to grandparents.
- It starts a laugh or an argument. A card with one obvious answer is dull; a card nobody can answer is worse.
- It works in any living room. Cards about one culture, festival or season go in a theme pack.
- Nothing about looks, weight, money, religion, politics, relationships or bad behavior, and nothing that singles out somebody in the room.
- Facts are checked against two sources that don't copy each other. Leave out facts that change, such as records, office holders and "the most", unless the card names a year.
- Write it yourself. Don't copy cards from another game, and don't use song words. Telugu needs a check by somebody who speaks it: say in the PR who checked, or that nobody has.

## Reaching the live site
The live site keeps its own saved copy of each game, so a new card in the code is **not** enough. `ArcadeStore` in `server/store.py` decides which saved games get the new bank. Some games are upgraded only when the bank has **more** cards than the saved copy, and some are not upgraded at all.

For every bank you change, add a test that loads a store saved with the old bank and finds the new card in a room's deck. Do this for replaced cards too, where the number of cards stays the same.

Never reuse the id of a removed card, and don't renumber the others.

## Before the PR
1. No two cards ask the same thing in other words. The tests only find exact copies.
2. `check_kids_friendly` passes on every card and every option. It is a filter, not a judgment: also read each card yourself.
3. In trivia, there are four different options, one right answer, and the right one is not always in the same place.
4. Play one round with the new cards on a phone and check that the longest one fits.
5. List all new and removed cards in the PR, so that a person can read them in two minutes.
