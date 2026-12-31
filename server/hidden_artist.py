"""Rules for Hidden Artist (template `hidden-artist`).

One player is the artist. They privately pick 1 of 3 words and draw it live on
a shared canvas. Everyone else guesses on their own phone. Close guesses get a
private "Almost!" hint that nobody else receives. Before the round ends, only
the artist ever receives the secret word or word choices.

A round has two steps inside the WRITING phase: "pick" (no timer) and "draw".
"""

import difflib
import math
import random
import re
import time
from typing import Dict, List, Optional, Tuple

from server.hidden_artist_bank import HIDDEN_ARTIST_PACKS, HIDDEN_ARTIST_WORDS
from server.security import check_kids_friendly
from server.hidden_artist_meanings import CARD_MEANINGS, REAL_WORDS_NOT_SLIPS
from server.spell_fix import is_known_english_word

TEMPLATE = "hidden-artist"
STEP_PICK = "pick"
STEP_DRAW = "draw"

CANVAS_WIDTH = 800
CANVAS_HEIGHT = 600

BRUSH_COLORS = (
    "#111827",  # Ink
    "#e11d48",  # Rose
    "#2563eb",  # Blue
    "#059669",  # Green
    "#d97706",  # Amber
    "#7c3aed",  # Violet
)
BRUSH_SIZES = (5, 14)

ROUND_CHOICES = (6, 10, 14)
TURNS_CHOICES = (1, 2)
DIFFICULTY_CHOICES = ("all", "easy", "hard")

MAX_STROKES = 120
MAX_POINTS_PER_CHUNK = 300
MAX_POINTS_PER_ROUND = 3600
MAX_GUESS_LENGTH = 36
MAX_GUESSES_PER_PLAYER = 60

# Everyday names for the same drawing, one card per line. Guesses of any of them score when close answers
# are on. A line never holds two cards, so one card's name can never score for another.
ANSWER_EQUIVALENTS = tuple(tuple(line.split("|")) for line in """\
airplane|aeroplane|plane
alien|extraterrestrial|martian
anteater|ant eater
aquarium|fish tank
backpack|rucksack|school bag
bag|handbag|purse
bakery|bread shop
bandage|band aid|plaster
barbecue|bbq|barbeque
barber shop|barbershop|hair salon
barn|farm shed
bicycle|bike|cycle
binoculars|field glasses
bison|buffalo
bookshelf|bookcase
boot|boots
bowl|dish
bread|loaf
bunk bed|bunkbed
burger|hamburger|cheeseburger
bus|coach
cafeteria|canteen
campfire|camp fire
candy|sweet|sweets|toffee
cap|baseball cap
car|automobile|motorcar
carousel|merry go round
castle|fort
caterpillar|inchworm
ceiling fan|roof fan
chandelier|hanging light
chest|treasure chest|treasure box
chicken|hen
chimpanzee|chimp
chocolate|chocolate bar
classroom|class room
clock|wall clock
coat hanger|hanger|clothes hanger
coffee|cup of coffee
colosseum|coliseum
cookie|biscuit
corn|maize|sweetcorn
cow|cattle
crib|cot|baby cot|cradle
crocodile|croc
crosswalk|zebra crossing|pedestrian crossing
dentist|tooth doctor
dice|die
dinosaur|dino
dog|puppy|doggy
dominoes|domino
donut|doughnut
dress|frock|gown
dumbbells|dumbbell|weights
earthworm|worm
egg|eggs
elevator|lift
envelope|letter envelope
escalator|moving stairs
espresso machine|coffee machine|coffee maker
fan|table fan
filing cabinet|file cabinet
fire truck|fire engine|fire brigade
firefly|lightning bug|glowworm
french fries|fries|chips|finger chips
frisbee|flying disc
geyser|hot spring
glasses|spectacles|specs|eyeglasses
glove|gloves
grape|grapes
great wall|great wall of china
grocery store|supermarket|grocery shop
guinea pig|cavy
hardware store|hardware shop|tool shop
harbor|harbour|port|dock
harmonica|mouth organ
helicopter|chopper
hide and seek|hide n seek
high chair|highchair|baby chair
high five|hi five
hill|hillock
hippo|hippopotamus
horse|pony
hot air balloon|air balloon
house|home
ice cream|icecream
ice skating|skating
jellyfish|jelly fish
jukebox|juke box
jump rope|skipping|skipping rope
jungle|forest
key|door key
ladybug|ladybird
lamp|table lamp
lawn sprinkler|sprinkler
life jacket|life vest
lightbulb|bulb|light bulb|electric bulb
lighthouse|light house
lightning|thunderbolt|lightning bolt
lock|padlock
lollipop|lolly
mailbox|letterbox|post box|postbox
map|atlas
mask|face mask
meteor|shooting star|falling star
microscope|micro scope
monkey bars|jungle gym
mouse|mice
mowing lawn|cutting grass|mowing
mug|coffee mug
nest|bird nest
northern lights|aurora
onion|onions
pan|frying pan
pancake|pancakes
pants|trousers|jeans
parachute|chute
pasta|noodles|spaghetti
phone|telephone|mobile|cellphone|cell phone|smartphone
phonograph|gramophone|record player
photobooth|photo booth
picnic|outing
pig|piglet|hog
pinecone|pine cone
pizza|pizza slice
plug|electric plug
present|gift
rabbit|bunny|hare
raccoon|racoon
radio|transistor
rain|raining
rhino|rhinoceros
ring|finger ring
riding horse|horse riding
rock|stone|boulder
roller coaster|rollercoaster
rooster|cockerel
ruler|measuring scale
saree|sari
satellite|space satellite
scarf|muffler
scooter|kick scooter
seesaw|see saw|teeter totter
sheep|lamb
shell|seashell|sea shell
ship|cruise ship
shoe|shoes
skyscraper|tall building|high rise
sled|sledge|toboggan
sleeping|sleep
smile|smiley
snake|serpent
soccer ball|football
sock|socks
sofa|couch|settee
space station|spacestation
spider web|cobweb|web
starfish|star fish
statue of liberty|liberty statue
stroller|pushchair|pram|buggy|baby carriage
subway map|metro map
sweeping|brooming
swing|swings
table|desk
taking selfie|selfie
tea|cup of tea
teapot|tea pot
tent|camping tent
texting|messaging
thermos|flask
tightrope|tight rope
toaster oven|toaster
tower|turret
traffic light|traffic signal|signal light|stoplight
train station|railway station
tree house|treehouse
truck|lorry
tv|television|telly
umbrella|brolly
vacuuming|hoovering
wallet|billfold
watch|wristwatch|wrist watch
watering can|water can
waterfall|water fall
wheelbarrow|wheel barrow
wheelchair|wheel chair
windmill|wind mill
wizard|magician
wrench|spanner
zip line|zipline
zipper|zip
auto rickshaw|rickshaw|auto|tuk tuk|autorickshaw
beach bucket|sand bucket
bee|honeybee|honey bee|bumblebee|bumble bee
bell pepper|capsicum
boat|sailboat|sail boat
bone|dog bone
bonfire|bon fire
bonsai|bonsai tree
boombox|boom box
bouncy castle|jumping castle
bucket|pail
bullock cart|ox cart
butterfly|butter fly
carrom board|carrom
chai cup|chai
chalkboard|blackboard|black board
chess game|chess|chess board|chessboard
cow bell|cowbell
cricket umpire|umpire
decorated cow|gangireddu
diya lamp|diya|oil lamp|deepam
dreamcatcher|dream catcher
drive in theater|drive in|drive in cinema
ferris wheel|giant wheel
fireworks|crackers|firecrackers|fire crackers
goldfish bowl|fish bowl|fishbowl
gumball machine|candy machine
headphones|earphones|headset
hot cocoa|hot chocolate
hot dog|hotdog
hourglass|sand timer|egg timer
jack o lantern|pumpkin|halloween pumpkin
jetpack|jet pack
joystick|joy stick
ladoo|laddu|laddoo
mehndi hand|mehndi|henna|mehendi
microphone stand|microphone|mic|mike
movie ticket|cinema ticket
origami crane|paper crane
paper airplane|paper plane|paper aeroplane
popcorn|pop corn
popsicle|ice lolly|ice pop|ice candy
playground|play ground
quicksand|quick sand
rangoli|muggu|kolam
rice harvest|paddy harvest
rocket|spaceship|space ship
rubber duck|bath duck|rubber ducky
rubik s cube|rubiks cube|rubik cube|puzzle cube
sandcastle|sand castle
screwdriver|screw driver
sleigh|santa sleigh
snowball fight|snow fight
snowflake|snow flake
snowman|snow man
soap bubble|bubble|bubbles
spell bee|spelling bee
spotlight|spot light
stinkbug|stink bug
submarine|sub
sugarcane|sugar cane
sunglasses|goggles|shades
taj mahal|tajmahal
teddy bear|teddy
tornado|twister
toy train|toytrain
tug of war|tugofwar
turtle|tortoise
vinyl record|record|vinyl
vr headset|vr|virtual reality headset
walkie talkie|walkie talky
watermelon|water melon
wind chime|windchime
woodpecker|wood pecker
yo yo|yoyo
shirt|t shirt|tshirt
skateboard|skate board
skate park|skatepark
""".splitlines())
ANSWER_ALIASES = {
    word: tuple(alias for alias in group if alias != word)
    for group in ANSWER_EQUIVALENTS
    for word in group
}
MAX_FEED_ITEMS = 10
MAX_ARTIST_BONUS = 10
GUESS_BASE_POINTS = 4
GUESS_SPEED_BONUS = 6
WORD_CHOICE_COUNT = 3
DRAW_CHOICES_FALLBACK = (
    {"id": "ha-fb-1", "word": "Sun", "difficulty": "easy"},
    {"id": "ha-fb-2", "word": "House", "difficulty": "easy"},
    {"id": "ha-fb-3", "word": "Fish", "difficulty": "easy"},
)

