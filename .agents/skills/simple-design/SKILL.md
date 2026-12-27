---
name: simple-design
description: >-
  The one look and the screen rules of Chilling with Chai, with limits that can be measured. Use
  before changing anything players see, when writing a design note, and when checking a visible PR.
---

# Simple Design

## Every screen
1. **One main action**, visible without scrolling at 390 × 664. It is the only filled button in its group; the others are quiet.
2. **Leave out before you fold, fold before you shrink.** Settings sit behind one line that shows the current choice.
3. **Plain words.** A button starts with a verb and says what happens: "Host a Game", not "Continue". The call to share is "Play it with your friends".
4. **The room comes first.** During a game, the question and the answer take the screen. The top bar takes one row.
5. **Say what is happening.** When somebody waits, the screen says for whom or for what.

## Three views
| View | Size to check | Must work |
| :--- | :--- | :--- |
| Player's phone | 390 × 664, and 320 wide | One hand, no sideways scrolling, main tap targets of 44 px or more |
| Host's phone | 390 × 664 | Start and Next can be reached without scrolling |
| TV or laptop | 1366 × 768 and 1920 × 1080 | Room code, QR code and question can be read across a room |

Check each in light and dark, with 2 and with 40 players, and with the longest name (18 characters).

## One look
- Use the tokens at the top of `public/styles.css` (`--primary`, `--surface`, `--ink`, `--radius-md`…). No new colors, shadows or font sizes when one there fits.
- Use the shared buttons: `btn` with `btn-gold` (main action; it is indigo), `btn-teal` (second), `btn-ghost` (quiet), `btn-coral` (leave or remove), and `btn-lg` for the main action. Keep `btn-sm` for side actions, because it is only 36 px high.
- Every page has the same header.
- One icon per action at most, next to words. An icon alone needs a label for screen readers.
- Text needs a contrast of at least 4.5 to 1, large text 3 to 1, in both themes.
- Don't tell states apart by color alone.
- Moving things stop when the device asks for reduced motion.

## Live updates
The screen is drawn again whenever anybody in the room does something. What a player is typing, an open menu or an open fold must survive that.

## Design note
Put this in the issue before the work starts. Ten lines are enough.

```markdown
### Design
- **Who and where:** host or player, phone or TV, and what they want at that moment.
- **Top to bottom:** what the screen shows, in order. The main action is …
- **Removed or folded:** …
- **Words:** the exact text of headings, buttons and messages.
- **Other states:** nobody here yet, waiting, reconnecting, 40 players.
- **Done when:** things somebody can observe or measure.
```
