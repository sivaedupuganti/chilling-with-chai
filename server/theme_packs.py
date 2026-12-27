"""Optional theme packs a host can pick in the lobby.

A pack never replaces a game's own bank: themed cards come first, then the
classics follow, so a long session does not run out.
"""

from typing import Dict, List

from server.mind_dial_bank import MIND_DIAL_PACKS
from server.most_likely_bank import MOST_LIKELY_PACKS
from server.quick_bluff_bank import QUICK_BLUFF_PACKS

DEFAULT_THEME_PACK = "classic"

THEME_PACKS: List[Dict] = [
    {"id": "classic", "label": "🌈 All Classics"},
    {"id": "holiday", "label": "🎉 Holiday"},
    {"id": "kids", "label": "🧒 Kids 6–12"},
    {"id": "desi", "label": "🪔 Desi Family"},
    {"id": "pop", "label": "🎬 Pop Culture"},
    {"id": "sankranti", "label": "🪁 Sankranti"},
]

_GREAT_MINDS_WORDS = {
    "sankranti": [
        ("after", "KITE"),
        ("before", "STRING"),
        ("before", "WIND"),
        ("after", "HARVEST"),
        ("before", "FIELD"),
        ("after", "SUGARCANE"),
        ("before", "RICE"),
        ("before", "PONGALI"),
        ("after", "JAGGERY"),
        ("after", "SESAME"),
        ("after", "FESTIVAL"),
        ("after", "FAMILY"),
        ("before", "COUSIN"),
        ("before", "BONFIRE"),
        ("after", "BREEZE"),
        ("before", "RANGOLI"),
        ("before", "PATTERN"),
        ("after", "FLOWER"),
        ("before", "TRAILER"),
        ("after", "MOVIE"),
    ],
    "holiday": [
        ("before", "GIFT"),
        ("before", "LIGHTS"),
        ("before", "CANDY"),
        ("before", "COOKIES"),
        ("before", "TURKEY"),
        ("before", "SWEATER"),
        ("before", "WREATH"),
        ("before", "FIREWORKS"),
        ("before", "PARADE"),
        ("before", "CARDS"),
        ("before", "DECORATIONS"),
        ("before", "PUMPKIN"),
        ("after", "HOLIDAY"),
        ("after", "SNOW"),
        ("after", "CHRISTMAS"),
        ("after", "SANTA"),
        ("after", "NEW YEAR'S"),
        ("after", "JINGLE"),
        ("after", "GINGERBREAD"),
        ("after", "PUMPKIN"),
        ("after", "HALLOWEEN"),
        ("after", "VALENTINE"),
        ("after", "EASTER"),
        ("after", "THANKSGIVING"),
        ("after", "REINDEER"),
        ("after", "MIDNIGHT"),
    ],
    "kids": [
        ("before", "BEAR"),
        ("before", "MONSTER"),
        ("before", "DINOSAUR"),
        ("before", "UNICORN"),
        ("before", "ROBOT"),
        ("before", "PUPPY"),
        ("before", "SLIDE"),
        ("before", "BALLOON"),
        ("before", "PANCAKE"),
        ("before", "SANDWICH"),
        ("before", "PIRATE"),
        ("before", "TRUCK"),
        ("after", "SCHOOL"),
        ("after", "TEDDY"),
        ("after", "RAINBOW"),
        ("after", "DINOSAUR"),
        ("after", "BANANA"),
        ("after", "ROBOT"),
        ("after", "CARTOON"),
        ("after", "LUNCH"),
        ("after", "TOY"),
        ("after", "PIRATE"),
        ("after", "SNACK"),
        ("after", "BEDTIME"),
    ],
    "desi": [
        ("before", "CHAI"),
        ("before", "CURRY"),
        ("before", "NAAN"),
        ("before", "DOSA"),
        ("before", "RICE"),
        ("before", "SWEETS"),
        ("before", "CHUTNEY"),
        ("before", "LADOO"),
        ("before", "PANEER"),
        ("before", "LASSI"),
        ("before", "BIRYANI"),
        ("before", "AUNTIE"),
        ("after", "MASALA"),
        ("after", "BUTTER"),
        ("after", "MANGO"),
        ("after", "COCONUT"),
        ("after", "BOLLYWOOD"),
        ("after", "DIWALI"),
        ("after", "HOLI"),
        ("after", "CRICKET"),
        ("after", "CHICKEN"),
        ("after", "WEDDING"),
        ("after", "TANDOORI"),
        ("after", "SPICY"),
    ],
}