_NON_WORD_RE = re.compile(r"[^\w\s]+")
_NON_ALNUM_SPACE_RE = re.compile(r"[\W_]+")
_LEADING_ARTICLE_RE = re.compile(r"^(?:a|an|the)\s+")
_VALID_STROKE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,32}$")


def is_hidden_artist(room: Dict) -> bool:
    return room.get("template") == TEMPLATE


def _now_ms() -> int:
    return int(time.time() * 1000)


def new_state() -> Dict:
    return {
        "step": STEP_PICK,
        "artistId": "",
        "turnsGiven": {},
        "totalRounds": 0,
        "wordChoices": [],
        "secretWord": "",
        "secretDifficulty": "easy",
        "strokes": [],
        "strokeSeq": 0,
        "pointCount": 0,
        "guessFeed": [],
        "guessHistory": {},
        "solvedIds": [],
        "lastFeedback": {},
        "roundPoints": {},
        "artistPoints": 0,
        "roundGuesserCount": 0,
        "result": None,
        "choiceCursor": 0,
    }


def difficulty_setting(room: Dict) -> str:
    raw = str((room.get("settings") or {}).get("difficulty") or "all").strip().lower()
    return raw if raw in DIFFICULTY_CHOICES else "all"


def total_rounds(room: Dict) -> int:
    state = room.get("hiddenArtist") or {}
    if int(state.get("totalRounds") or 0) > 0:
        return int(state["totalRounds"])
    settings = room.get("settings") or {}
    fixed = int(settings.get("roundCount") or 0)
    if fixed > 0:
        return fixed
    turns = int(settings.get("turnsPerPlayer") or 1)
    turns = 2 if turns == 2 else 1
    return max(1, len(room.get("players") or [])) * turns


def is_last_round(room: Dict) -> bool:
    return int(room.get("round") or 0) >= total_rounds(room)


def is_artist(room: Dict, player_id: str) -> bool:
    return bool(player_id) and (room.get("hiddenArtist") or {}).get("artistId") == player_id


def mask_word(word: str) -> str:
    """Return underscores preserving spaces/hyphens so zero letters leak before reveal."""
    parts = []
    for ch in str(word or "").strip():
        if ch.isalnum():
            parts.append("_")
        elif ch == " ":
            parts.append("  ")
        else:
            parts.append(ch)
    return " ".join(parts)


def word_pattern(word: str) -> str:
    """Return letter counts per word, e.g. '3, 5' for 'Ice Cream'."""
    lengths = [str(sum(1 for ch in tok if ch.isalnum())) for tok in str(word or "").strip().split()]
    return ", ".join(x for x in lengths if x != "0")


def _normalize_guess(text: str) -> str:
    clean = str(text or "").strip().lower()
    clean = _NON_WORD_RE.sub(" ", clean)
    clean = " ".join(clean.split())
    stripped = _LEADING_ARTICLE_RE.sub("", clean)
    return stripped or clean


def _levenshtein(a: str, b: str, limit: int = 3) -> int:
    if a == b:
        return 0
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        cur = [i]
        row_min = i
        for j, cb in enumerate(b, start=1):
            cost = 0 if ca == cb else 1
            val = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            cur.append(val)
            if val < row_min:
                row_min = val
        if row_min > limit:
            return limit + 1
        prev = cur
    return prev[-1]


def classify_guess(guess: str, secret_word: str) -> str:
    """Classify a player's guess as 'correct', 'almost', or 'wrong'."""
    g = _normalize_guess(guess)
    t = _normalize_guess(secret_word)
    if not g or not t:
        return "wrong"
    if g == t:
        return "correct"
    # Accept trivial plural 's' mismatch on longer single words as close (or exact? Keep close for fairness!).
    if len(g) < 2:
        return "wrong"
    dist_limit = 1 if len(t) <= 5 else 2
    if _levenshtein(g, t, limit=dist_limit) <= dist_limit:
        return "almost"
    if len(g) >= 3 and len(t) >= 4:
        if difflib.SequenceMatcher(None, g, t).ratio() >= 0.74:
            return "almost"
    # Multi-word phrase: matching a significant token (>= 4 chars) earns "almost"
    t_tokens = [tok for tok in t.split() if len(tok) >= 4]
    g_tokens = set(g.split())
    if len(t.split()) >= 2 and any(tok in g_tokens for tok in t_tokens):
        return "almost"
    return "wrong"


_PUBLIC_FEED_FILLER_WORDS = frozenset({
    "about", "all", "also", "and", "are", "been", "big", "but", "can", "could",
    "day", "did", "does", "for", "from", "get", "good", "had", "has", "have",
    "her", "here", "hey", "him", "his", "hot", "how", "into", "its", "just",
    "kind", "let", "like", "look", "looks", "made", "make", "may", "maybe",
    "more", "nah", "new", "not", "now", "old", "one", "our", "out", "over",
    "put", "red", "say", "see", "she", "should", "some", "sort", "stuff",
    "than", "that", "the", "them", "then", "there", "they", "thing", "this",
    "too", "two", "use", "very", "was", "way", "were", "what", "when", "who",
    "with", "would", "yep", "yes", "you", "your",
})


def _damerau_levenshtein(a: str, b: str, limit: int = 2) -> int:
    """Optimal string alignment distance (counts adjacent swaps as 1 edit)."""
    if a == b:
        return 0
    la, lb = len(a), len(b)
    if abs(la - lb) > limit:
        return limit + 1
    prev_prev: Optional[List[int]] = None
    prev = list(range(lb + 1))
    for i in range(1, la + 1):
        cur = [i]
        row_min = i
        ca = a[i - 1]
        for j in range(1, lb + 1):
            cb = b[j - 1]
            cost = 0 if ca == cb else 1
            val = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if i > 1 and j > 1 and prev_prev is not None and ca == b[j - 2] and a[i - 2] == cb:
                val = min(val, prev_prev[j - 2] + 1)
            cur.append(val)
            if val < row_min:
                row_min = val
        if row_min > limit:
            return limit + 1
        prev_prev = prev
        prev = cur
    return prev[-1]


_DRAWABLE_WORDS = frozenset(
    _normalize_guess(card["word"])
    for cards in (HIDDEN_ARTIST_WORDS, *HIDDEN_ARTIST_PACKS.values())
    for card in cards
)


def _accepted_names(word: str) -> tuple:
    """Every other word that scores for a card: its everyday names and the meanings worked out for it."""
    return tuple(dict.fromkeys((*ANSWER_ALIASES.get(word, ()), *CARD_MEANINGS.get(word, ()))))


def _names_the_answer(guess: str, card: str) -> bool:
    """Whether a wrong guess shows another accepted name of the card, also misspelled."""
    card = _normalize_guess(card)
    text = _normalize_guess(guess)
    padded = f" {text} "
    if any(f" {form} " in padded for name in _accepted_names(card) for form in (name, *_plurals(name))):
        return True
    tokens = text.split()
    misspelled = not all(is_known_english_word(token) for token in tokens)
    for name in _accepted_names(card):
        # A worked-out meaning is matched loosely only when the guess is not spelled as real words.
        if (name in ANSWER_ALIASES.get(card, ()) or misspelled) and _contains_secret_word(guess, name):
            # A longer real word that only starts like the name stays visible ("subway" for "sub").
            if not any(token.startswith(name) and len(token) > len(name) + 1 and is_known_english_word(token)
                       for token in tokens):
                return True
    return False


def _matches_close_answer(guess: str, word: str) -> bool:
    guess = _normalize_guess(guess)
    word = _normalize_guess(word)
    names = (word, *_accepted_names(word))
    if guess not in _DRAWABLE_WORDS and any(guess in _plurals(name) for name in _accepted_names(word)):
        return True
    # "lunch box" and "lunchbox" are the same answer.
    if guess.replace(" ", "") in {name.replace(" ", "") for name in names}:
        return True
    # A short worked-out meaning is too close to other words to forgive a slip on it.
    meanings = set(CARD_MEANINGS.get(word, ())) - set(ANSWER_ALIASES.get(word, ()))
    return any(
        _is_spelling_slip(guess, name) for name in names
        if name not in meanings or len(name) >= 7)