GREAT_MINDS_PACKS: Dict[str, List[Dict]] = {
    pack: [
        {
            "id": f"gm-{pack}-{i}",
            "blank": blank,
            "word": word,
            "text": f"____ {word}" if blank == "before" else f"{word} ____",
        }
        for i, (blank, word) in enumerate(words, 1)
    ]
    for pack, words in _GREAT_MINDS_WORDS.items()
}

TRIVIA_PACKS: Dict[str, List[Dict]] = {
    "sankranti": [
        {"id": "tr-sankranti-1", "text": "In which month do Telugu families usually celebrate Sankranti?", "options": ["March", "January", "July", "October"], "answerIndex": 1},
        {"id": "tr-sankranti-2", "text": "Sankranti is a harvest festival. What does a farmer gather at harvest time?", "options": ["Seeds to sow", "Clouds", "Ripe crops", "Empty flowerpots"], "answerIndex": 2},
        {"id": "tr-sankranti-3", "text": "What is the first day of the Telugu Sankranti celebrations called?", "options": ["Bhogi", "Kanuma", "Ugadi", "Holi"], "answerIndex": 0},
        {"id": "tr-sankranti-4", "text": "Which outdoor tradition lights up Bhogi morning?", "options": ["A paper lantern parade", "Glow sticks", "A laser show", "A bonfire"], "answerIndex": 3},
        {"id": "tr-sankranti-5", "text": "Where are the colorful patterns called muggulu traditionally drawn?", "options": ["On a roof", "On the floor near an entrance", "On a bicycle", "On a cooking pot"], "answerIndex": 1},
        {"id": "tr-sankranti-6", "text": "What is another name for the kind of floor art called muggu in Telugu?", "options": ["Mehndi", "Origami", "Rangoli", "Embroidery"], "answerIndex": 2},
        {"id": "tr-sankranti-7", "text": "What helps a kite lift into the sky?", "options": ["Wind", "Rain", "Snow", "Fog"], "answerIndex": 0},
        {"id": "tr-sankranti-8", "text": "Which part of a kite does the person flying it hold?", "options": ["The tail", "The paper", "The frame", "The string"], "answerIndex": 3},
        {"id": "tr-sankranti-9", "text": "Which grain is the main ingredient of pongali?", "options": ["Wheat", "Barley", "Rice", "Oats"], "answerIndex": 2},
        {"id": "tr-sankranti-10", "text": "What sweetener gives traditional sweet pongali its caramel-like flavor?", "options": ["Salt", "Jaggery", "Lime juice", "Pepper"], "answerIndex": 1},
        {"id": "tr-sankranti-11", "text": "Which crop can be pressed for juice and boiled down to make cane jaggery?", "options": ["Sugarcane", "Carrots", "Spinach", "Cotton"], "answerIndex": 0},
        {"id": "tr-sankranti-12", "text": "Which flour is used to make the Sankranti sweet ariselu?", "options": ["Wheat flour", "Chickpea flour", "Corn flour", "Rice flour"], "answerIndex": 3},
        {"id": "tr-sankranti-13", "text": "Which festival follows the main Sankranti day in the Telugu celebration?", "options": ["Dasara", "Kanuma", "Diwali", "Ugadi"], "answerIndex": 1},
        {"id": "tr-sankranti-14", "text": "Which farm animals are traditionally honored on Kanuma?", "options": ["Chickens", "Ducks", "Cattle", "Rabbits"], "answerIndex": 2},
        {"id": "tr-sankranti-15", "text": "In Tamil Nadu, which festival shares its name with a rice dish?", "options": ["Pongal", "Onam", "Diwali", "Navaratri"], "answerIndex": 0},
        {"id": "tr-sankranti-16", "text": "If you spend Sankranti with your aunt or uncle’s children, who are you visiting?", "options": ["Your grandparents", "Your nephews", "Your classmates", "Your cousins"], "answerIndex": 3},
        {"id": "tr-sankranti-17", "text": "Which word completes the Telugu movie title ‘___ Vasthunam’?", "options": ["Bhogiki", "Sankranthiki", "Ugadiki", "Deepavaliki"], "answerIndex": 1},
        {"id": "tr-sankranti-18", "text": "In which language was the film Sankranthiki Vasthunam originally made?", "options": ["French", "Hindi", "Telugu", "Spanish"], "answerIndex": 2},
        {"id": "tr-sankranti-19", "text": "What do you call a short video that gives you a preview of a new festival movie?", "options": ["A trailer", "A ticket stub", "An intermission", "An end credit"], "answerIndex": 0},
        {"id": "tr-sankranti-20", "text": "What do you call a field where rice is grown, often with shallow water?", "options": ["An orchard", "A vineyard", "A meadow", "A paddy"], "answerIndex": 3},
    ],
    "holiday": [
        {"id": "tr-holiday-1", "text": "What do many people sing at midnight on New Year's Eve?", "options": ["Happy Birthday", "Jingle Bells", "Twinkle Twinkle Little Star", "Auld Lang Syne"], "answerIndex": 3},
        {"id": "tr-holiday-2", "text": "What is January 1 called?", "options": ["Boxing Day", "Leap Day", "New Year's Day", "Labor Day"], "answerIndex": 2},
        {"id": "tr-holiday-3", "text": "In which city does a famous ball drop in Times Square on New Year's Eve?", "options": ["Chicago", "Boston", "New York City", "Miami"], "answerIndex": 2},
        {"id": "tr-holiday-4", "text": "Which reindeer has a glowing red nose?", "options": ["Dasher", "Rudolph", "Comet", "Blitzen"], "answerIndex": 1},
        {"id": "tr-holiday-5", "text": "What do people traditionally leave out for Santa Claus?", "options": ["Cookies and milk", "Soup and bread", "Pizza", "Popcorn"], "answerIndex": 0},
        {"id": "tr-holiday-6", "text": "In the song, what is Frosty the Snowman's nose made of?", "options": ["A button", "A carrot", "A pebble", "A candy cane"], "answerIndex": 0},
        {"id": "tr-holiday-7", "text": "How many candles does a Hanukkah menorah hold, counting the helper candle?", "options": ["7", "8", "10", "9"], "answerIndex": 3},
        {"id": "tr-holiday-8", "text": "How many days does Kwanzaa last?", "options": ["5", "8", "7", "12"], "answerIndex": 2},
        {"id": "tr-holiday-9", "text": "Which bird is the usual centerpiece of a Thanksgiving dinner?", "options": ["Duck", "Goose", "Turkey", "Pigeon"], "answerIndex": 2},
        {"id": "tr-holiday-10", "text": "In which month is Thanksgiving celebrated in the United States?", "options": ["October", "November", "September", "December"], "answerIndex": 1},
        {"id": "tr-holiday-11", "text": "In which month is Thanksgiving celebrated in Canada?", "options": ["October", "November", "August", "December"], "answerIndex": 0},
        {"id": "tr-holiday-12", "text": "Which vegetable is carved into a jack-o'-lantern?", "options": ["Pumpkin", "Potato", "Cucumber", "Onion"], "answerIndex": 0},
        {"id": "tr-holiday-13", "text": "On which date is Halloween?", "options": ["October 13", "November 1", "September 30", "October 31"], "answerIndex": 3},
        {"id": "tr-holiday-14", "text": "On which date is Valentine's Day?", "options": ["February 4", "March 14", "February 14", "January 14"], "answerIndex": 2},
        {"id": "tr-holiday-15", "text": "Which animal is said to bring eggs at Easter?", "options": ["A duckling", "A lamb", "A bunny", "A squirrel"], "answerIndex": 2},
        {"id": "tr-holiday-16", "text": "Which plant do people traditionally kiss under at Christmas?", "options": ["Holly", "Mistletoe", "Ivy", "Poinsettia"], "answerIndex": 1},
        {"id": "tr-holiday-17", "text": "In the song 'The Twelve Days of Christmas', what sits in a pear tree?", "options": ["A partridge", "A robin", "A turtle dove", "A swan"], "answerIndex": 0},
        {"id": "tr-holiday-18", "text": "What color envelopes are given as gifts at Lunar New Year?", "options": ["Red", "Blue", "Green", "White"], "answerIndex": 0},
        {"id": "tr-holiday-19", "text": "Which holiday is known for clovers and wearing green?", "options": ["Earth Day", "May Day", "Groundhog Day", "St. Patrick's Day"], "answerIndex": 3},
        {"id": "tr-holiday-20", "text": "Which animal is said to predict the end of winter on February 2?", "options": ["A rabbit", "A bear", "A groundhog", "An owl"], "answerIndex": 2},
        {"id": "tr-holiday-21", "text": "Which sport is played in the Super Bowl?", "options": ["Basketball", "Baseball", "American football", "Ice hockey"], "answerIndex": 2},
        {"id": "tr-holiday-22", "text": "Who tries to stop Christmas in a famous Dr. Seuss story?", "options": ["The Lorax", "The Grinch", "Horton", "The Cat in the Hat"], "answerIndex": 1},
        {"id": "tr-holiday-23", "text": "What is the day after Christmas called in the United Kingdom?", "options": ["Boxing Day", "Bank Day", "Pancake Day", "Bonfire Night"], "answerIndex": 0},
        {"id": "tr-holiday-24", "text": "Which harvest festival in South India is also the name of a sweet rice dish?", "options": ["Pongal", "Holi", "Onam", "Navratri"], "answerIndex": 0},
    ],
    "kids": [],
    "desi": [
        {"id": "tr-desi-1", "text": "Which harvest festival is celebrated with kites across India in January?", "options": ["Holi", "Raksha Bandhan", "Onam", "Makar Sankranti"], "answerIndex": 3},
        {"id": "tr-desi-2", "text": "Which small clay lamps are lit at Diwali?", "options": ["Rangolis", "Dholaks", "Diyas", "Thalis"], "answerIndex": 2},
        {"id": "tr-desi-3", "text": "What are the colorful floor patterns made at Diwali called?", "options": ["Mehndi", "Diya", "Rangoli", "Sari"], "answerIndex": 2},
        {"id": "tr-desi-4", "text": "What is thrown in the air to celebrate Holi?", "options": ["Rice", "Colored powder", "Confetti", "Flower pots"], "answerIndex": 1},
        {"id": "tr-desi-5", "text": "What do sisters traditionally tie on a brother's wrist at Raksha Bandhan?", "options": ["A rakhi", "A garland", "A ribbon", "A watch"], "answerIndex": 0},
        {"id": "tr-desi-6", "text": "What is the main ingredient of paneer?", "options": ["Milk", "Rice", "Lentils", "Potato"], "answerIndex": 0},
        {"id": "tr-desi-7", "text": "Which yogurt drink is often made with mango?", "options": ["Sherbet", "Chai", "Lemonade", "Lassi"], "answerIndex": 3},
        {"id": "tr-desi-8", "text": "Which orange, spiral-shaped sweet is soaked in sugar syrup?", "options": ["Barfi", "Ladoo", "Jalebi", "Kheer"], "answerIndex": 2},
        {"id": "tr-desi-9", "text": "Which hollow, crispy ball is filled with spicy water?", "options": ["Samosa", "Pakora", "Pani puri", "Vada"], "answerIndex": 2},
        {"id": "tr-desi-10", "text": "What is mehndi made from?", "options": ["Turmeric root", "Henna leaves", "Rose petals", "Beetroot"], "answerIndex": 1},
        {"id": "tr-desi-11", "text": "Which film industry is based in Mumbai?", "options": ["Bollywood", "Tollywood", "Kollywood", "Nollywood"], "answerIndex": 0},
        {"id": "tr-desi-12", "text": "Which language is most widely spoken in Andhra Pradesh and Telangana?", "options": ["Telugu", "Tamil", "Punjabi", "Bengali"], "answerIndex": 0},
        {"id": "tr-desi-13", "text": "Which animal is the national animal of India?", "options": ["Lion", "Elephant", "Peacock", "Bengal tiger"], "answerIndex": 3},
        {"id": "tr-desi-14", "text": "Which flower is the national flower of India?", "options": ["Rose", "Marigold", "Lotus", "Jasmine"], "answerIndex": 2},
        {"id": "tr-desi-15", "text": "What is the spinning wheel in the middle of India's flag called?", "options": ["Charkha", "Konark Wheel", "Ashoka Chakra", "Mandala"], "answerIndex": 2},
        {"id": "tr-desi-16", "text": "How many players from one team are on the field in cricket?", "options": ["9", "11", "10", "12"], "answerIndex": 1},
        {"id": "tr-desi-17", "text": "Which spice gives many curries their bright yellow color?", "options": ["Turmeric", "Cumin", "Clove", "Cardamom"], "answerIndex": 0},
        {"id": "tr-desi-18", "text": "Which elephant-headed Hindu god is honored at Ganesh Chaturthi?", "options": ["Ganesha", "Hanuman", "Krishna", "Shiva"], "answerIndex": 0},
        {"id": "tr-desi-19", "text": "In which Indian state is the harvest festival Onam mainly celebrated?", "options": ["Punjab", "Gujarat", "Rajasthan", "Kerala"], "answerIndex": 3},
        {"id": "tr-desi-20", "text": "Which lively folk dance comes from Punjab?", "options": ["Kathak", "Garba", "Bhangra", "Kuchipudi"], "answerIndex": 2},
    ],
}