def _plurals(name: str) -> tuple:
    """Plural spellings of an accepted name, changing only its last word."""
    forms = [name + "s", name + "es"]
    if name.endswith("y"):
        forms.append(name[:-1] + "ies")
    if name.endswith(("f", "fe")):
        forms.append(name[:name.rindex("f")] + "ves")
    return tuple(forms)


def _is_spelling_slip(guess: str, word: str) -> bool:
    if len(word) < 5 or len(guess) < 4 or guess in _DRAWABLE_WORDS:
        return False
    # Keep simple plural variants. For other edits, check the changed word
    # in the bundled vocabulary so a different word does not score as a typo.
    if " " not in guess and " " not in word and (guess == word + "s" or word == guess + "s"):
        return True
    guess_words = guess.split()
    answer_words = word.split()
    if len(guess_words) != len(answer_words):
        return False
    edits = [(g, a) for g, a in zip(guess_words, answer_words) if g != a]
    if len(edits) != 1:
        return False
    guessed, answer = edits[0]
    if is_known_english_word(guessed) or guessed in REAL_WORDS_NOT_SLIPS or _damerau_levenshtein(guessed, answer, limit=1) != 1:
        return False
    if len(guessed) != len(answer) or sorted(guessed) == sorted(answer):
        return True
    # A wrong vowel is a spelling slip ("elephent"). Other swapped letters still get the private hint.
    return len(answer) >= 5 and all(g in "aeiou" and a in "aeiou" for g, a in zip(guessed, answer) if g != a)


def _word_bases(word: str) -> set:
    """Return normalized base forms for simple English inflections."""
    w = word.lower()
    bases = {w}
    if len(w) <= 3:
        return bases
    if w.endswith("ies") and len(w) > 4:
        bases.add(w[:-3] + "y")
    if w.endswith("ves") and len(w) > 4:
        bases.add(w[:-3] + "f")
        bases.add(w[:-3] + "fe")
    if w.endswith("es") and len(w) > 4 and w[:-2].endswith(("s", "x", "z", "ch", "sh", "o")):
        bases.add(w[:-2])
    if w.endswith("s") and not w.endswith(("ss", "us", "is")):
        bases.add(w[:-1])
    if w.endswith("ing") and len(w) > 5:
        base = w[:-3]
        if len(base) >= 3 and base[-1] == base[-2]:
            bases.add(base[:-1])
        bases.add(base)
        bases.add(base + "e")
    if w.endswith("ied") and len(w) > 4:
        bases.add(w[:-3] + "y")
    if w.endswith("ed") and len(w) > 4:
        base = w[:-2]
        if len(base) >= 3 and base[-1] == base[-2]:
            bases.add(base[:-1])
        bases.add(base)
        bases.add(base + "e")
    if w.endswith("ier") and len(w) > 4:
        bases.add(w[:-3] + "y")
    if w.endswith("er") and len(w) > 4:
        base = w[:-2]
        if len(base) >= 3 and base[-1] == base[-2]:
            bases.add(base[:-1])
        bases.add(base)
        bases.add(base + "e")
    return bases


def _is_fuzzy_secret_match(cand: str, target: str) -> bool:
    if cand in _PUBLIC_FEED_FILLER_WORDS:
        return False
    if len(target) < 4 or len(cand) < 3:
        return False
    dist_limit = 1 if len(target) <= 5 else 2
    if abs(len(cand) - len(target)) > dist_limit:
        return False
    return _damerau_levenshtein(cand, target, limit=dist_limit) <= dist_limit


def _contains_secret_word(guess: str, secret_word: str) -> bool:
    """Return True if a guess contains the secret word (including inflections or close typos)."""
    g = " ".join(_NON_ALNUM_SPACE_RE.sub(" ", str(guess or "").lower()).split())
    t = " ".join(_NON_ALNUM_SPACE_RE.sub(" ", str(secret_word or "").lower()).split())
    if not g or not t:
        return False
    t_core = _normalize_guess(secret_word)
    targets = {t, t_core} if t_core else {t}
    g_tokens = g.split()
    g_compact = "".join(g_tokens)
    for tgt in targets:
        if re.search(rf"(?<![a-z]){re.escape(tgt)}(?:s|es)?(?![a-z])", g):
            return True
        t_tokens = tgt.split()
        t_compact = "".join(t_tokens)
        if len(t_compact) >= 3 and t_compact in g_compact:
            return True
        if not t_tokens:
            continue
        k = len(t_tokens)
        t_base_sets = [_word_bases(tok) for tok in t_tokens]
        # Check sliding windows matching the secret word's token count.
        if len(g_tokens) >= k:
            for i in range(len(g_tokens) - k + 1):
                win = g_tokens[i : i + k]
                if k == 1:
                    if _word_bases(win[0]) & t_base_sets[0]:
                        return True
                    if _is_fuzzy_secret_match(win[0], t_tokens[0]):
                        return True
                else:
                    if all(_word_bases(win[j]) & t_base_sets[j] for j in range(k)):
                        return True
                    win_compact = "".join(win)
                    if _is_fuzzy_secret_match(win_compact, t_compact):
                        return True
        # Also catch concatenated or slightly misspelled multi-word secret words in one token.
        if k > 1:
            for tok in g_tokens:
                if _is_fuzzy_secret_match(tok, t_compact):
                    return True
                if len(t_compact) >= 4 and tok in _word_bases(t_compact):
                    return True
    return False


def _filtered_deck(room: Dict) -> List[Dict]:
    deck = [c for c in (room.get("deck") or []) if isinstance(c, dict) and c.get("word")]
    diff = difficulty_setting(room)
    if diff in ("easy", "hard"):
        matching = [c for c in deck if c.get("difficulty") == diff]
        if len(matching) >= WORD_CHOICE_COUNT:
            return matching
    return deck


def _draw_word_choices(room: Dict, state: Dict) -> List[Dict]:
    pool = _filtered_deck(room)
    if len(pool) < WORD_CHOICE_COUNT:
        return [dict(item) for item in DRAW_CHOICES_FALLBACK]
    # Advance the room-level deckIndex so Play Again (which clears room["hiddenArtist"]) offers fresh words.
    raw_cursor = int(room.get("deckIndex") or state.get("choiceCursor") or 0)
    cursor = raw_cursor % len(pool)
    game_id = room.get("gameId", "")
    seen_list = room.setdefault("seenCards", {}).setdefault(game_id, [])
    seen_set = set(seen_list)
    pool_keys = {str(c.get("id") or str(c.get("word") or "").strip()) for c in pool}
    unseen_count = sum(
        1 for c in pool
        if str(c.get("id") or str(c.get("word") or "").strip()) not in seen_set
    )
    if unseen_count < WORD_CHOICE_COUNT and seen_set:
        seen_list[:] = [k for k in seen_list if k not in pool_keys]
        seen_set = set(seen_list)
    chosen: List[Dict] = []
    seen_words = set()
    # Walk from cursor first so themed packs appear first in the lobby-selected order.
    next_cursor = cursor
    for pass_unseen_only in (True, False):
        for step in range(len(pool)):
            card = pool[(cursor + step) % len(pool)]
            word = str(card.get("word") or "").strip()
            key = word.lower()
            if not word or key in seen_words:
                continue
            card_key = str(card.get("id") or word)
            if pass_unseen_only and card_key in seen_set:
                continue
            seen_words.add(key)
            chosen.append({
                "id": str(card.get("id") or f"w-{step}"),
                "word": word,
                "difficulty": str(card.get("difficulty") or "easy"),
            })
            if card_key not in seen_set:
                seen_list.append(card_key)
                seen_set.add(card_key)
            if len(chosen) >= WORD_CHOICE_COUNT:
                next_cursor = (cursor + step + 1) % len(pool)
                if next_cursor == cursor and len(pool) >= WORD_CHOICE_COUNT:
                    next_cursor = (cursor + 1) % len(pool)
                break
        if len(chosen) >= WORD_CHOICE_COUNT:
            break
    state["choiceCursor"] = next_cursor
    room["deckIndex"] = next_cursor
    if len(chosen) < WORD_CHOICE_COUNT:
        for fb in DRAW_CHOICES_FALLBACK:
            if fb["word"].lower() not in seen_words:
                chosen.append(dict(fb))
            if len(chosen) >= WORD_CHOICE_COUNT:
                break
    return chosen[:WORD_CHOICE_COUNT]


def _choose_artist(room: Dict, state: Dict, skip_id: str = "") -> str:
    players = list(room.get("players") or [])
    if not players:
        return ""
    candidates = [p for p in players if p["id"] != skip_id] or players
    best = min(
        candidates,
        key=lambda p: (
            not p.get("connected", True),
            int(state["turnsGiven"].get(p["id"], 0)),
            p["id"],
        ),
    )
    return best["id"]


def _count_turn(state: Dict, player_id: str, delta: int) -> None:
    if not player_id:
        return
    state["turnsGiven"][player_id] = max(0, int(state["turnsGiven"].get(player_id, 0)) + delta)


def _reset_round_draw_state(room: Dict, state: Dict) -> None:
    state["step"] = STEP_PICK
    state["secretWord"] = ""
    state["secretDifficulty"] = "easy"
    state["wordChoices"] = _draw_word_choices(room, state)
    state["strokes"] = []
    state["strokeSeq"] = int(state.get("strokeSeq") or 0) + 1
    state["pointCount"] = 0
    state["guessFeed"] = []
    state["guessHistory"] = {}
    state["solvedIds"] = []
    state["lastFeedback"] = {}
    state["roundPoints"] = {}
    state["artistPoints"] = 0
    state["roundGuesserCount"] = max(1, sum(1 for p in room["players"] if p["id"] != state["artistId"]))
    state["result"] = None
    room["roundEndsAt"] = None
    for p in room["players"]:
        p["answer"] = ""
        p["locked"] = False
        p["lastDelta"] = 0
        p["answeredAtMs"] = 0


def begin_round(room: Dict) -> None:
    state = room.get("hiddenArtist") or new_state()
    room["hiddenArtist"] = state
    if int(state.get("totalRounds") or 0) <= 0:
        settings = room.get("settings") or {}
        fixed = int(settings.get("roundCount") or 0)
        if fixed > 0:
            state["totalRounds"] = fixed
        else:
            turns = 2 if int(settings.get("turnsPerPlayer") or 1) == 2 else 1
            state["totalRounds"] = max(1, len(room["players"])) * turns
    state["artistId"] = _choose_artist(room, state)
    _count_turn(state, state["artistId"], 1)
    _reset_round_draw_state(room, state)


def skip_word(room: Dict) -> bool:
    state = room.get("hiddenArtist")
    if not state or room.get("phase") != "writing":
        return False
    # Roll back any points earned on the aborted word so skipping mid-draw cannot double-score.
    for pid, pts in (state.get("roundPoints") or {}).items():
        if not pts:
            continue
        player = next((p for p in room["players"] if p["id"] == pid), None)
        if player:
            player["score"] = max(0, int(player.get("score") or 0) - int(pts))
            player["lastDelta"] = 0
    _reset_round_draw_state(room, state)
    room["updatedAt"] = _now_ms()
    return True


def pass_artist(room: Dict) -> bool:
    state = room.get("hiddenArtist")
    if not state or state["step"] != STEP_PICK or len(room["players"]) < 2:
        return False
    old = state["artistId"]
    _count_turn(state, old, -1)
    state["artistId"] = _choose_artist(room, state, skip_id=old)
    _count_turn(state, state["artistId"], 1)
    _reset_round_draw_state(room, state)
    room["updatedAt"] = _now_ms()
    return True