# Questions in the main trivia bank that also belong to a pack.
TRIVIA_BANK_PACK_IDS = {
    "holiday": {"tr-122", "tr-142", "tr-511"},
    "kids": {f"tr-{n}" for n in range(486, 556)} | {"tr-441", "tr-445", "tr-446", "tr-449", "tr-450", "tr-460", "tr-470"},
    "desi": {
        "tr-69", "tr-104", "tr-122", "tr-142", "tr-150", "tr-222", "tr-254", "tr-286",
        "tr-453", "tr-473", "tr-485", "tr-512", "tr-513", "tr-521", "tr-524", "tr-526",
    },
}

_PACKS_BY_GAME = {
    "mind-dial": MIND_DIAL_PACKS,
    "great-minds": GREAT_MINDS_PACKS,
    "quick-bluff": QUICK_BLUFF_PACKS,
    "most-likely-to": MOST_LIKELY_PACKS,
    "trivia-showdown": TRIVIA_PACKS,
}


def theme_packs_for_game(game_id: str) -> List[Dict]:
    """Packs a host can pick for this game. Empty when the game has none."""
    packs = _PACKS_BY_GAME.get(game_id)
    if packs is None:
        return []
    return [p for p in THEME_PACKS if p["id"] == DEFAULT_THEME_PACK or p["id"] in packs]


def is_theme_pack(game_id: str, pack: str) -> bool:
    return any(p["id"] == pack for p in theme_packs_for_game(game_id))


def split_by_pack(game_id: str, pack: str, deck: List[Dict]) -> List[List[Dict]]:
    """Return [themed cards, the rest of the game's own deck]."""
    extra = _PACKS_BY_GAME.get(game_id, {}).get(pack)
    if extra is None:
        return [[], list(deck)]
    bank_ids = TRIVIA_BANK_PACK_IDS.get(pack, set()) if game_id == "trivia-showdown" else set()
    themed = list(extra) + [card for card in deck if card.get("id") in bank_ids]
    return [themed, [card for card in deck if card.get("id") not in bank_ids]]