def pick_word(room: Dict, player_id: str, index: int) -> bool:
    state = room.get("hiddenArtist")
    if not state or room.get("phase") != "writing" or state["step"] != STEP_PICK:
        return False
    if player_id != state["artistId"]:
        return False
    choices = state.get("wordChoices") or []
    if not isinstance(index, int) or isinstance(index, bool) or not (0 <= index < len(choices)):
        return False
    picked = choices[index]
    state["secretWord"] = str(picked.get("word") or "").strip()
    state["secretDifficulty"] = str(picked.get("difficulty") or "easy")
    state["wordChoices"] = []
    state["step"] = STEP_DRAW
    state["roundGuesserCount"] = max(1, sum(1 for p in room["players"] if p["id"] != state["artistId"]))
    timer = int((room.get("settings") or {}).get("timerSeconds") or 0)
    room["roundEndsAt"] = (_now_ms() + timer * 1000) if timer > 0 else None
    for p in room["players"]:
        p["locked"] = p["id"] == state["artistId"]
    room["updatedAt"] = _now_ms()
    return True


def _parse_coord(raw: object) -> Optional[int]:
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, int):
        return raw
    try:
        parsed = float(raw)
        if not math.isfinite(parsed):
            return None
        return int(round(parsed))
    except (TypeError, ValueError, OverflowError):
        return None


def _parse_brush_size(size: object) -> int:
    if isinstance(size, bool) or size is None:
        return BRUSH_SIZES[0]
    if isinstance(size, int):
        raw_size = size
    else:
        try:
            parsed = float(size)
            if not math.isfinite(parsed):
                return BRUSH_SIZES[0]
            raw_size = int(round(parsed))
        except (TypeError, ValueError, OverflowError):
            return BRUSH_SIZES[0]
    return BRUSH_SIZES[1] if raw_size >= 10 else BRUSH_SIZES[0]


def drawing_limit_status(state: Dict) -> Dict:
    """Return current stroke/point usage and whether the artist hit a per-round cap."""
    strokes_used = len(state.get("strokes") or [])
    points_used = int(state.get("pointCount") or 0)
    if points_used >= MAX_POINTS_PER_ROUND:
        reason = "points"
    elif strokes_used >= MAX_STROKES:
        reason = "strokes"
    else:
        reason = ""
    return {
        "strokeCount": strokes_used,
        "maxStrokes": MAX_STROKES,
        "pointCount": points_used,
        "maxPoints": MAX_POINTS_PER_ROUND,
        "limitReached": bool(reason),
        "limitReason": reason,
    }


def _sanitize_points(raw_pts: object) -> List[int]:
    if not isinstance(raw_pts, list) or len(raw_pts) < 2:
        return []
    out: List[int] = []
    limit = min(len(raw_pts) - (len(raw_pts) % 2), MAX_POINTS_PER_CHUNK * 2)
    for i in range(0, limit, 2):
        x = _parse_coord(raw_pts[i])
        y = _parse_coord(raw_pts[i + 1])
        if x is None or y is None:
            continue
        x = max(0, min(CANVAS_WIDTH, x))
        y = max(0, min(CANVAS_HEIGHT, y))
        out.extend((x, y))
    return out


def add_stroke(
    room: Dict,
    player_id: str,
    stroke_id: object,
    color: object,
    size: object,
    raw_pts: object,
) -> Optional[Dict]:
    """Validate and append a stroke chunk to room state; returns the delta payload or None."""
    state = room.get("hiddenArtist")
    if not state or room.get("phase") != "writing" or state["step"] != STEP_DRAW:
        return None
    if player_id != state["artistId"]:
        return None
    sid = str(stroke_id or "").strip()
    if not _VALID_STROKE_ID_RE.match(sid):
        return None
    pts = _sanitize_points(raw_pts)
    if len(pts) < 2:
        return None
    clean_color = str(color or BRUSH_COLORS[0]).strip().lower()
    if clean_color not in BRUSH_COLORS:
        clean_color = BRUSH_COLORS[0]
    clean_size = _parse_brush_size(size)

    remaining_pts = MAX_POINTS_PER_ROUND - int(state.get("pointCount") or 0)
    if remaining_pts <= 0:
        return None
    if len(pts) // 2 > remaining_pts:
        pts = pts[: remaining_pts * 2]
        if len(pts) < 2:
            return None

    strokes: List[Dict] = state.setdefault("strokes", [])
    existing = strokes[-1] if strokes and strokes[-1].get("id") == sid else None
    if existing is None:
        if len(strokes) >= MAX_STROKES:
            return None
        strokes.append({"id": sid, "color": clean_color, "size": clean_size, "pts": list(pts)})
    else:
        existing["pts"].extend(pts)

    state["pointCount"] = int(state.get("pointCount") or 0) + len(pts) // 2
    state["strokeSeq"] = int(state.get("strokeSeq") or 0) + 1
    room["updatedAt"] = _now_ms()
    return {
        "type": "ha_draw",
        "round": int(room.get("round") or 0),
        "seq": state["strokeSeq"],
        "op": "stroke",
        "stroke": {"id": sid, "color": clean_color, "size": clean_size, "pts": pts},
    }


def undo_stroke(room: Dict, player_id: str) -> Optional[Dict]:
    state = room.get("hiddenArtist")
    if not state or room.get("phase") != "writing" or state["step"] != STEP_DRAW:
        return None
    if player_id != state["artistId"]:
        return None
    strokes: List[Dict] = state.get("strokes") or []
    if not strokes:
        return None
    removed = strokes.pop()
    state["pointCount"] = max(0, int(state.get("pointCount") or 0) - len(removed.get("pts") or []) // 2)
    state["strokeSeq"] = int(state.get("strokeSeq") or 0) + 1
    room["updatedAt"] = _now_ms()
    return {
        "type": "ha_draw",
        "round": int(room.get("round") or 0),
        "seq": state["strokeSeq"],
        "op": "undo",
        "strokeId": removed.get("id", ""),
    }


def clear_drawing(room: Dict, actor_id: str) -> Optional[Dict]:
    state = room.get("hiddenArtist")
    if not state or room.get("phase") != "writing" or state["step"] != STEP_DRAW:
        return None
    if actor_id != state["artistId"] and actor_id != room.get("hostId"):
        return None
    state["strokes"] = []
    state["pointCount"] = 0
    state["strokeSeq"] = int(state.get("strokeSeq") or 0) + 1
    room["updatedAt"] = _now_ms()
    return {
        "type": "ha_draw",
        "round": int(room.get("round") or 0),
        "seq": state["strokeSeq"],
        "op": "clear",
    }


def _guesser_points(room: Dict, state: Dict) -> int:
    ends_at = room.get("roundEndsAt")
    timer_sec = int((room.get("settings") or {}).get("timerSeconds") or 0)
    if ends_at and timer_sec > 0:
        total_ms = timer_sec * 1000
        rem_ms = max(0, min(total_ms, int(ends_at) - _now_ms()))
        bonus = int(round(GUESS_SPEED_BONUS * (rem_ms / total_ms)))
        return GUESS_BASE_POINTS + bonus
    # Timer off: reward earlier solve order cleanly
    order = len(state.get("solvedIds") or [])
    return (10, 8, 6)[order] if order < 3 else 5


def _award_solve(room: Dict, state: Dict, player: Dict, points: int) -> None:
    pid = player["id"]
    state["solvedIds"].append(pid)
    player["locked"] = True
    player["answer"] = ""  # The secret word never goes in player.answer.
    player["score"] = int(player.get("score") or 0) + points
    player["lastDelta"] = points
    round_points = state.setdefault("roundPoints", {})
    round_points[pid] = points

    total_guessers = max(1, int(state.get("roundGuesserCount") or 1))
    new_bonus = min(MAX_ARTIST_BONUS, max(1, int(MAX_ARTIST_BONUS * len(state["solvedIds"]) / total_guessers + 0.5)))
    delta = new_bonus - int(state.get("artistPoints") or 0)
    artist = next((p for p in room["players"] if p["id"] == state["artistId"]), None)
    if artist and delta > 0:
        artist["score"] = int(artist.get("score") or 0) + delta
        artist["lastDelta"] = new_bonus
        round_points[artist["id"]] = new_bonus
    state["artistPoints"] = new_bonus


def _remember_guess(state: Dict, player: Dict, seq: int, text: str, correct: bool) -> None:
    history = state.setdefault("guessHistory", {}).setdefault(player["id"], {
        "playerId": player["id"],
        "name": player["name"],
        "guesses": [],
    })
    guesses = history["guesses"]
    guesses.append({"seq": seq, "text": text, "status": "correct" if correct else "missed"})
    if len(guesses) > MAX_GUESSES_PER_PLAYER:
        del guesses[0]


def submit_guess(room: Dict, player: Dict, raw_guess: str) -> Tuple[bool, str, bool]:
    """Handle one guess. Returns (accepted, outcome, is_public_broadcast)."""
    state = room.get("hiddenArtist")
    if not state or room.get("phase") != "writing" or state["step"] != STEP_DRAW:
        return False, "", False
    if player["id"] == state["artistId"] or player["id"] in state["solvedIds"]:
        return False, "", False
    clean = " ".join(str(raw_guess or "").split()).strip()[:MAX_GUESS_LENGTH]
    if not clean:
        return False, "", False

    previous_feedback = state["lastFeedback"].get(player["id"]) or {}
    previous_guesses = (state.get("guessHistory") or {}).get(player["id"], {}).get("guesses", [])
    last_saved_seq = previous_guesses[-1]["seq"] if previous_guesses else 0
    seq = max(int(previous_feedback.get("seq") or 0), last_saved_seq) + 1
    word = state["secretWord"]
    outcome = classify_guess(clean, word)
    safe, _reason = check_kids_friendly(clean)
    if safe and room["settings"].get("acceptCloseAnswers", True) and _matches_close_answer(clean, word):
        outcome = "correct"
    if safe:
        _remember_guess(state, player, seq, clean, outcome == "correct")
    now = _now_ms()

    if outcome == "correct":
        pts = _guesser_points(room, state)
        _award_solve(room, state, player, pts)
        player["answeredAtMs"] = now
        state["lastFeedback"][player["id"]] = {
            "status": "correct",
            "points": pts,
            "guess": "",
            "seq": seq,
        }

        feed = state.setdefault("guessFeed", [])
        feed.append({
            "kind": "solved",
            "playerId": player["id"],
            "name": player["name"],
            "color": player["color"],
            "points": pts,
            "text": "",
        })
        if len(feed) > MAX_FEED_ITEMS:
            del feed[:-MAX_FEED_ITEMS]
        room["updatedAt"] = now
        return True, "correct", True

    if outcome == "almost":
        # Strictly private: never appended to public guessFeed and only sent to this viewer.
        state["lastFeedback"][player["id"]] = {
            "status": "almost",
            "points": 0,
            "guess": clean,
            "seq": seq,
        }
        room["updatedAt"] = now
        return True, "almost", False

    # Wrong guess: keep kid-safe entries that don't contain the secret word in public feed.
    state["lastFeedback"][player["id"]] = {
        "status": "wrong",
        "points": 0,
        "guess": clean,
        "seq": seq,
    }
    is_public = safe and not _contains_secret_word(clean, word) and not _names_the_answer(clean, word)
    if is_public:
        feed = state.setdefault("guessFeed", [])
        feed.append({
            "kind": "guess",
            "playerId": player["id"],
            "name": player["name"],
            "color": player["color"],
            "points": 0,
            "text": clean[:24],
        })
        if len(feed) > MAX_FEED_ITEMS:
            del feed[:-MAX_FEED_ITEMS]
    room["updatedAt"] = now
    return True, "wrong", is_public


def all_guessers_solved(room: Dict) -> bool:
    state = room.get("hiddenArtist")
    if not state or state["step"] != STEP_DRAW:
        return False
    connected_guessers = [
        p for p in room["players"]
        if p.get("connected", True) and p["id"] != state["artistId"]
    ]
    if not connected_guessers:
        return False
    solved = set(state.get("solvedIds") or [])
    return all(p["id"] in solved for p in connected_guessers)


def _round_result(room: Dict, state: Dict) -> Dict:
    names = {p["id"]: p for p in room["players"]}
    solved_entries = []
    for pid in state.get("solvedIds") or []:
        p = names.get(pid)
        if p:
            solved_entries.append({
                "playerId": pid,
                "name": p["name"],
                "color": p["color"],
                "points": int(p.get("lastDelta") or 0),
            })
    return {
        "word": state["secretWord"],
        "artistId": state["artistId"],
        "artistName": names[state["artistId"]]["name"] if state["artistId"] in names else "",
        "artistPoints": int(state.get("artistPoints") or 0),
        "solvedCount": len(solved_entries),
        "totalGuessers": int(state.get("roundGuesserCount") or 0),
        "solved": solved_entries,
    }


def finish_round(room: Dict) -> bool:
    state = room.get("hiddenArtist")
    if not state or state["step"] != STEP_DRAW:
        return False
    state["result"] = _round_result(room, state)
    state["wordChoices"] = []
    room["roundEndsAt"] = None
    room["updatedAt"] = _now_ms()
    return True


def count_guess(room: Dict, player_id: str, seq: int, round_number: int) -> bool:
    state = room.get("hiddenArtist")
    if not state or room["phase"] not in ("scored", "reveal") or room["round"] != round_number:
        return False
    player = next((p for p in room["players"] if p["id"] == player_id), None)
    if not player or player_id in state["solvedIds"] or player_id == state["artistId"]:
        return False
    history = (state.get("guessHistory") or {}).get(player_id, {})
    entry = next((g for g in history.get("guesses", []) if g["seq"] == seq), None)
    if not entry or entry["status"] != "missed":
        return False
    entry["status"] = "counted"
    _award_solve(room, state, player, GUESS_BASE_POINTS)
    state["result"] = _round_result(room, state)
    room["updatedAt"] = _now_ms()
    return True


def forget_player(room: Dict, player_id: str, writing: bool) -> bool:
    """Clean up a removed player. Returns True if round should immediately end."""
    state = room.get("hiddenArtist")
    if not state:
        return False
    state["lastFeedback"].pop(player_id, None)
    (state.get("roundPoints") or {}).pop(player_id, None)
    if state.get("result"):
        state["result"]["solved"] = [
            s for s in state["result"]["solved"] if s["playerId"] != player_id
        ]
    if not writing:
        return False
    if state["artistId"] == player_id:
        if state["step"] == STEP_PICK:
            state["artistId"] = _choose_artist(room, state)
            _count_turn(state, state["artistId"], 1)
            _reset_round_draw_state(room, state)
            return False
        if state["step"] == STEP_DRAW:
            return True
    if state["step"] == STEP_DRAW and all_guessers_solved(room):
        return True
    return False


def pick_winners(room: Dict) -> List[Dict]:
    highest = max((p["score"] for p in room["players"]), default=0)
    return [
        {"id": p["id"], "name": p["name"], "color": p["color"], "score": p["score"]}
        for p in room["players"]
        if highest and p["score"] == highest
    ]


def bot_step(room: Dict) -> None:
    """Let simulated Staging players pick words and occasionally guess."""
    state = room.get("hiddenArtist")
    if not state or room.get("phase") != "writing":
        return
    bots = [p for p in room["players"] if p.get("isBot")]
    if not bots:
        return
    if state["step"] == STEP_PICK:
        for bot in bots:
            if bot["id"] == state["artistId"]:
                pick_word(room, bot["id"], 0)
                break
    if state["step"] == STEP_DRAW:
        sample_guesses = ("Cat", "Tree", "Star", "Sun", "Pizza", "Boat", "House")
        for idx, bot in enumerate(bots):
            if bot["id"] == state["artistId"] or bot["id"] in state["solvedIds"]:
                continue
            guess = state["secretWord"] if idx == 0 else sample_guesses[idx % len(sample_guesses)]
            submit_guess(room, bot, guess)


def serialize_for_client(room: Dict, viewer_id: str, writing: bool) -> Dict:
    state = room.get("hiddenArtist") or new_state()
    artist = next((p for p in room["players"] if p["id"] == state["artistId"]), None)
    viewer_is_artist = bool(viewer_id) and viewer_id == state["artistId"]
    word = state.get("secretWord") or ""
    is_draw = state["step"] == STEP_DRAW
    show_secret = viewer_is_artist or not writing
    return {
        "totalRounds": total_rounds(room),
        "isLastRound": is_last_round(room),
        "step": state["step"],
        "artistId": artist["id"] if artist else "",
        "artistName": artist["name"] if artist else "",
        "canvasWidth": CANVAS_WIDTH,
        "canvasHeight": CANVAS_HEIGHT,
        "colors": list(BRUSH_COLORS),
        "brushSizes": list(BRUSH_SIZES),
        # Strictly private to the artist before reveal!
        "wordChoices": (
            list(state.get("wordChoices") or [])
            if writing and state["step"] == STEP_PICK and viewer_is_artist
            else []
        ),
        "secretWord": word if show_secret else "",
        "maskedWord": mask_word(word) if (writing and is_draw and not viewer_is_artist) else "",
        "wordPattern": word_pattern(word) if (writing and is_draw) else "",
        "strokes": list(state.get("strokes") or []) if (is_draw or not writing) else [],
        "strokeSeq": int(state.get("strokeSeq") or 0),
        **drawing_limit_status(state),
        "guessFeed": list(state.get("guessFeed") or []),
        "solvedIds": list(state.get("solvedIds") or []),
        "mySolved": bool(viewer_id and viewer_id in (state.get("solvedIds") or [])),
        # Strictly private feedback (especially "almost"!) for this viewer only.
        "myFeedback": dict(state["lastFeedback"][viewer_id]) if viewer_id in state.get("lastFeedback", {}) else None,
        "artistPoints": int(state.get("artistPoints") or 0),
        "result": None if writing else state.get("result"),
        "guessHistory": (
            list((state.get("guessHistory") or {}).values())
            if not writing and state.get("result")
            else []
        ),
    }
