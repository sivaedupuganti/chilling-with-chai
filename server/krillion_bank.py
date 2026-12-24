"""Curated multi-answer niche trivia bank for Deep Dive (Krillion-style multiplayer).

Each prompt has many valid answers stratified into 6 rarity tiers:
  - plankton   (10 pts  / 100m): Most obvious, first-thought answers
  - too_clever (15 pts  / 150m): The "I'm being clever" trap everyone guesses
  - schooler   (30 pts  / 300m): Solid, well-known mid-tier answers
  - rare       (60 pts  / 600m): Uncommon, thoughtful answers
  - deep_cut   (85 pts  / 850m): Specialized, niche knowledge
  - krillion   (100 pts / 1000m): Ultra-obscure ocean-floor gems

Answer entries can be either a canonical string (e.g. "Flamingo") or a tuple
of (canonical_display_name, [list_of_aliases]) so shorthand/alternate names
match seamlessly.
"""

from typing import Dict, List, Tuple, Union

AnswerSpec = Union[str, Tuple[str, List[str]]]

DEEP_DIVE_TIERS: Dict[str, Dict] = {
    "krillion": {
        "id": "krillion",
        "label": "One in a Galaxy!",
        "shortLabel": "Galaxy",
        "points": 100,
        "depth": 1000,
        "zone": "Deep Space",
        "order": 6,
    },
    "deep_cut": {
        "id": "deep_cut",
        "label": "Interplanetary",
        "shortLabel": "Interplanetary",
        "points": 85,
        "depth": 850,
        "zone": "Outer Planets",
        "order": 5,
    },
    "rare": {
        "id": "rare",
        "label": "Lunar Orbit",
        "shortLabel": "Lunar",
        "points": 60,
        "depth": 600,
        "zone": "Lunar Space",
        "order": 4,
    },
    "schooler": {
        "id": "schooler",
        "label": "Low Orbit",
        "shortLabel": "Low Orbit",
        "points": 30,
        "depth": 300,
        "zone": "Low Earth Orbit",
        "order": 3,
    },
    "too_clever": {
        "id": "too_clever",
        "label": "Stratosphere Trap",
        "shortLabel": "Stratosphere",
        "points": 15,
        "depth": 150,
        "zone": "Stratosphere",
        "order": 2,
    },
    "plankton": {
        "id": "plankton",
        "label": "Liftoff",
        "shortLabel": "Liftoff",
        "points": 10,
        "depth": 100,
        "zone": "Troposphere",
        "order": 1,
    },
    "invalid": {
        "id": "invalid",
        "label": "Launch Scrubbed",
        "shortLabel": "Scrubbed",
        "points": 0,
        "depth": 0,
        "zone": "Launchpad",
        "order": 0,
    },
}

TIER_ORDER = ("plankton", "too_clever", "schooler", "rare", "deep_cut", "krillion")


def _expand_answers(tiers: Dict[str, List[AnswerSpec]]) -> Dict[str, List[Dict]]:
    """Normalize shorthand answer specs into JSON-serializable {name, aliases} dicts."""
    out: Dict[str, List[Dict]] = {}
    for tier_id in TIER_ORDER:
        entries = []
        for item in tiers.get(tier_id, []):
            if isinstance(item, tuple):
                name, aliases = item
                entries.append({"name": name, "aliases": list(aliases)})
            else:
                entries.append({"name": str(item), "aliases": []})
        out[tier_id] = entries
    return out


def _q(qid: str, category: str, text: str, hint: str, tiers: Dict[str, List[AnswerSpec]]) -> Dict:
    return {
        "id": qid,
        "category": category,
        "text": text,
        "hint": hint,
        "tiers": _expand_answers(tiers),
    }


DEEP_DIVE_QUESTIONS: List[Dict] = [
    _q(
        "dd-1",
        "Animals",
        "Name a bird that lives in or by water",
        "Think past backyard ducks and seagulls!",
        {
            "plankton": ["Duck", "Seagull", "Goose", "Swan", "Pelican", "Penguin", "Flamingo"],
            "too_clever": ["Puffin", "Albatross", "Heron", "Stork", "Kingfisher", "Osprey", "Loon"],
            "schooler": ["Crane", "Cormorant", "Mallard", "Sandpiper", "Ibis", "Egret", "Coot", "Tern", "Grebe", "Booby", "Gannet"],
            "rare": ["Avocet", "Bittern", "Curlew", "Dipper", "Eider", "Frigatebird", "Guillemot", "Merganser", "Moorhen", "Oystercatcher", "Petrel", "Plover", "Shearwater", "Spoonbill", "Teal", "Widgeon"],
            "deep_cut": ["Anhinga", "Auklet", "Fulmar", "Gallinule", "Godwit", "Jacana", "Murrelet", "Noddie", "Phalarope", "Razorbill", "Skimmer", "Skua", "Smew", "Stilt", "Turnstone", "Whimbrel"],
            "krillion": ["Finfoot", "Goldeneye", "Jaeger", "Limpkin", "Prion", "Sanderling", "Scoter", "Shoebill", "Shoveler", "Tropicbird", "Watercock", "Willet", "Xantus's Murrelet"],
        },
    ),
    _q(
        "dd-2",
        "Food & Fruit",
        "Name a fruit that grows on a tree",
        "Skip the grocery store front display!",
        {
            "plankton": ["Apple", "Orange", "Banana", "Peach", "Pear", "Cherry", "Mango", "Lemon", "Lime"],
            "too_clever": ["Kumquat", "Persimmon", "Pomegranate", "Avocado", "Fig", "Guava", "Lychee", "Starfruit", ("Coconut", ["Coco"])],
            "schooler": ["Apricot", "Plum", "Grapefruit", "Tangerine", "Nectarine", "Papaya", "Date", "Olive", "Mulberry", "Clementine", "Mandarin", "Jackfruit", "Durian"],
            "rare": ["Breadfruit", "Cherimoya", "Damson", "Loquat", "Pomelo", "Quince", "Rambutan", "Soursop", "Tamarind", "Yuzu", "Bergamot", "Carambola", "Longan", "Mangosteen", "Pawpaw", "Plantain"],
            "deep_cut": ["Ackee", "Bilimbi", "Calamansi", "Canistel", "Chico", "Citron", "Custard Apple", "Feijoa", "Jabuticaba", "Jujube", "Langsat", "Mamey", "Medlar", "Mirabelle", "Salak", "Sapodilla", "Sapote", "Star Apple"],
            "krillion": ["Bael", "Cupuacu", "Gac", "Ilama", "Imbe", "Kepel", "Lucuma", "Marang", "Nance", "Pequi", "Pulasan", "Santol", "Sorb", "Wampee", "Yangmei"],
        },
    ),
    _q(
        "dd-3",
        "Geography",
        "Name a country in Europe",
        "Big capitals barely clear the launchpad!",
        {
            "plankton": ["France", "Germany", "Italy", "Spain", ("United Kingdom", ["UK", "Britain", "England", "Great Britain"]), "Greece", "Portugal"],
            "too_clever": ["Andorra", "Liechtenstein", "Monaco", "San Marino", ("Vatican City", ["Vatican"]), "Iceland", "Luxembourg"],
            "schooler": ["Belgium", "Netherlands", "Switzerland", "Austria", "Sweden", "Norway", "Denmark", "Finland", "Ireland", "Poland", "Ukraine", "Romania", "Hungary", "Croatia", ("Czechia", ["Czech Republic"])],
            "rare": ["Albania", "Bulgaria", "Estonia", "Latvia", "Lithuania", "Malta", "Serbia", "Slovakia", "Slovenia", "Belarus", "Cyprus", "Georgia"],
            "deep_cut": [("Bosnia and Herzegovina", ["Bosnia"]), "Kosovo", "Moldova", "Montenegro", ("North Macedonia", ["Macedonia"])],
            "krillion": ["Faroe Islands", "Gibraltar", "Guernsey", "Isle of Man", "Jersey", "Transnistria"],
        },
    ),
    _q(
        "dd-4",
        "Music",
        "Name a musical instrument",
        "Leave the rock band on the launchpad!",
        {
            "plankton": ["Guitar", "Piano", "Drums", "Violin", "Flute", "Trumpet", "Saxophone"],
            "too_clever": ["Theremin", "Hurdy-Gurdy", "Didgeridoo", "Ukulele", "Bagpipes", "Ocarina", "Kalimba", "Accordion", "Harpsichord"],
            "schooler": ["Cello", "Clarinet", "Trombone", "Tuba", "Harp", "Banjo", "Harmonica", "Oboe", "Bassoon", "Xylophone", "Tambourine", "Bongos", "Mandolin", "Sitar", "Organ", "Triangle", "Cymbals"],
            "rare": ["Balalaika", "Celesta", "Concertina", "Cornet", "Djembe", "Dulcimer", "Euphonium", "Flugelhorn", "Glockenspiel", "Lute", "Marimba", "Melodica", "Pan Flute", "Piccolo", "Tabla", "Timpani", "Vibraphone", "Viola", "Zither"],
            "deep_cut": ["Bandoneon", "Baritone", "Bodhran", "Cajon", "Charango", "Clavichord", "Crumhorn", "Erhu", "Guzheng", "Hang Drum", "Kora", "Koto", "Mbira", "Oud", "Pipa", "Sarod", "Shamisen", "Sousaphone", "Veena"],
            "krillion": ["Alpenhorn", "Baryton", "Berimbau", "Carillon", "Chitarra Battente", "Glass Armonica", "Jaw Harp", "Nyckelharpa", "Ondes Martenot", "Rackett", "Sackbut", "Santoor", "Serpent", "Shawm", "Sistrum", "Vihuela"],
        },
    ),
    _q(
        "dd-5",
        "Animals",
        "Name an animal that lives in the ocean",
        "Think beyond sharks and dolphins!",
        {
            "plankton": ["Shark", "Whale", "Dolphin", "Octopus", "Fish", "Jellyfish", "Crab", "Turtle", ("Sea Turtle", ["Turtle"]), "Starfish"],
            "too_clever": ["Narwhal", "Blobfish", "Anglerfish", "Mantis Shrimp", "Axolotl", "Orca", "Krill", "Seahorse", "Manatee", "Platypus"],
            "schooler": ["Squid", "Lobster", "Shrimp", "Seal", "Walrus", "Stingray", "Manta Ray", "Clownfish", "Swordfish", "Tuna", "Salmon", "Eel", "Clam", "Oyster", "Mussel", "Coral", "Sea Urchin", "Barracuda", "Otter", "Sea Lion"],
            "rare": ["Anemone", "Barnacle", "Beluga", "Cuttlefish", "Dugong", "Flounder", "Grouper", "Halibut", "Hammerhead", "Herring", "Kraken", "Lamprey", "Lionfish", "Moray Eel", "Nautilus", "Porpoise", "Pufferfish", "Sardine", "Scallop", "Sea Cucumber", "Sunfish"],
            "deep_cut": ["Abalone", "Cobia", "Coelacanth", "Conch", "Goblin Shark", "Hagfish", "Horseshoe Crab", "Isopod", "Lanternfish", "Lumpsucker", "Mahi Mahi", "Moonfish", "Nudibranch", "Oarfish", "Remora", "Sand Dollar", "Sea Slug", "Siphonophore", "Vampire Squid", "Wrasse"],
            "krillion": ["Basking Shark", "Blenny", "Chimaera", "Comb Jelly", "Dumbo Octopus", "Fangtooth", "Frilled Shark", "Geoduck", "Grenadier", "Hatchetfish", "Leafy Seadragon", "Parrotfish", "Salp", "Sea Angel", "Sea Pig", "Tardigrade", "Tunicate", "Viperfish", "Wobbegong", "Yeti Crab"],
        },
    ),
    _q(
        "dd-6",
        "Science",
        "Name an element on the Periodic Table",
        "Oxygen and Gold barely leave the clouds!",
        {
            "plankton": ["Hydrogen", "Oxygen", "Carbon", "Gold", "Silver", "Iron", "Helium", "Nitrogen"],
            "too_clever": ["Tungsten", "Molybdenum", "Oganesson", "Bismuth", "Einsteinium", "Krypton", "Uranium", "Plutonium", "Ununoctium"],
            "schooler": ["Sodium", "Chlorine", "Calcium", "Potassium", "Copper", "Zinc", "Aluminum", ("Aluminium", ["Aluminum"]), "Mercury", "Lead", "Tin", "Nickel", "Neon", "Argon", "Sulfur", "Phosphorus", "Magnesium", "Silicon", "Titanium", "Platinum", "Lithium", "Boron", "Fluorine"],
            "rare": ["Antimony", "Arsenic", "Barium", "Beryllium", "Bromine", "Cadmium", "Cesium", "Chromium", "Cobalt", "Gallium", "Germanium", "Iodine", "Manganese", "Palladium", "Radium", "Radon", "Rubidium", "Selenium", "Strontium", "Vanadium", "Xenon", "Zirconium"],
            "deep_cut": ["Actinium", "Americium", "Astatine", "Berkelium", "Californium", "Cerium", "Curium", "Europium", "Francium", "Gadolinium", "Hafnium", "Indium", "Iridium", "Lanthanum", "Neodymium", "Niobium", "Osmium", "Polonium", "Rhodium", "Ruthenium", "Scandium", "Tantalum", "Tellurium", "Thallium", "Thorium", "Yttrium"],
            "krillion": ["Bohrium", "Copernicium", "Darmstadtium", "Dubnium", "Dysprosium", "Erbium", "Fermium", "Flerovium", "Hassium", "Holmium", "Lawrencium", "Livermorium", "Lutetium", "Meitnerium", "Mendelevium", "Moscovium", "Nihonium", "Nobelium", "Praseodymium", "Promethium", "Protactinium", "Rhenium", "Roentgenium", "Rutherfordium", "Samarium", "Seaborgium", "Technetium", "Tennessine", "Terbium", "Thulium", "Ytterbium"],
        },
    ),
    _q(
        "dd-7",
        "Sports",
        "Name an Olympic sport",
        "Everyone knows Swimming and Gymnastics!",
        {
            "plankton": ["Swimming", "Gymnastics", "Basketball", "Soccer", ("Football", ["Soccer"]), "Tennis", "Running", ("Track and Field", ["Track", "Athletics"])],
            "too_clever": ["Curling", "Breakdancing", ("Breaking", ["Breakdancing"]), "Fencing", "Archery", "Badminton", "Synchronized Swimming", "Skateboarding"],
            "schooler": ["Volleyball", "Boxing", "Wrestling", "Cycling", "Rowing", "Diving", "Golf", "Hockey", ("Field Hockey", ["Hockey"]), ("Ice Hockey", ["Hockey"]), "Skiing", "Snowboarding", "Figure Skating", "Weightlifting", "Judo", "Karate", "Taekwondo", "Table Tennis", ("Ping Pong", ["Table Tennis"]), "Surfing", "Baseball", "Softball"],
            "rare": ["Biathlon", "Bobsled", ("Bobsleigh", ["Bobsled"]), "Canoeing", "Dressage", "Equestrian", "Handball", "Kayaking", "Luge", "Marathon", "Rugby", "Sailing", "Skeleton", "Speed Skating", "Sport Climbing", "Triathlon", "Water Polo"],
            "deep_cut": ["BMX", "Decathlon", "Heptathlon", "Keirin", "Modern Pentathlon", "Nordic Combined", "Pole Vault", "Race Walking", "Rhythmic Gymnastics", "Shot Put", "Ski Jumping", "Steeplechase", "Trampoline", "Hammer Throw", "Javelin", "Discus"],
            "krillion": ["3x3 Basketball", "Artistic Swimming", "Canoe Slalom", "Cross-Country Skiing", "Eventing", "Freestyle Skiing", "Kayak Cross", "Madison", "Omnium", "Short Track", "Show Jumping", "Ski Mountaineering", "Skeet", "Tug of War"],
        },
    ),
    _q(
        "dd-8",
        "Food & Drink",
        "Name a type of cheese",
        "Cheddar and Mozzarella barely clear the clouds!",
        {
            "plankton": ["Cheddar", "Mozzarella", "Parmesan", "Swiss", "Brie", "Gouda", "American"],
            "too_clever": ["Gorgonzola", "Roquefort", "Manchego", "Halloumi", "Burrata", "Camembert", "Gruyere", "Feta"],
            "schooler": ["Provolone", "Monterey Jack", "Pepper Jack", "Colby", "Ricotta", "Blue Cheese", "Cream Cheese", "Cottage Cheese", "Goat Cheese", "Havarti", "Muenster", "Paneer", "Mascarpone", "Asiago", "Romano", "Fontina"],
            "rare": ["Chevre", "Cotija", "Edam", "Emmental", "Jarlsberg", "Limburger", "Neufchatel", "Oaxaca", "Pecorino", "Queso Fresco", "Raclette", "Stilton", "Taleggio", "Wensleydale"],
            "deep_cut": ["Appenzeller", "Boursin", "Caciocavallo", "Comte", "Danablu", "Double Gloucester", "Kasseri", "Kefalotyri", "Lancashire", "Mahon", "Mimolette", "Morbier", "Port Salut", "Red Leicester", "Reblochon", "Scamorza", "Tilsit"],
            "krillion": ["Abbaye de Belloc", "Banons", "Beaufort", "Brunost", "Cabrales", "Cantal", "Chaource", "Epoisses", "Garrotxa", "Humboldt Fog", "Idiazabal", "Livarot", "Maroilles", "Ossau-Iraty", "Pont-l'Eveque", "Saint-Nectaire", "Sbrinz", "Tetilla", "Tomme de Savoie", "Valencay"],
        },
    ),
    _q(
        "dd-9",
        "Geography",
        "Name a U.S. State",
        "California, Texas, and New York stay in low clouds!",
        {
            "plankton": ["California", "Texas", "New York", "Florida", "Hawaii", "Alaska", "Ohio"],
            "too_clever": ["Wyoming", "Delaware", "Rhode Island", "Montana", "Vermont", "North Dakota", "South Dakota"],
            "schooler": ["Arizona", "Colorado", "Georgia", "Illinois", "Massachusetts", "Michigan", "Nevada", "New Jersey", "North Carolina", "Oregon", "Pennsylvania", "Tennessee", "Virginia", "Washington", "Utah", "Alabama", "Louisiana", "Minnesota"],
            "rare": ["Connecticut", "Idaho", "Kentucky", "Maine", "Maryland", "Mississippi", "New Mexico", "Oklahoma", "South Carolina", "Wisconsin"],
            "deep_cut": ["Indiana", "Iowa", "Kansas", "Missouri", "New Hampshire"],
            "krillion": ["Arkansas", "Nebraska", "West Virginia"],
        },
    ),
    _q(
        "dd-10",
        "Colors",
        "Name a shade of blue",
        "Navy and Sky Blue are way too bright!",
        {
            "plankton": ["Navy", ("Navy Blue", ["Navy"]), "Sky Blue", "Baby Blue", "Light Blue", "Dark Blue", "Royal Blue", "Turquoise"],
            "too_clever": ["Cerulean", "Periwinkle", "Indigo", "Cyan", "Teal", "Cobalt", "Aquamarine", "Ultramarine"],
            "schooler": ["Aqua", "Azure", "Cornflower", "Denim", "Electric Blue", "Ice Blue", "Midnight Blue", "Powder Blue", "Robin's Egg", "Sapphire", "Slate Blue", "Steel Blue"],
            "rare": ["Aegean", "Arctic Blue", "Beryl", "Capri", "Carolina Blue", "Cadet Blue", "Dodger Blue", "Egyptian Blue", "Maya Blue", "Peacock Blue", "Prussian Blue", "Tiffany Blue", "Yale Blue"],
            "deep_cut": ["Air Force Blue", "Alice Blue", "Bice", "Bleu de France", "Byzantine Blue", "Delft Blue", "Glaucous", "Klein Blue", "Lapis", "Mazarine", "Oxford Blue", "Phthalo Blue", "Smalt", "Woad", "Zaffre"],
            "krillion": ["Caelum", "Ceron", "Han Blue", "Livid", "Majorelle Blue", "Manganese Blue", "Picton Blue", "Savoy Blue", "Uranian Blue", "Verditer", "YInMn Blue"],
        },
    ),
    _q(
        "dd-11",
        "Nature",
        "Name a type of tree",
        "Oak and Pine barely get off the ground!",
        {
            "plankton": ["Oak", "Pine", "Maple", "Palm", "Birch", "Willow", "Apple", "Redwood"],
            "too_clever": ["Baobab", "Banyan", "Sequoia", "Ginkgo", "Bonsai", "Eucalyptus", "Joshua Tree", "Dragon Tree"],
            "schooler": ["Ash", "Aspen", "Beech", "Cedar", "Cherry", "Chestnut", "Cypress", "Dogwood", "Elm", "Fir", "Hickory", "Magnolia", "Mahogany", "Olive", "Peach", "Poplar", "Spruce", "Sycamore", "Walnut"],
            "rare": ["Acacia", "Alder", "Balsa", "Boxwood", "Buckeye", "Catalpa", "Cottonwood", "Elder", "Hawthorn", "Hazel", "Hemlock", "Holly", "Juniper", "Larch", "Linden", "Locust", "Mangrove", "Mesquite", "Mulberry", "Pecan", "Persimmon", "Rowan", "Sassafras", "Teak", "Yew"],
            "deep_cut": ["Arbutus", "Basswood", "Carob", "Chinquapin", "Cork Oak", "Ebony", "Hornbeam", "Ironwood", "Jacaranda", "Kapok", "Kauri", "Laburnum", "Madrone", "Mimosa", "Monkey Puzzle", "Osage Orange", "Palo Verde", "Paulownia", "Rosewood", "Sandalwood", "Tamarack", "Tupelo"],
            "krillion": ["Algarrobo", "Amur Cork", "Arolla", "Cajeput", "Camphor", "Ceiba", "Gumbo Limbo", "Katsura", "Kowhai", "Lignum Vitae", "Manchineel", "Metasequoia", "Nutmeg", "Pohutukawa", "Quassia", "Rimu", "Serviceberry", "Sorbus", "Wollemi Pine", "Zelkova"],
        },
    ),
    _q(
        "dd-12",
        "Space",
        "Name something in our Solar System (not a planet)",
        "The Sun and Moon barely leave Earth's atmosphere!",
        {
            "plankton": ["Sun", "Moon", "Pluto", "Asteroid", "Comet", "Meteor", "Asteroid Belt"],
            "too_clever": ["Europa", "Titan", "Halley's Comet", "Kuiper Belt", "Oort Cloud", "Ceres", "Eris", "Phobos", "Deimos"],
            "schooler": ["Ganymede", "Callisto", "Io", "Triton", "Charon", "Enceladus", "Dwarf Planet", "Meteorite", "Solar Wind", "Saturn's Rings", "Space Dust", "Makemake", "Haumea"],
            "rare": ["Bennu", "Dione", "Hyperion", "Iapetus", "Mimas", "Miranda", "Oberon", "Rhea", "Sedna", "Tethys", "Titania", "Umbriel", "Vesta", "Pallas", "Hygiea", "Juno", "Voyager 1", "Voyager 2"],
            "deep_cut": ["Amalthea", "Ariel", "Arrokoth", "Chiron", "Cruithne", "Eros", "Gonggong", "Heliosphere", "Ida", "Itokawa", "Nereid", "Orcus", "Phoebe", "Proteus", "Psyche", "Quaoar", "Ryugu", "Shoemaker-Levy 9", "Trojan Asteroids"],
            "krillion": ["Adrastea", "Albiorix", "Apophis", "Calypso", "Dactyl", "Despina", "Epimetheus", "Galatea", "Helene", "Himalia", "Janus", "Larissa", "Methone", "Naiad", "Pan", "Pandora", "Prometheus", "Puck", "Sinope", "Sycorax", "Telesto", "Thalassa", "Varuna"],
        },
    ),
    _q(
        "dd-13",
        "Games",
        "Name a classic board game or tabletop game",
        "Monopoly and Chess won't fly far!",
        {
            "plankton": ["Monopoly", "Chess", "Checkers", "Scrabble", "Clue", ("Cluedo", ["Clue"]), "Uno", "Risk", "Sorry", "Life", ("The Game of Life", ["Life"])],
            "too_clever": ["Catan", ("Settlers of Catan", ["Catan"]), "Backgammon", "Go", "Mahjong", "Mancala", "Ticket to Ride", "Codenames", "Carcassonne"],
            "schooler": ["Battleship", "Candy Land", "Chutes and Ladders", ("Snakes and Ladders", ["Chutes and Ladders"]), "Connect Four", "Cranium", "Dominoes", "Jenga", "Ludo", "Operation", "Othello", "Parcheesi", "Pictionary", "Rummikub", "Scattergories", "Stratego", "Taboo", "Trivial Pursuit", "Twister", "Yahtzee"],
            "rare": ["Agricola", "Avalon", "Azul", "Bananagrams", "Blokus", "Boggle", "Chinese Checkers", "Cribbage", "Dixit", "Mastermind", "Mouse Trap", "Pandemic", "Payday", "Perfection", "Qwirkle", "Reversi", "Rummy", "Sequence", "Splendor", "Sushi Go", "Telestrations", "Trouble", "Wingspan"],
            "deep_cut": ["7 Wonders", "Acquire", "Betrayal at House on the Hill", "Camel Up", "Cascadia", "Chameleon", "Concordia", "Cosmic Encounter", "Crokinole", "Diplomacy", "Dominion", "Everdell", "Gloomhaven", "Hanabi", "Hnefatafl", "Hive", "Kingdomino", "Patchwork", "Power Grid", "Puerto Rico", "Root", "Santorini", "Scythe", "Shogi", "Small World", "Terraforming Mars", "Wavelength"],
            "krillion": ["Abalone", "Alquerque", "Arimaa", "Bagh-Chal", "Bohnanza", "Brass Birmingham", "Can't Stop", "Carrom", "Chaturanga", "El Grande", "Fanorona", "Fox and Geese", "Kalah", "Kubb", "Nine Men's Morris", "Oware", "Pachisi", "Quoridor", "Royal Game of Ur", "Senet", "Tak", "Tafl", "Tsuro", "Xiangqi", "Yinsh"],
        },
    ),
    _q(
        "dd-14",
        "Food & Drink",
        "Name a pasta shape",
        "Spaghetti and Macaroni stay grounded!",
        {
            "plankton": ["Spaghetti", "Macaroni", "Penne", "Fettuccine", "Lasagna", "Ravioli", "Rigatoni"],
            "too_clever": ["Farfalle", ("Bowtie", ["Farfalle"]), "Orzo", "Gnocchi", "Orecchiette", "Bucatini", "Cavatappi", "Tortellini", "Fusilli"],
            "schooler": ["Angel Hair", "Capellini", "Conchiglie", ("Shells", ["Conchiglie"]), "Elbow", "Linguine", "Manicotti", "Pappardelle", "Rotini", "Tagliatelle", "Vermicelli", "Ziti", "Cannelloni"],
            "rare": ["Agnolotti", "Campanelle", "Cavatelli", "Ditalini", "Gemelli", "Garganelli", "Mafaldine", "Mezzaluna", "Paccheri", "Pastina", "Radiatori", "Rotelle", "Strozzapreti", "Tagliolini", "Tortelloni", "Trofie"],
            "deep_cut": ["Acini di Pepe", "Anelli", "Bigoli", "Busiate", "Casarecce", "Casoncelli", "Corzetti", "Fideua", "Fregola", "Malloreddus", "Mezze Maniche", "Pici", "Pizzoccheri", "Reginette", "Sagne", "Scialatielli", "Spätzle", "Stelline", "Tajarin", "Zitoni"],
            "krillion": ["Bavette", "Calamarata", "Cannolicchi", "Capunti", "Cascatelli", "Cencioni", "Culingiones", "Fagottini", "Fileja", "Foglie d'Ulivo", "Gigli", "Gramigna", "Lanterne", "Lorighittas", "Lumaconi", "Maccheroncini", "Maltagliati", "Pansoti", "Quadrefiore", "Sacchettini", "Sorprese", "Strangozzi", "Testaroli", "Torchietti", "Vesuvio"],
        },
    ),
    _q(
        "dd-15",
        "Animals",
        "Name a dog breed",
        "Golden Retriever and Poodle are way too popular!",
        {
            "plankton": ["Golden Retriever", "Labrador", ("Labrador Retriever", ["Labrador", "Lab"]), "Poodle", "Bulldog", "Beagle", "Chihuahua", "German Shepherd", "Pug", "Husky"],
            "too_clever": ["Corgi", "Shiba Inu", "Dachshund", "Pomeranian", "Great Dane", "Dalmatian", "Border Collie", "French Bulldog", "Greyhound", "Basenji"],
            "schooler": ["Akita", "Basset Hound", "Bernese Mountain Dog", "Bichon Frise", "Bloodhound", "Boston Terrier", "Boxer", "Cocker Spaniel", "Collie", "Doberman", "Jack Russell", "Maltese", "Mastiff", "Newfoundland", "Pitbull", "Rottweiler", "Saint Bernard", "Samoyed", "Schnauzer", "Shih Tzu", "Whippet", "Yorkshire Terrier", ("Yorkie", ["Yorkshire Terrier"])],
            "rare": ["Afghan Hound", "Airedale", "Alaskan Malamute", "Australian Shepherd", "Borzoi", "Bull Terrier", "Cane Corso", "Cavalier King Charles", "Chow Chow", "English Setter", "Great Pyrenees", "Havanese", "Irish Setter", "Irish Wolfhound", "Lhasa Apso", "Papillon", "Pekingese", "Pointer", "Rhodesian Ridgeback", "Saluki", "Scottish Terrier", "Shar Pei", "Shetland Sheepdog", "Vizsla", "Weimaraner", "Westie"],
            "deep_cut": ["Affenpinscher", "Anatolian Shepherd", "Australian Cattle Dog", "Barbet", "Bearded Collie", "Bedlington Terrier", "Belgian Malinois", "Bergamasco", "Boerboel", "Bouvier des Flandres", "Briard", "Brittany", "Cairn Terrier", "Chesapeake Bay Retriever", "Clumber Spaniel", "Coton de Tulear", "Dandie Dinmont", "Finnish Spitz", "Flat-Coated Retriever", "Keeshond", "Kerry Blue Terrier", "Komondor", "Kuvasz", "Leonberger", "Norwegian Elkhound", "Pharaoh Hound", "Puli", "Schipperke", "Tibetan Mastiff"],
            "krillion": ["Azawakh", "Bolognese", "Bracco Italiano", "Canaan Dog", "Carolina Dog", "Cesky Terrier", "Chinook", "Cirneco dell'Etna", "Eurasier", "Glen of Imaal", "Hamiltonstovare", "Harrier", "Ibizan Hound", "Kooikerhondje", "Lagotto Romagnolo", "Lancashire Heeler", "Lowchen", "Lundehund", "Mudi", "Otterhound", "Patterdale", "Plott Hound", "Pumi", "Pyrenean Shepherd", "Sloughi", "Stabyhoun", "Swedish Vallhund", "Thai Ridgeback", "Xoloitzcuintli"],
        },
    ),
    _q(
        "dd-16",
        "Geography",
        "Name a capital city anywhere in the world",
        "Paris, London, Tokyo, and Washington DC stay low!",
        {
            "plankton": ["Paris", "London", "Tokyo", "Rome", ("Washington DC", ["Washington", "DC", "Washington D.C."]), "Berlin", "Madrid", "Beijing", "Moscow"],
            "too_clever": ["Canberra", "Ottawa", "Reykjavik", "Brasilia", "Kathmandu", "Ulaanbaatar", "Wellington", "Bern", "New Delhi"],
            "schooler": ["Amsterdam", "Athens", "Bangkok", "Brussels", "Budapest", "Buenos Aires", "Cairo", "Copenhagen", "Dublin", "Hanoi", "Helsinki", "Jakarta", "Lisbon", "Mexico City", "Nairobi", "Oslo", "Prague", "Seoul", "Singapore", "Stockholm", "Vienna", "Warsaw"],
            "rare": ["Abu Dhabi", "Addis Ababa", "Algiers", "Amman", "Ankara", "Astana", "Baku", "Belgrade", "Bogota", "Bucharest", "Caracas", "Dakar", "Dhaka", "Doha", "Havana", "Islamabad", "Kabul", "Kampala", "Kigali", "Kingston", "Kuala Lumpur", "Kyiv", "Lima", "Manila", "Montevideo", "Muscat", "Nicosia", "Panama City", "Quito", "Rabat", "Riga", "Riyadh", "San Jose", "Santiago", "Sarajevo", "Sofia", "Taipei", "Tallinn", "Tashkent", "Tbilisi", "Tehran", "Tirana", "Tunis", "Vilnius", "Zagreb"],
            "deep_cut": ["Abuja", "Accra", "Antananarivo", "Apia", "Ashgabat", "Asmara", "Asuncion", "Bamako", "Bandar Seri Begawan", "Banjul", "Basseterre", "Belmopan", "Bishkek", "Bissau", "Brazzaville", "Bridgetown", "Castries", "Chisinau", "Conakry", "Dili", "Djibouti", "Dodoma", "Dushanbe", "Freetown", "Gaborone", "Georgetown", "Harare", "Juba", "Khartoum", "Kinshasa", "Libreville", "Lilongwe", "Lome", "Luanda", "Lusaka", "Male", "Managua", "Manama", "Maputo", "Maseru", "Mbabane", "Monrovia", "Nassau", "Naypyidaw", "Niamey", "Nouakchott", "Ouagadougou", "Paramaribo", "Phnom Penh", "Podgorica", "Port Louis", "Port Moresby", "Port of Spain", "Port-au-Prince", "Praia", "Roseau", "San Salvador", "Skopje", "Suva", "Tegucigalpa", "Thimphu", "Tripoli", "Vaduz", "Valletta", "Victoria", "Vientiane", "Windhoek", "Yaounde", "Yerevan"],
            "krillion": ["Bujumbura", "Funafuti", "Gitega", "Honiara", "Kingstown", "Majuro", "Malabo", "Melekeok", "Moroni", "N'Djamena", "Ngerulmud", "Nuku'alofa", "Palikir", "Port Vila", "Porto-Novo", "Sao Tome", "South Tarawa", "St. George's", "St. John's", "Tarawa", "Yamoussoukro", "Yaren"],
        },
    ),
    _q(
        "dd-17",
        "Mythology",
        "Name a figure from Greek Mythology",
        "Zeus, Poseidon, and Hercules barely leave the pad!",
        {
            "plankton": ["Zeus", "Poseidon", "Hades", "Athena", "Apollo", "Aphrodite", "Hercules", ("Heracles", ["Hercules"]), "Medusa"],
            "too_clever": ["Persephone", "Hermes", "Artemis", "Ares", "Hephaestus", "Dionysus", "Icarus", "Achilles", "Odysseus", "Pegasus", "Cerberus"],
            "schooler": ["Hera", "Demeter", "Hestia", "Cronus", ("Kronos", ["Cronus"]), "Atlas", "Prometheus", "Pandora", "Midas", "Minotaur", "Orpheus", "Perseus", "Theseus", "Helen", "Sisyphus", "Narcissus", "Cyclops", "Hydra", "Sphinx", "Chiron"],
            "rare": ["Adonis", "Agamemnon", "Ajax", "Andromeda", "Antigone", "Ariadne", "Asclepius", "Bellerophon", "Calypso", "Cassandra", "Circe", "Daedalus", "Echo", "Electra", "Eros", "Eurydice", "Gaia", "Hector", "Helios", "Jason", "Medea", "Nemesis", "Nike", "Oedipus", "Orion", "Pan", "Patroclus", "Penelope", "Rhea", "Selene", "Tantalus", "Thanatos", "Typhon", "Uranus"],
            "deep_cut": ["Actaeon", "Aeolus", "Alcmene", "Amphitrite", "Ananke", "Atalanta", "Boreas", "Cadmus", "Calliope", "Cassiopeia", "Castor", "Charon", "Charybdis", "Clio", "Daphne", "Deimos", "Echidna", "Eos", "Epimetheus", "Erebus", "Eris", "Europa", "Ganymede", "Geryon", "Hebe", "Hecate", "Hypnos", "Iris", "Leda", "Leto", "Menelaus", "Mnemosyne", "Morpheus", "Nereus", "Nyx", "Peleus", "Phaethon", "Phobos", "Pollux", "Priam", "Psyche", "Scylla", "Semele", "Styx", "Telemachus", "Themis", "Thetis", "Triton", "Zephyrus"],
            "krillion": ["Achelous", "Aether", "Aglaea", "Alcyone", "Amalthea", "Antaeus", "Arachne", "Aristaeus", "Astraea", "Atropos", "Autolycus", "Bia", "Briareus", "Caeneus", "Calchas", "Ceto", "Chrysaor", "Clotho", "Coeus", "Crius", "Cymopoleia", "Deucalion", "Dione", "Eileithyia", "Elpis", "Enyo", "Erato", "Euphrosyne", "Euterpe", "Glaucus", "Harmonia", "Hemera", "Hyperion", "Iapetus", "Ixion", "Kratos", "Lachesis", "Lycaon", "Melpomene", "Metis", "Momus", "Notus", "Oceanus", "Oizys", "Pallas", "Pasiphae", "Peitho", "Phorcys", "Polyhymnia", "Pontus", "Proteus", "Sarpedon", "Silenus", "Talos", "Tartarus", "Terpsichore", "Tethys", "Thalia", "Tiresias", "Tithonus", "Triptolemus", "Urania", "Zelus"],
        },
    ),
    _q(
        "dd-18",
        "Food & Drink",
        "Name a spice or dried herb used in cooking",
        "Salt, Pepper, and Cinnamon stay near the ground!",
        {
            "plankton": ["Pepper", ("Black Pepper", ["Pepper"]), "Cinnamon", "Garlic", ("Garlic Powder", ["Garlic"]), "Paprika", "Oregano", "Basil", "Cumin", "Salt"],
            "too_clever": ["Saffron", "Cardamom", "Turmeric", "Star Anise", "Sumac", "Za'atar", "Fenugreek", "Nutmeg", "Clove", "Cayenne"],
            "schooler": ["Allspice", "Anise", "Bay Leaf", "Caraway", "Celery Seed", "Chili Powder", "Chives", "Cilantro", "Coriander", "Curry Powder", "Dill", "Fennel", "Garam Masala", "Ginger", "Marjoram", "Mint", "Mustard Seed", "Onion Powder", "Parsley", "Red Pepper Flakes", "Rosemary", "Sage", "Tarragon", "Thyme", "Vanilla"],
            "rare": ["Achiote", "Ajwain", "Amchur", "Annatto", "Asafoetida", ("Hing", ["Asafoetida"]), "Chervil", "Cream of Tartar", "Epazote", "Galangal", "Horseradish", "Juniper Berry", "Lavender", "Lemongrass", "Mace", "Nigella", "Pink Peppercorn", "Poppy Seed", "Savory", "Sesame Seed", "Sichuan Pepper", "Tamarind", "Wasabi", "White Pepper"],
            "deep_cut": ["Aleppo Pepper", "Berbere", "Black Cardamom", "Black Lime", "Cassia", "Celery Salt", "Chicory", "Cubeb", "Culantro", "Grains of Paradise", "Herbes de Provence", "Hyssop", "Kaffir Lime Leaf", "Kalonji", "Khmeli Suneli", "Kokum", "Lemon Verbena", "Long Pepper", "Lovage", "Mahlab", "Marigold", "Mastic", "Old Bay", "Pandan", "Ras el Hanout", "Shichimi", "Sorrel", "Urfa Biber"],
            "krillion": ["Advieh", "Aframomum", "Ajika", "Alkanet", "Anardana", "Baharat", "Borage", "Calamus", "Cicely", "Cudweed", "Dukkah", "Furikake", "Gomasio", "Gomashio", "Hoja Santa", "Korarima", "Lemon Myrtle", "Litsea", "Macis", "Mitmita", "Myrtle", "Panch Phoron", "Perilla", "Purslane", "Radhuni", "Sansho", "Shiso", "Tasmanian Pepperberry", "Tonka Bean", "Voatsiperifery", "Wattleseed", "Woodruff", "Zedoary"],
        },
    ),
    _q(
        "dd-19",
        "Science",
        "Name a bone in the human body",
        "Skull, Femur, and Rib barely lift off!",
        {
            "plankton": ["Skull", "Femur", "Rib", "Spine", "Jaw", "Pelvis", "Collarbone", "Kneecap"],
            "too_clever": ["Clavicle", "Patella", "Scapula", "Sternum", "Humerus", "Tibia", "Fibula", "Radius", "Ulna", "Coccyx", "Stirrup"],
            "schooler": ["Cranium", "Mandible", "Vertebra", "Breastbone", "Shoulder Blade", "Shinbone", "Tailbone", "Hip Bone", "Finger Bone", "Toe Bone", "Ankle Bone", "Wrist Bone", "Funny Bone"],
            "rare": ["Carpal", "Metacarpal", "Metatarsal", "Phalanx", ("Phalanges", ["Phalanx"]), "Sacrum", "Tarsal", "Maxilla", "Zygomatic", "Hyoid", "Ilium", "Ischium", "Pubis", "Calcaneus", "Talus", "Stapes", "Incus", "Malleus"],
            "deep_cut": ["Atlas", "Axis", "Ethmoid", "Frontal", "Lacrimal", "Manubrium", "Nasal", "Occipital", "Palatine", "Parietal", "Scaphoid", "Sphenoid", "Temporal", "Vomer", "Xiphoid", "Hammer", "Anvil"],
            "krillion": ["Capitate", "Cuboid", "Cuneiform", "Hamate", "Inferior Nasal Concha", "Lunate", "Navicular", "Pisiform", "Sesamoid", "Trapezium", "Trapezoid", "Triquetrum", "Wormian Bone"],
        },
    ),
    _q(
        "dd-20",
        "Movies & Stories",
        "Name a Pixar movie",
        "Toy Story, Finding Nemo, and Inside Out stay low!",
        {
            "plankton": ["Toy Story", "Finding Nemo", "The Incredibles", "Monsters Inc", ("Monsters, Inc.", ["Monsters Inc"]), "Up", "Cars", "Inside Out", "Coco"],
            "too_clever": ["WALL-E", ("Wall E", ["WALL-E"]), "Ratatouille", "Soul", "Brave", "Luca", "Turning Red", "Elemental"],
            "schooler": ["A Bug's Life", "Finding Dory", "Toy Story 2", "Toy Story 3", "Toy Story 4", "Incredibles 2", "Monsters University", "Cars 2", "Cars 3", "Onward", "Inside Out 2"],
            "rare": ["The Good Dinosaur", "Lightyear", "Elio"],
            "deep_cut": ["Bao", "For the Birds", "Geri's Game", "Knick Knack", "La Luna", "Lava", "Luxo Jr", "Piper", "Presto", "Tin Toy"],
            "krillion": ["Andre and Wally B", "Boundin", "Burrow", "Day & Night", "Float", "Kitbull", "Lifted", "Lou", "One Man Band", "Partly Cloudy", "Purl", "Red's Dream", "Sanjay's Super Team", "Smash and Grab", "Wind", "Your Friend the Rat"],
        },
    ),
    _q(
        "dd-21",
        "Nature",
        "Name a flower",
        "Rose, Tulip, and Sunflower barely clear the clouds!",
        {
            "plankton": ["Rose", "Tulip", "Daisy", "Sunflower", "Lily", "Dandelion", "Orchid"],
            "too_clever": ["Chrysanthemum", "Hydrangea", "Peony", "Hibiscus", "Lotus", "Lavender", "Daffodil", "Marigold", "Carnation"],
            "schooler": ["Azalea", "Begonia", "Bluebell", "Buttercup", "Camellia", "Clover", "Cosmos", "Crocus", "Dahlia", "Forget-Me-Not", "Freesia", "Gardenia", "Geranium", "Gladiolus", "Honeysuckle", "Iris", "Jasmine", "Lilac", "Magnolia", "Morning Glory", "Pansy", "Petunia", "Poppy", "Primrose", "Snapdragon", "Violet", "Zinnia"],
            "rare": ["Amaryllis", "Anemone", "Aster", "Bird of Paradise", "Bleeding Heart", "Bougainvillea", "Calla Lily", "Clematis", "Columbine", "Cornflower", "Delphinium", "Edelweiss", "Foxglove", "Fuchsia", "Heather", "Hollyhock", "Hyacinth", "Larkspur", "Lupine", "Mimosa", "Narcissus", "Nasturtium", "Oleander", "Phlox", "Poinsettia", "Ranunculus", "Rhododendron", "Sweet Pea", "Tiger Lily", "Verbena", "Wisteria"],
            "deep_cut": ["Aconite", "Agapanthus", "Allium", "Alstroemeria", "Amaranth", "Balsam", "Bells of Ireland", "Bergamot", "Black-Eyed Susan", "Calendula", "Campanula", "Celosia", "Cineraria", "Clarkia", "Coreopsis", "Cyclamen", "Dianthus", "Echinacea", "Frangipani", "Gaillardia", "Gazania", "Gentian", "Gerbera", "Heliotrope", "Hellebore", "Impatiens", "Kalanchoe", "Lantana", "Lisianthus", "Lobelia", "Nemophila", "Nigella", "Oxalis", "Passiflora", "Plumeria", "Protea", "Salvia", "Scabiosa", "Statice", "Stock", "Sweet William", "Tuberose", "Yarrow"],
            "krillion": ["Achimenes", "Adonis", "Ageratum", "Alkanet", "Anthurium", "Arabis", "Armeria", "Asphodel", "Astilbe", "Aubrieta", "Bellflower", "Borage", "Buddleia", "Calceolaria", "Canna", "Celandine", "Centaurea", "Chionodoxa", "Clivia", "Coleus", "Corydalis", "Crocosmia", "Dicentra", "Doronicum", "Epiphyllum", "Eranthis", "Eryngium", "Eustoma", "Fritillaria", "Gaura", "Geum", "Godetia", "Hemerocallis", "Heuchera", "Iberis", "Ixia", "Kniphofia", "Liatris", "Linaria", "Lunaria", "Lychnis", "Mallow", "Meconopsis", "Mignonette", "Monarda", "Muscari", "Nemesia", "Nerine", "Nymphaea", "Oenothera", "Ornithogalum", "Osteospermum", "Penstemon", "Plumbago", "Polianthes", "Pulsatilla", "Rafflesia", "Rudbeckia", "Saponaria", "Schizanthus", "Scilla", "Sedum", "Silene", "Sisyrinchium", "Snowdrop", "Solidago", "Sparaxis", "Spirea", "Tansy", "Thrift", "Tithonia", "Trillium", "Trollius", "Ursinia", "Valerian", "Vinca", "Wallflower", "Zantedeschia"],
        },
    ),
    _q(
        "dd-22",
        "Geography",
        "Name a major river in the world",
        "Nile, Amazon, and Mississippi stay grounded!",
        {
            "plankton": ["Nile", "Amazon", "Mississippi", "Thames", "Ganges", ("Ganga", ["Ganges"]), "Yangtze", "Colorado"],
            "too_clever": ["Danube", "Euphrates", "Tigris", "Rhine", "Seine", "Congo", "Mekong", "Volga", "Missouri", "Rio Grande"],
            "schooler": ["Columbia", "Hudson", "Indus", "Jordan", "Niger", "Ohio", "Potomac", "St. Lawrence", "Tiber", "Yellow River", "Yukon", "Zambezi", "Brahmaputra", "Delaware"],
            "rare": ["Amur", "Arkansas", "Clyde", "Dnieper", "Don", "Douro", "Elbe", "Godavari", "Irrawaddy", "Krishna", "Lena", "Loire", "Mackenzie", "Murray", "Narmada", "Ob", "Orinoco", "Parana", "Rhone", "Po", "Shannon", "Snake", "Tagus", "Tennessee", "Ural", "Vistula", "Yamuna", "Yenisei"],
            "deep_cut": ["Amu Darya", "Arno", "Cauvery", ("Kaveri", ["Cauvery"]), "Chao Phraya", "Darling", "Dniester", "Drava", "Ebro", "Fraser", "Garonne", "Gila", "Guadalquivir", "Limpopo", "Madeira", "Magdalena", "Meuse", "Moselle", "Oder", "Okavango", "Orange", "Pecos", "Platte", "Purus", "Red River", "Rubicon", "Salween", "Sao Francisco", "Sava", "Senegal", "Severn", "Syr Darya", "Tocantins", "Trent", "Uruguay", "Wabash", "Waikato", "Weser", "Yellowstone"],
            "krillion": ["Aldan", "Angara", "Apure", "Atrato", "Beni", "Brazos", "Chambal", "Cimarron", "Cuyahoga", "Des Moines", "Dordogne", "Dvina", "Ems", "Essequibo", "Fly", "Gambia", "Guadiana", "Housatonic", "Inn", "Irtysh", "Japurá", "Jubba", "Kama", "Kasai", "Kolyma", "Kura", "Liao", "Mahanadi", "Mamoré", "Marne", "Minho", "Murrumbidgee", "Negro", "Nelson", "Oka", "Ouse", "Paraguay", "Pechora", "Pilcomayo", "Prut", "Sabine", "San Joaquin", "Saskatchewan", "Scheldt", "Sepik", "Shire", "Songhua", "Spree", "Susquehanna", "Tapti", "Tarim", "Tisza", "Tunguska", "Ubangi", "Vltava", "Volta", "Xingu", "Yalu", "Zaire"],
        },
    ),
    _q(
        "dd-23",
        "Food & Drink",
        "Name a vegetable",
        "Broccoli, Carrot, and Potato stay on the launchpad!",
        {
            "plankton": ["Carrot", "Broccoli", "Potato", "Spinach", "Lettuce", "Onion", "Corn", "Peas", "Tomato", "Cucumber", "Celery"],
            "too_clever": ["Kohlrabi", "Rutabaga", "Jicama", "Romanesco", "Bok Choy", "Artichoke", "Asparagus", "Brussel Sprout", ("Brussels Sprout", ["Brussel Sprout"]), "Eggplant", ("Aubergine", ["Eggplant"]), "Kale", "Radish", "Beet"],
            "schooler": ["Bell Pepper", "Cabbage", "Cauliflower", "Chard", "Collard Greens", "Garlic", "Green Bean", "Leek", "Mushroom", "Okra", "Parsnip", "Pumpkin", "Scallion", "Shallot", "Squash", "Sweet Potato", "Turnip", "Yam", "Zucchini", ("Courgette", ["Zucchini"])],
            "rare": ["Arugula", "Broccolini", "Butternut Squash", "Cassava", "Celeriac", "Chayote", "Chicory", "Daikon", "Edamame", "Endive", "Escarole", "Fennel", "Fiddlehead", "Horseradish", "Lotus Root", "Mustard Greens", "Napa Cabbage", "Radicchio", "Rhubarb", "Snap Pea", "Snow Pea", "Spaghetti Squash", "Taro", "Tomatillo", "Water Chestnut", "Watercress", "Yuca"],
            "deep_cut": ["Acorn Squash", "Bitter Melon", "Burdock", "Calabash", "Cardoon", "Choy Sum", "Crosne", "Dandelion Greens", "Delicata", "Drumstick", "Gai Lan", "Hearts of Palm", "Jerusalem Artichoke", ("Sunchoke", ["Jerusalem Artichoke"]), "Kabocha", "Komatsuna", "Malanga", "Mizuna", "Moringa", "Nopales", "Purslane", "Rapini", ("Broccoli Rabe", ["Rapini"]), "Salsify", "Samphire", "Sorrel", "Tatsoi", "Yacon"],
            "krillion": ["Arracacha", "Bitterleaf", "Celtuce", "Chaya", "Cress", "Culantro", "Good King Henry", "Hamburg Parsley", "Kangkong", "Kurrat", "Luffa", "Mache", "Mashua", "Miner's Lettuce", "Oca", "Orach", "Parval", "Pointed Gourd", "Ramps", "Scorzonera", "Sea Kale", "Skirret", "Snake Gourd", "Tinda", "Tindora", "Ulluco", "Urad", "Wasabia", "Winged Bean", "Yardlong Bean"],
        },
    ),
    _q(
        "dd-24",
        "Animals",
        "Name a dinosaur or prehistoric reptile",
        "T-Rex and Triceratops stay grounded!",
        {
            "plankton": [("Tyrannosaurus Rex", ["T-Rex", "T Rex", "Tyrannosaurus"]), "Triceratops", "Stegosaurus", "Velociraptor", "Brontosaurus", "Pterodactyl", "Brachiosaurus"],
            "too_clever": ["Ankylosaurus", "Spinosaurus", "Diplodocus", "Parasaurolophus", "Pachycephalosaurus", "Allosaurus", "Mosasaurus", "Plesiosaurus", "Iguanodon"],
            "schooler": ["Apatosaurus", "Archaeopteryx", "Carnotaurus", "Compsognathus", "Corythosaurus", "Deinonychus", "Dilophosaurus", "Dimetrodon", "Gallimimus", "Giganotosaurus", "Maiasaura", "Megalosaurus", "Oviraptor", "Pteranodon", "Quetzalcoatlus", "Styracosaurus", "Troodon", "Utahraptor"],
            "rare": ["Acrocanthosaurus", "Albertosaurus", "Amargasaurus", "Argentinosaurus", "Baryonyx", "Camarasaurus", "Carcharodontosaurus", "Ceratosaurus", "Coelophysis", "Cryolophosaurus", "Dreadnoughtus", "Edmontosaurus", "Gorgosaurus", "Hadrosaurus", "Herrerasaurus", "Kentrosaurus", "Kronosaurus", "Lambeosaurus", "Liopleurodon", "Microraptor", "Ornithomimus", "Plateosaurus", "Protoceratops", "Saurolophus", "Struthiomimus", "Suchomimus", "Tarbosaurus", "Therizinosaurus", "Torosaurus"],
            "deep_cut": ["Abelisaurus", "Achelousaurus", "Alioramus", "Anzu", "Australovenator", "Barosaurus", "Camptosaurus", "Caudipteryx", "Centrosaurus", "Chasmosaurus", "Citipati", "Concavenator", "Daspletosaurus", "Deinosuchus", "Dryosaurus", "Dunkleosteus", "Einiosaurus", "Eoraptor", "Euoplocephalus", "Gastonia", "Gigantoraptor", "Ichthyosaurus", "Irritator", "Kosmoceratops", "Leaellynasaura", "Mamenchisaurus", "Mapusaurus", "Massospondylus", "Minmi", "Mononykus", "Muttaburrasaurus", "Nodosaurus", "Pachyrhinosaurus", "Patagotitan", "Polacanthus", "Psittacosaurus", "Rugops", "Saltasaurus", "Sauroposeidon", "Scelidosaurus", "Shantungosaurus", "Shunosaurus", "Sinornithosaurus", "Stygimoloch", "Supersaurus", "Tenontosaurus", "Titanosaurus", "Torvosaurus", "Tsintaosaurus", "Yangchuanosaurus", "Zuniceratops"],
            "krillion": ["Aardonyx", "Abrictosaurus", "Aegyptosaurus", "Afrovenator", "Agilisaurus", "Alamosaurus", "Alxasaurus", "Ampelosaurus", "Anchiornis", "Apatoraptor", "Appalachiosaurus", "Aragosaurus", "Bagaceratops", "Balaur", "Bambiraptor", "Beipiaosaurus", "Bonitasaura", "Buitreraptor", "Chilesaurus", "Dacentrurus", "Deltadromeus", "Diabloceratops", "Dromaeosaurus", "Dryptosaurus", "Eocarcharia", "Eotyrannus", "Epidexipteryx", "Erketu", "Fukuiraptor", "Guanlong", "Halszkaraptor", "Hesperosaurus", "Huayangosaurus", "Hypsilophodon", "Incisivosaurus", "Jakapil", "Jeholosaurus", "Jobaria", "Juratyrant", "Kaatedocus", "Khaan", "Kotasaurus", "Kritosaurus", "Kulindadromeus", "Liaoningosaurus", "Limusaurus", "Lufengosaurus", "Maip", "Majungasaurus", "Masiakasaurus", "Megalodon", "Mei", "Miragaia", "Mussaurus", "Nanuqsaurus", "Nasutoceratops", "Neovenator", "Nigersaurus", "Noasaurus", "Nothronychus", "Olorotitan", "Orkoraptor", "Ornitholestes", "Othnielia", "Ouranosaurus", "Oxalaia", "Pantydraco", "Pelecanimimus", "Pentaceratops", "Piatnitzkysaurus", "Pinacosaurus", "Pisanosaurus", "Procompsognathus", "Puertasaurus", "Qianzhousaurus", "Rajasaurus", "Rapetosaurus", "Regaliceratops", "Rhabdodon", "Rhoetosaurus", "Rinchenia", "Saurornithoides", "Scutellosaurus", "Secernosaurus", "Segnosaurus", "Siamotyrannus", "Sinosauropteryx", "Skorpiovenator", "Spiclypeus", "Spinophorosaurus", "Staurikosaurus", "Stegoceras", "Talarurus", "Tanycolagreus", "Tarchia", "Thescelosaurus", "Tianyulong", "Tuojiangosaurus", "Tylosaurus", "Udanoceratops", "Unenlagia", "Vagaceratops", "Vulcanodon", "Wuerhosaurus", "Xenoceratops", "Yi Qi", "Yutyrannus", "Zalmoxes", "Zuul"],
        },
    ),
    _q(
        "dd-25",
        "Everyday",
        "Name a type of hat or headwear",
        "Baseball cap and Beanie barely lift off!",
        {
            "plankton": ["Baseball Cap", ("Cap", ["Baseball Cap"]), "Beanie", "Cowboy Hat", "Top Hat", "Fedora", "Sombrero", "Beret", "Sun Hat", "Helmet"],
            "too_clever": ["Trilby", "Fez", "Bowler", ("Derby", ["Bowler"]), "Panama Hat", "Bucket Hat", "Ushanka", "Deerstalker", "Pork Pie", "Turban"],
            "schooler": ["Bandana", "Bonnet", "Boater", "Chef Hat", "Crown", "Fascinator", "Flat Cap", "Graduation Cap", ("Mortarboard", ["Graduation Cap"]), "Hard Hat", "Newsboy Cap", "Pillbox", "Sailor Hat", "Santa Hat", "Ski Mask", "Snapback", "Straw Hat", "Tam o' Shanter", "Tiara", "Trucker Hat", "Visor", "Wizard Hat"],
            "rare": ["Balaclava", "Bicorn", "Boonie Hat", "Busby", "Cloche", "Coonskin Cap", "Dunce Cap", "Garrison Cap", "Homburg", "Kepi", "Kippah", ("Yarmulke", ["Kippah"]), "Kufi", "Mitre", "Peaked Cap", "Pith Helmet", "Shako", "Slouch Hat", "Stetson", "Toque", "Tricorn", "Wimple"],
            "deep_cut": ["Akubra", "Ascot Cap", "Bearskin", "Biretta", "Breton", "Capirote", "Cavalier Hat", "Chullo", "Coif", "Conical Hat", "Cossack Hat", "Crusher Cap", "Glengarry", "Hennin", "Jester Hat", "Karakul", "Keffiyeh", "Liripipe", "Montera", "Non La", "Pakol", "Phrygian Cap", "Pickelhaube", "Shapka", "Songkok", "Sou'wester", "Taqiyah", "Tyrolean", "Zucchetto"],
            "krillion": ["Barretina", "Bascinet", "Bauta", "Bycocket", "Calpack", "Cappello Romano", "Capotain", "Chaperon", "Chupalla", "Corno Ducale", "Doppa", "Escoffion", "Funj", "Gatsby", "Ghillie", "Gondolier Hat", "Havelock", "Kamilavka", "Karabush", "Klobuk", "Kokochnik", "Kufiya", "Loom", "Makhila", "Monmouth Cap", "Montenegrin Cap", "Morion", "Orenburg", "Papakha", "Pecos", "Petasos", "Pilos", "Qeleshe", "Rogatywka", "Salakot", "Shtreimel", "Spodik", "Stormy Kromer", "Sukhothai", "Tubeteika", "Vueltiao", "Wideawake"],
        },
    ),
    _q(
        "dd-26",
        "Animals",
        "Name an insect or bug",
        "Ant, Bee, and Butterfly stay close to Earth!",
        {
            "plankton": ["Ant", "Bee", "Butterfly", "Ladybug", "Fly", "Mosquito", "Beetle", "Spider", "Grasshopper", "Cockroach"],
            "too_clever": ["Praying Mantis", ("Mantis", ["Praying Mantis"]), "Dragonfly", "Firefly", "Cicada", "Stick Bug", "Dung Beetle", "Scarab", "Centipede", "Millipede", "Wasp"],
            "schooler": ["Aphid", "Bumblebee", "Caterpillar", "Cricket", "Earwig", "Flea", "Gnat", "Hornet", "Horsefly", "June Bug", "Katydid", "Locust", "Moth", "Pill Bug", ("Roly Poly", ["Pill Bug"]), "Scorpion", "Silverfish", "Stink Bug", "Termite", "Tick", "Weevil", "Yellowjacket"],
            "rare": ["Antlion", "Atlas Moth", "Bedbug", "Boll Weevil", "Botfly", "Caddisfly", "Carpet Beetle", "Click Beetle", "Crane Fly", "Damselfly", "Dobsonfly", "Fire Ant", "Goliath Beetle", "Hercules Beetle", "Hoverfly", "Lacewing", "Leafhopper", "Louse", "Luna Moth", "Mayfly", "Midge", "Monarch", "Rhinoceros Beetle", "Sawfly", "Stag Beetle", "Tsetse Fly", "Walking Stick", "Water Strider"],
            "deep_cut": ["Ambush Bug", "Bark Beetle", "Blister Beetle", "Bombardier Beetle", "Boxelder Bug", "Burying Beetle", "Carabid", "Chigger", "Chinch Bug", "Cochineal", "Darkling Beetle", "Deathwatch Beetle", "Flesh Fly", "Fruit Fly", "Fungus Gnat", "Giant Water Bug", "Harlequin Bug", "Ichneumon", "Jewel Beetle", "Kudzu Bug", "Lanternfly", "Leafcutter Ant", "Longhorn Beetle", "Mealybug", "Mole Cricket", "Oil Beetle", "Owlfly", "Planthopper", "Robber Fly", "Rove Beetle", "Scorpionfly", "Shield Bug", "Skipper", "Snakefly", "Spittlebug", "Springtail", "Stonefly", "Swallowtail", "Thrips", "Tiger Beetle", "Treehopper", "Velvet Ant", "Vinegaroon", "Water Boatman", "Whirligig Beetle", "Woodlouse"],
            "krillion": ["Alderfly", "Backswimmer", "Bat Fly", "Bee Fly", "Bess Beetle", "Biting Midge", "Booklouse", "Bristletail", "Cuckoo Wasp", "Dance Fly", "Diplura", "Embiid", "Ensign Wasp", "Fairyfly", "Fig Wasp", "Fishfly", "Flat Bug", "Gall Midge", "Gladiator Bug", "Grylloblattid", "Hangfly", "Humpbacked Fly", "Louse Fly", "Mantis Shrimp", "Mantisfly", "Marsh Fly", "Moth Fly", "Mud Dauber", "Net-Winged Midge", "Notonectid", "Paper Wasp", "Pelecinid", "Phorid Fly", "Proturan", "Psyllid", "Rock Crawler", "Sandfly", "Scale Insect", "Shore Fly", "Snipe Fly", "Soldier Fly", "Stalk-Eyed Fly", "Strepsipteran", "Tachinid Fly", "Tarantula Hawk", "Thread-Legged Bug", "Toad Bug", "Twisted-Wing", "Webspinner", "Whitefly", "Zorapteran"],
        },
    ),
    _q(
        "dd-27",
        "Food & Drink",
        "Name a dessert from anywhere in the world",
        "Cake, Ice Cream, and Brownies barely leave the ground!",
        {
            "plankton": ["Cake", "Ice Cream", "Cookie", "Brownie", "Pie", "Cupcake", "Donut", ("Doughnut", ["Donut"]), "Cheesecake", "Pudding"],
            "too_clever": ["Tiramisu", "Creme Brulee", "Baklava", "Churros", "Mochi", "Macaron", "Gelato", "Cannoli", "Flan", "Gulab Jamun", "Panna Cotta"],
            "schooler": ["Apple Pie", "Banana Split", "Biscotti", "Cobbler", "Crepe", "Crisp", "Custard", "Eclair", "Fudge", "Jalebi", "Key Lime Pie", "Kulfi", "Lemon Bar", "Mousse", "Muffin", "Parfait", "Pavlova", "Profiterole", "Rice Pudding", "Shortcake", "Sorbet", "Souffle", "Strudel", "Sundae", "Tart", "Tres Leches", "Trifle", "Waffle"],
            "rare": ["Affogato", "Alfajor", "Baked Alaska", "Banoffee Pie", "Beignet", "Black Forest Cake", "Blondie", "Bolo", "Bread Pudding", "Brigadeiro", "Clafoutis", "Croquembouche", "Galette", "Halwa", "Kheer", "Knafeh", ("Kunafa", ["Knafeh"]), "Lamington", "Madeleine", "Mille-Feuille", "Nanaimo Bar", "Paczki", "Palmier", "Panettone", "Payasam", "Pecan Pie", "Petit Four", "Rasgulla", "Rasmalai", "Rugelah", "Sacher Torte", "Semifreddo", "Sfogliatella", "Sticky Toffee Pudding", "Taiyaki", "Zeppole"],
            "deep_cut": ["Amaretti", "Baba au Rhum", "Battenberg", "Bavarois", "Beijinho", "Bienenstich", "Bingsu", "Bolo de Rolo", "Bostock", "Buko Pandan", "Canele", "Cendol", "Charlotte", "Chè", "Chestnut Cake", "Crostata", "Dacquoise", "Dobos Torte", "Dorayaki", "Eton Mess", "Far Breton", "Financier", "Floating Island", "Frangipane", "Galaktoboureko", "Gajar Halwa", "Genoise", "Halo-Halo", "Kaiserschmarrn", "Kouign-Amann", "Kransekake", "Kulfi Falooda", "Laddu", "Loukoumades", "Malva Pudding", "Mango Sticky Rice", "Marzipan", "Medovik", "Melktert", "Modak", "Mooncake", "Mysore Pak", "Opera Cake", "Paris-Brest", "Pastel de Nata", "Peda", "Picarones", "Pionono", "Polvoron", "Pootharekulu", "Qatayef", "Quindim", "Rabanada", "Sago", "Sandesh", "Shrikhand", "Sopaipilla", "Stollen", "Suspiro Limeno", "Syltkaka", "Tarte Tatin", "Torta Caprese", "Turron", "Ube Halaya", "Watalappan", "Yokan", "Zabaglione"],
            "krillion": ["Aish el Saraya", "Almond Tofu", "Anmitsu", "Arany Galuska", "Ashure", "Basbousa", "Bebinca", "Bibingka", "Blamanche", "Bolo Rei", "Bomboloni", "Borek", "Brandy Snap", "Buñuelo", "Cassata", "Castella", "Cazuela", "Chhena Poda", "Chiboust", "Chomchom", "Churchkhela", "Colomba", "Cremeschnitte", "Dadar Gulung", "Daifuku", "Dampfnudel", "Double Ka Meetha", "Eccles Cake", "Esterhazy Torte", "Faworki", "Flaugnarde", "Flognarde", "Fudge Ripple", "Gavotte", "Ghevar", "Gibanica", "Goja", "Gugelhupf", "Imarti", "Jangri", "Kajukatli", "Kalakand", "Khao Niao Mamuang", "Khaja", "Klepon", "Kladdkaka", "Kremowka", "Kue Lapis", "Kürtőskalács", "Leche Flan", "Lokum", "Ma'amoul", "Maja Blanca", "Makowiec", "Malpua", "Mamon", "Maritozzo", "Mazurek", "Mekitsa", "Meringata", "Millefoglie", "Muhallebi", "Nankhatai", "Obwarzanek", "Oliebollen", "Om Ali", "Pandi", "Panforte", "Pantua", "Papanasi", "Pastiera", "Patishapta", "Peshawari", "Pignoli", "Pithivier", "Poffertjes", "Praline", "Punschkrapfen", "Qubani Ka Meetha", "Rabri", "Revani", "Rizogalo", "Rocher", "Roscón", "Rote Grütze", "Saffron Bun", "Salzburger Nockerl", "Samsa", "Sernik", "Seviyan", "Shahi Tukda", "Sheer Khurma", "Sohan", "Spekkoek", "Struffoli", "Syrniki", "Tangyuan", "Teurgoule", "Torta Setteveli", "Tulumba", "Vatrushka", "Wagashi", "Zerde", "Zuppa Inglese"],
        },
    ),
    _q(
        "dd-28",
        "Geography",
        "Name an island anywhere on Earth",
        "Hawaii, Iceland, and Madagascar stay close to Earth!",
        {
            "plankton": ["Hawaii", "Iceland", "Greenland", "Madagascar", "Australia", "Cuba", "Jamaica", "Ireland", ("Great Britain", ["Britain", "UK"])],
            "too_clever": ["Galapagos", "Easter Island", "Bali", "Santorini", "Borneo", "Tasmania", "Cyprus", "Fiji", "Sicily", "Maui", "Oahu"],
            "schooler": ["Aruba", "Bahamas", "Barbados", "Bermuda", "Capri", "Corsica", "Crete", "Dominican Republic", "Haiti", "Honshu", "Ibiza", "Java", "Kauai", "Key West", "Long Island", "Majorca", ("Mallorca", ["Majorca"]), "Malta", "Manhattan", "Mykonos", "New Guinea", "New Zealand", "Puerto Rico", "Sardinia", "Sri Lanka", "Sumatra", "Tahiti", "Taiwan", "Trinidad", "Vancouver Island"],
            "rare": ["Alcatraz", "Antigua", "Azores", "Baffin Island", "Bora Bora", "Cabo Verde", "Canary Islands", "Cebu", "Corfu", "Curacao", "Dominica", "Elba", "Faroe Islands", "Gran Canaria", "Grenada", "Guadeloupe", "Guam", "Hispaniola", "Hokkaido", "Isle of Man", "Isle of Wight", "Jeju", "Jersey", "Kodiak", "Kyushu", "Lanzarote", "Luzon", "Madeira", "Maldives", "Martha's Vineyard", "Martinique", "Mauritius", "Menorca", "Mindanao", "Nantucket", "Newfoundland", "Okinawa", "Palawan", "Prince Edward Island", "Reunion", "Rhodes", "Saipan", "Samoa", "Seychelles", "Shikoku", "Skye", "St. Lucia", "Sulawesi", "Tenerife", "Tobago", "Tonga", "Zanzibar"],
            "deep_cut": ["Aland", "Ambon", "Andros", "Anglesey", "Anguilla", "Annobon", "Anticosti", "Arran", "Ascension", "Attu", "Banks Island", "Barrow Island", "Bikini Atoll", "Bioko", "Bonaire", "Bougainville", "Bouvet", "Cabo", "Cape Breton", "Catalina", "Chiloe", "Christmas Island", "Cocos", "Cozumel", "Devon Island", "Diego Garcia", "Ellesmere", "Falkland", "Fernando de Noronha", "Flores", "Fraser Island", "Fuerteventura", "Gotland", "Guernsey", "Hainan", "Halmahera", "Hebrides", "Hvar", "Ischia", "Islay", "Jan Mayen", "Kangaroo Island", "Kerguelen", "Kiritimati", "Komodo", "Kos", "Lamu", "Langkawi", "Lesbos", "Lewis", "Lombok", "Lord Howe", "Macquarie", "Marajo", "Margarita", "Mayotte", "Melville", "Midway", "Milos", "Moorea", "Montserrat", "Mull", "Nauru", "Naxos", "Nevis", "New Britain", "New Caledonia", "New Ireland", "Niue", "Norfolk", "Novaya Zemlya", "Orkney", "Palma", "Paros", "Pemba", "Penang", "Phuket", "Pitcairn", "Pohnpei", "Providencia", "Rarotonga", "Roatan", "Robben Island", "Rodriguez", "Rugen", "Saba", "Saint Helena", "Sakhalin", "Samos", "San Andres", "Sark", "Sentosa", "Shetland", "Socotra", "South Georgia", "Spitsbergen", "Staten Island", "Stewart Island", "Sumba", "Sumbawa", "Svalbard", "Tarawa", "Tierra del Fuego", "Timor", "Tortola", "Tristan da Cunha", "Unalaska", "Upolu", "Ushant", "Victoria Island", "Viti Levu", "Wake Island", "Wrangel", "Yap", "Zakynthos"],
            "krillion": ["Adak", "Agalega", "Aitutaki", "Aldabra", "Amami", "Amorgos", "Anatahan", "Antikythera", "Aogashima", "Aran", "Atauro", "Aunu'u", "Balleny", "Banda", "Barra", "Basilan", "Batan", "Bathurst", "Belle-Ile", "Bequia", "Bohol", "Bornholm", "Brac", "Bressay", "Buru", "Cabrera", "Camiguin", "Canouan", "Carriacou", "Cat Island", "Chagos", "Chatham", "Chios", "Clipperton", "Coiba", "Colonsay", "Culebra", "Dahlak", "Djerba", "Efate", "Eigg", "Eleuthera", "Espiritu Santo", "Euboea", "Exuma", "Fehmarn", "Formentera", "Foula", "Funafuti", "Fyn", "Gigha", "Gili", "Gomera", "Gough", "Gozo", "Guimaras", "Hashima", "Heard Island", "Heligoland", "Henderson", "Hierro", "Hiiumaa", "Icaria", "Iles des Saintes", "Inagua", "Iona", "Isabela", "Ithaca", "Jolo", "Jura", "Kalymnos", "Karpathos", "Kefalonia", "Kerkennah", "Kihnu", "Korcula", "Krk", "Kvaloya", "Kythira", "La Digue", "La Palma", "Lampedusa", "Lefkada", "Lemnos", "Leros", "Leyte", "Lifou", "Lipari", "Lismore", "Lofoten", "Lundy", "Mackinac", "Mafia Island", "Mahe", "Malekula", "Manitoulin", "Marinduque", "Masbate", "Matsu", "Mayaguana", "Mentawai", "Miquelon", "Molokai", "Mona", "Moore", "Mustique", "Nias", "Nicobar", "Nisyros", "Noirmoutier", "Nusa Penida", "Oleron", "Ometepe", "Oshima", "Pag", "Panay", "Pantelleria", "Patmos", "Peleliu", "Poros", "Praslin", "Procida", "Qeshm", "Quemoy", "Raasay", "Raiatea", "Rathlin", "Re", "Rota", "Rotuma", "Saaremaa", "Sado", "Saint-Pierre", "Samar", "Samothrace", "Sancian", "Sanibel", "Savai'i", "Senja", "Seram", "Siberut", "Sifnos", "Siquijor", "Skiathos", "Skopelos", "Skyros", "Solvay", "Spetses", "St. Kilda", "Stromboli", "Syros", "Tanna", "Thasos", "Tilos", "Tinian", "Tiree", "Truk", "Tutuila", "Unst", "Usedom", "Ustica", "Vanua Levu", "Vieques", "Vis", "Vulcano", "Waiheke", "Walney", "Yell", "Yonaguni", "Zealand"],
        },
    ),
    _q(
        "dd-29",
        "Science",
        "Name a type of weather or atmospheric phenomenon",
        "Rain, Snow, and Hurricane are way too common!",
        {
            "plankton": ["Rain", "Snow", "Wind", "Thunder", "Lightning", "Hurricane", "Tornado", "Hail", "Fog", "Rainbow"],
            "too_clever": ["Monsoon", "Blizzard", "Typhoon", "Tsunami", "Aurora", ("Northern Lights", ["Aurora", "Aurora Borealis"]), "Drought", "Sleet", "Heatwave", "Cyclone"],
            "schooler": ["Breeze", "Cloudburst", "Cold Front", "Drizzle", "Dust Storm", "Flash Flood", "Freezing Rain", "Frost", "Gale", "Gust", "Ice Storm", "Mist", "Sandstorm", "Shower", "Smog", "Squall", "Storm", "Thunderstorm", "Tropical Storm", "Waterspout"],
            "rare": ["Avalanche", "Ball Lightning", "Chinook", "Derecho", "Dew", "Downburst", "Dust Devil", "El Nino", "Fire Tornado", ("Firenado", ["Fire Tornado"]), "Graupel", "Haboob", "Halo", "Haze", "Jet Stream", "La Nina", "Microburst", "Mirage", "Nor'easter", "Polar Vortex", "Rime", "Santa Ana Winds", "Sirocco", "Sun Dog", "Supercell", "Trade Winds", "Virga", "Whiteout"],
            "deep_cut": ["Alpenglow", "Anticyclonic Tornado", "Atmospheric River", "Belt of Venus", "Bora", "Brocken Spectre", "Catatumbo Lightning", "Cloudbow", "Cold Snap", "Corona", "Diamond Dust", "Dry Lightning", "Fata Morgana", "Foehn", "Frost Quake", "Glory", "Green Flash", "Harmattan", "Heat Burst", "Ice Fog", "Inversion", "Katabatic Wind", "Khamsin", "Lake-Effect Snow", "Landspout", "Lenticular Cloud", "Mammatus", "Mistral", "Moonbow", "Nacreous Cloud", "Noctilucent Cloud", "Pampero", "Pyrocumulus", "St. Elmo's Fire", "Sprite", "Thundersnow", "Trade Wind", "Tule Fog", "Zonda"],
            "krillion": ["Advection Fog", "Asperitas", "Baguio", "Barber", "Bise", "Blue Jet", "Bomb Cyclone", "Brinicle", "Circumhorizontal Arc", "Circumzenithal Arc", "Crepuscular Rays", "Elves", "Fallstreak Hole", "Föhn", "Ghibli", "Gigas", "Grega", "Guba", "Helm Wind", "Hoop", "Ice Prism", "Kelvin-Helmholtz", "Levanter", "Loo", "Medicane", "Mesocyclone", "Morning Glory Cloud", "Nimbostratus", "Orographic Lift", "Pillar", "Pogonip", "Ponente", "Red Sprite", "Roll Cloud", "Shelf Cloud", "Silver Thaw", "Snownado", "Steam Devil", "Subsun", "Sukhovei", "Tramontane", "Tule", "Upslope Fog", "Williwaw", "Zefiro"],
        },
    ),
    _q(
        "dd-30",
        "Everyday",
        "Name something with wheels",
        "Car, Bike, and Bus barely leave the pad!",
        {
            "plankton": ["Car", "Bicycle", ("Bike", ["Bicycle"]), "Bus", "Truck", "Train", "Skateboard", "Motorcycle", "Scooter", "Airplane"],
            "too_clever": ["Unicycle", "Wheelbarrow", "Wheelchair", "Segway", "Shopping Cart", "Roller Skates", "Tricycle", "Ferris Wheel", "Suitcase"],
            "schooler": ["Ambulance", "Baby Stroller", ("Stroller", ["Baby Stroller"]), "Chariot", "Crane", "Dump Truck", "Fire Truck", "Forklift", "Go-Kart", "Golf Cart", "Hoverboard", "Jeep", "Lawnmower", "Limousine", "Minivan", "Moped", "Office Chair", "Pickup Truck", "Race Car", "Rollerblades", "RV", "Semi Truck", "Subway", "Taxi", "Tractor", "Trailer", "Trolley", "Van", "Wagon"],
            "rare": ["ATV", "Baggage Cart", "Bulldozer", "Cable Car", "Camper", "Carriage", "Cement Mixer", "Combine Harvester", "Conveyor", "Dirt Bike", "Dolly", "Excavator", "Food Truck", "Gurney", "Hand Truck", "Horse Cart", "Ice Cream Truck", "Longboard", "Monster Truck", "Motorhome", "Pallet Jack", "Penny-Farthing", "Quad Bike", "Rickshaw", "Road Roller", "Roller Coaster", "Snowblower", "Stagecoach", "Streetcar", "Stretcher", "Tank", "Tow Truck", "Tram", "Tuk-Tuk", "Vespa", "Zamboni"],
            "deep_cut": ["Auto Rickshaw", "Backhoe", "Barrow", "Bobsled", "Brougham", "Buggy", "Cabriolet", "Caisson", "Catamaran Trailer", "Chuckwagon", "Clarence", "Coach", "Conestoga Wagon", "Coupé", "Croquet Cart", "Cutter", "Dandy Horse", "Dog Cart", "Dray", "Dune Buggy", "Funicular", "Galleon Carriage", "Gantry", "Gari", "Gig", "Grader", "Gyrocar", "Hackney", "Hansom Cab", "Hearse", "Heelys", "Horseless Carriage", "Jinker", "Jinrikisha", "Lorry", "Lowrider", "Lunar Rover", "Mars Rover", "Mine Cart", "Monowheel", "Onewheel", "Ox Cart", "Pedicab", "Phaeton", "Plough", "Pram", "Pumper", "Pushcart", "Quadriga", "Railcar", "Recumbent Bike", "Reefer", "Roadster", "Runabout", "Scissor Lift", "Seed Drill", "Sidecar", "Skid Steer", "Steamroller", "Sulky", "Surrey", "Tandem Bike", "Tea Trolley", "Tiller", "Traction Engine", "Trencher", "Troika", "Tumbrel", "Velomobile", "Velocipede", "Victoria", "Wain"],
            "krillion": ["Araba", "Autogyro", "Barouche", "Berline", "Biga", "Boda-Boda", "Britska", "Buckboard", "Calash", "Caravanette", "Carreta", "Charabanc", "Chitty", "Cisium", "Coracle Cart", "Coupé de Ville", "Curricle", "Cyclecar", "Derny", "Diligence", "Draisine", "Droshky", "Essedum", "Fiacre", "Fly", "Four-in-Hand", "Gharry", "Gondola Lift", "Handcar", "Hippomobile", "Jaunting Car", "Jigger", "Juggernaut", "Kibitka", "Landau", "Landaulet", "Limber", "Litter", "Matatu", "Microcar", "Mule Cart", "Noria", "Omnibus", "Palanquin", "Perambulator", "Pirogue", "Post Chaise", "Pousse-Pousse", "Pullman", "Quadracycle", "Railbus", "Ratha", "Redi", "Riksha", "Rockaway", "Sakia", "Scoota", "Shattle", "Sociable", "Spider Phaeton", "Stanhope", "Tap-Tap", "Tarantass", "Tonga", "Trolleybus", "Trundle", "Vanner", "Vis-a-Vis", "Volante", "Wagonette", "Whirligig"],
        },
    ),
    _q(
        "dd-31",
        "Animals",
        "Name an animal that can fly (not a bird or insect)",
        "Bats are the obvious trap — think gliding & flying creatures!",
        {
            "plankton": ["Bat", "Flying Squirrel", "Pterodactyl"],
            "too_clever": ["Sugar Glider", "Flying Fish", "Flying Fox", "Fruit Bat", "Vampire Bat", "Pteranodon", "Dragon"],
            "schooler": ["Colugo", "Flying Frog", "Flying Lemur", "Flying Lizard", "Flying Snake", "Flying Squid", "Pterosaur", "Quetzalcoatlus", "Draco Lizard"],
            "rare": ["Bumblebee Bat", "Dimorphodon", "Flying Dragon", "Flying Gecko", "Flying Gurnard", "Flying Phalanger", "Greater Glider", "Horseshoe Bat", "Little Brown Bat", "Mobula Ray", "Rhamphorhynchus", "Squirrel Glider", "Wallace's Flying Frog"],
            "deep_cut": ["Anomalure", "Ballooning Spider", "Chrysopelea", "Feathertail Glider", "Giant Golden-Crowned Flying Fox", "Honduran White Bat", "Kitti's Hog-Nosed Bat", "Mahogany Glider", "Malayan Colugo", "Mexican Free-Tailed Bat", "Neon Flying Squid", "Paradise Tree Snake", "Philippine Flying Lemur", "Pteropus", "Scaly-Tailed Squirrel", "Southern Flying Squirrel", "Spotted Bat", "Yellow-Bellied Glider"],
            "krillion": ["Aetobatus", "Archaeopteryx", "Caelorinchus", "Coelurosauravus", "Draco Volans", "Exocoetus", "Gliding Ant", "Gliding Possum", "Gliding Spider", "Hatzegopteryx", "Icarosaurus", "Kuehneosaurus", "Longisquama", "Microraptor", "Nemicolopterus", "Nyctosaurus", "Ornithocheirus", "Petaurus", "Pterodaustro", "Rhacophorus", "Sharovipteryx", "Sordes", "Tapejara", "Yi Qi"],
        },
    ),
    _q(
        "dd-32",
        "Science",
        "Name a gemstone or precious mineral",
        "Diamond, Ruby, and Emerald stay in the clouds!",
        {
            "plankton": ["Diamond", "Ruby", "Emerald", "Sapphire", "Gold", "Pearl", "Amethyst", "Opal"],
            "too_clever": ["Topaz", "Garnet", "Turquoise", "Jade", "Quartz", "Onyx", "Peridot", "Aquamarine", "Obsidian", "Amber"],
            "schooler": ["Agate", "Alexandrite", "Bloodstone", "Citrine", "Coral", "Jasper", "Lapis Lazuli", "Malachite", "Moonstone", "Morganite", "Pyrite", "Rose Quartz", "Tanzanite", "Tiger's Eye", "Tourmaline", "Zircon"],
            "rare": ["Amazonite", "Ametrine", "Apatite", "Aventurine", "Azurite", "Beryl", "Carnelian", "Chalcedony", "Chrysocolla", "Chrysoprase", "Fluorite", "Heliodor", "Hematite", "Iolite", "Jet", "Kunzite", "Kyanite", "Labradorite", "Larimar", "Moldavite", "Nephrite", "Rhodochrosite", "Rhodonite", "Sardonyx", "Sodalite", "Spinel", "Sunstone", "Unakite"],
            "deep_cut": ["Andalusite", "Benitoite", "Bixbite", "Charoite", "Chrysoberyl", "Danburite", "Demantoid", "Diopside", "Dioptase", "Dumortierite", "Epidote", "Goshenite", "Grossular", "Hessonite", "Hiddenite", "Howlite", "Idocrase", "Jadeite", "Lepidolite", "Moss Agate", "Padparadscha", "Pietersite", "Prehnite", "Red Beryl", "Rubellite", "Scapolite", "Serpentine", "Sillimanite", "Spessartine", "Sphene", "Spodumene", "Sugilite", "Tsavorite", "Uvarovite", "Variscite", "Vesuvianite", "Zoisite"],
            "krillion": ["Actinolite", "Almandine", "Amblygonite", "Ammolite", "Anatase", "Andradite", "Anglesite", "Axinite", "Barite", "Beryllonite", "Brazilianite", "Bronzite", "Cacoxenite", "Cassiterite", "Cavansite", "Celestite", "Cerussite", "Chambersite", "Clinohumite", "Colemanite", "Cordierite", "Covellite", "Crocoite", "Cuprite", "Datolite", "Diaspore", "Dravite", "Ekanite", "Enstatite", "Euclase", "Eudialyte", "Fayalite", "Gaspeite", "Grandidierite", "Hackmanite", "Hambergite", "Hauyne", "Hemimorphite", "Jeremejevite", "Kornerupine", "Lazulite", "Legrandite", "Maw Sit Sit", "Musgravite", "Nuummite", "Painite", "Pectolite", "Pezzottaite", "Phenakite", "Phosphophyllite", "Poudretteite", "Proustite", "Purpurite", "Pyrope", "Rhodizite", "Scheelite", "Serendibite", "Shattuckite", "Sinhalite", "Smithsonite", "Sphaerocobaltite", "Staurolite", "Taaffeite", "Tektite", "Thaumasite", "Thulite", "Titanite", "Tugtupite", "Ulexite", "Vanadinite", "Villiaumite", "Vivianite", "Willemite", "Wulfenite", "Zektzerite", "Zincite"],
        },
    ),
]


from server.krillion_bank_extra import build_extra_questions as _build_extra_questions
from server.security import check_kids_friendly as _check_kids_friendly


def _clean_question_tiers(q: Dict) -> Dict:
    """Guarantee zero cross-tier duplicates and 100% kid-safe answers across the bank."""
    seen = set()
    cleaned_tiers: Dict[str, List[Dict]] = {}
    for tid in TIER_ORDER:
        kept = []
        for entry in q.get("tiers", {}).get(tid, []):
            name = str(entry.get("name") or "").strip()
            key = name.lower()
            if not name or key in seen:
                continue
            if not _check_kids_friendly(name)[0]:
                continue
            aliases = [
                str(a).strip()
                for a in (entry.get("aliases") or [])
                if str(a).strip() and _check_kids_friendly(str(a))[0]
            ]
            seen.add(key)
            kept.append({"name": name, "aliases": aliases})
        cleaned_tiers[tid] = kept
    return {**q, "tiers": cleaned_tiers}


DEEP_DIVE_QUESTIONS.extend(_build_extra_questions(_q))
DEEP_DIVE_QUESTIONS[:] = [_clean_question_tiers(q) for q in DEEP_DIVE_QUESTIONS]


import re
import unicodedata


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def normalize_dd_text(text: str) -> str:
    clean = _strip_accents(text).lower().strip()
    clean = re.sub(r"[\'\"`’‘.,!?;:()\-_/\\]+", " ", clean)
    clean = re.sub(r"\s+", " ", clean).strip()
    return clean


def _strip_leading_article(text: str) -> str:
    for art in ("the ", "an ", "a "):
        if text.startswith(art) and len(text) > len(art) + 1:
            return text[len(art) :].strip()
    return text


def _singular_variants(text: str) -> List[str]:
    out = [text]
    stripped = _strip_leading_article(text)
    if stripped != text:
        out.append(stripped)
    extra = []
    for v in out:
        if len(v) > 4 and v.endswith("ies"):
            extra.append(v[:-3] + "y")
        if len(v) > 4 and v.endswith("ves"):
            extra.append(v[:-3] + "f")
            extra.append(v[:-3] + "fe")
        if len(v) > 4 and v.endswith("es"):
            extra.append(v[:-2])
        if len(v) > 3 and v.endswith("s") and not v.endswith("ss") and not v.endswith("us"):
            extra.append(v[:-1])
        # Also allow singular input matching plural canonical (e.g. "pea" -> "peas")
        if len(v) > 2 and not v.endswith("s"):
            extra.append(v + "s")
    seen = set()
    uniq = []
    for item in out + extra:
        if item and item not in seen:
            seen.add(item)
            uniq.append(item)
    return uniq


def _phonetic_key(text: str) -> str:
    """Lightweight phonetic key to catch tricky English misspellings (e.g., krysanthemum -> chrysanthemum)."""
    s = re.sub(r"[^a-z]", "", normalize_dd_text(text))
    if not s:
        return ""
    replacements = (
        ("ph", "f"),
        ("ch", "k"),
        ("ck", "k"),
        ("qu", "kw"),
        ("gh", "g"),
        ("kn", "n"),
        ("wr", "r"),
        ("ps", "s"),
        ("pt", "t"),
        ("ae", "e"),
        ("oe", "e"),
        ("ee", "i"),
        ("ea", "i"),
        ("oo", "u"),
        ("ou", "u"),
        ("c", "k"),
        ("z", "s"),
        ("y", "i"),
        ("w", "v"),
    )
    for old, new in replacements:
        s = s.replace(old, new)
    # Collapse consecutive duplicate letters (e.g. spagetti == spaghetti)
    collapsed = [s[0]]
    for ch in s[1:]:
        if ch != collapsed[-1]:
            collapsed.append(ch)
    s = "".join(collapsed)
    # Keep first char + consonant skeleton (vowels collapsed to soften vowel swaps like flamengo/flamingo)
    if len(s) <= 2:
        return s
    head = s[0]
    body = re.sub(r"[aeiou]", "", s[1:])
    return head + body


def _damerau_levenshtein(a: str, b: str) -> int:
    """Optimal string alignment / Damerau-Levenshtein distance (treats adjacent transpositions as cost 1)."""
    if a == b:
        return 0
    la, lb = len(a), len(b)
    if la == 0:
        return lb
    if lb == 0:
        return la
    prev2 = None
    prev1 = list(range(lb + 1))
    for i in range(1, la + 1):
        curr = [i] + [0] * lb
        ca = a[i - 1]
        for j in range(1, lb + 1):
            cost = 0 if ca == b[j - 1] else 1
            val = min(
                prev1[j] + 1,        # deletion
                curr[j - 1] + 1,     # insertion
                prev1[j - 1] + cost, # substitution
            )
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == b[j - 1]:
                val = min(val, prev2[j - 2] + 1)  # transposition
            curr[j] = val
        prev2 = prev1
        prev1 = curr
    return prev1[lb]


def _iter_prompt_candidates(prompt: Dict) -> List[Tuple[str, str, str]]:
    """Yield (tier_id, canonical_name, candidate_variant_text) for every answer & alias."""
    tiers = (prompt or {}).get("tiers") or {}
    candidates: List[Tuple[str, str, str]] = []
    for tier_id in TIER_ORDER:
        for entry in tiers.get(tier_id) or []:
            if isinstance(entry, dict):
                name = str(entry.get("name") or "").strip()
                aliases = [str(a).strip() for a in (entry.get("aliases") or []) if str(a).strip()]
            else:
                name = str(entry or "").strip()
                aliases = []
            if not name:
                continue
            candidates.append((tier_id, name, name))
            for alias in aliases:
                candidates.append((tier_id, name, alias))
    return candidates


def match_deep_dive_answer(prompt: Dict, raw_answer: str) -> Dict:
    """Evaluate a player's answer against a Deep Dive prompt, auto-correcting spelling to the most relevant valid answer.

    Returns a dict with:
      matched, canonical, rawAnswer, spellCorrected, tier, tierLabel, points, depth, zone
    """
    raw = str(raw_answer or "").strip()
    norm = normalize_dd_text(raw)
    invalid_tier = DEEP_DIVE_TIERS["invalid"]
    if not norm or not prompt:
        return {
            "matched": False,
            "canonical": "",
            "rawAnswer": raw,
            "spellCorrected": False,
            "tier": "invalid",
            "tierLabel": invalid_tier["label"],
            "points": 0,
            "depth": 0,
            "zone": invalid_tier["zone"],
        }

    input_variants = _singular_variants(norm)
    input_variant_set = set(input_variants)
    input_compact = norm.replace(" ", "")
    candidates = _iter_prompt_candidates(prompt)

    # Pass 1: Exact normalized match (or compact no-space match like "t rex" vs "trex")
    for tier_id, canonical, cand_text in candidates:
        cand_norm = normalize_dd_text(cand_text)
        if cand_norm == norm or cand_norm.replace(" ", "") == input_compact:
            t = DEEP_DIVE_TIERS[tier_id]
            return {
                "matched": True,
                "canonical": canonical,
                "rawAnswer": raw,
                "spellCorrected": False,
                "tier": tier_id,
                "tierLabel": t["label"],
                "points": t["points"],
                "depth": t["depth"],
                "zone": t["zone"],
            }

    # Pass 2: Singular/plural or leading-article match (not flagged as a typo)
    for tier_id, canonical, cand_text in candidates:
        cand_norm = normalize_dd_text(cand_text)
        cand_variants = set(_singular_variants(cand_norm))
        if input_variant_set & cand_variants:
            t = DEEP_DIVE_TIERS[tier_id]
            return {
                "matched": True,
                "canonical": canonical,
                "rawAnswer": raw,
                "spellCorrected": False,
                "tier": tier_id,
                "tierLabel": t["label"],
                "points": t["points"],
                "depth": t["depth"],
                "zone": t["zone"],
            }

    # Pass 3: Spelling correction based on most relevant answer (Damerau-Levenshtein + phonetic skeleton)
    # Never fuzzy-match ultra-short 1-3 char strings to avoid false positives (e.g., "cat" -> "ant")
    base_input = _strip_leading_article(norm)
    if len(base_input.replace(" ", "")) < 4:
        return {
            "matched": False,
            "canonical": "",
            "rawAnswer": raw,
            "spellCorrected": False,
            "tier": "invalid",
            "tierLabel": invalid_tier["label"],
            "points": 0,
            "depth": 0,
            "zone": invalid_tier["zone"],
        }

    in_phon = _phonetic_key(base_input)
    in_compact = base_input.replace(" ", "")
    best = None  # tuple: (relevance_score, tier_id, canonical)

    # Relevance weight favors closer spelling first, then phonetic match, then same opening letter,
    # then more recognizable tier as a gentle tie-breaker when two spellings are equally close.
    tier_familiarity = {
        "plankton": 0.015,
        "too_clever": 0.013,
        "schooler": 0.011,
        "rare": 0.009,
        "deep_cut": 0.007,
        "krillion": 0.005,
    }

    for tier_id, canonical, cand_text in candidates:
        cand_norm = _strip_leading_article(normalize_dd_text(cand_text))
        cand_compact = cand_norm.replace(" ", "")
        if not cand_compact:
            continue

        # Try matching against both full string and singular variant of input
        best_dist = _damerau_levenshtein(in_compact, cand_compact)
        for iv in input_variants:
            iv_c = iv.replace(" ", "")
            if len(iv_c) >= 4:
                d = _damerau_levenshtein(iv_c, cand_compact)
                if d < best_dist:
                    best_dist = d

        max_len = max(len(in_compact), len(cand_compact))
        if max_len == 0:
            continue
        char_sim = 1.0 - (best_dist / max_len)

        cand_phon = _phonetic_key(cand_norm)
        phon_dist = _damerau_levenshtein(in_phon, cand_phon) if (in_phon and cand_phon) else 99
        phon_max = max(len(in_phon), len(cand_phon), 1)
        phon_sim = 1.0 - (phon_dist / phon_max)
        exact_phon = bool(in_phon and cand_phon and in_phon == cand_phon and len(in_phon) >= 3)

        # Length-adaptive strict acceptance gate to avoid unrelated false matches
        accepted = False
        if max_len <= 5:
            accepted = (best_dist <= 1 and char_sim >= 0.75) or (exact_phon and best_dist <= 2 and char_sim >= 0.6)
        elif max_len <= 8:
            accepted = (
                (best_dist <= 2 and char_sim >= 0.71)
                or (exact_phon and best_dist <= 2 and char_sim >= 0.62)
                or (phon_dist <= 1 and best_dist <= 2 and char_sim >= 0.66)
            )
        else:
            max_allowed_dist = min(4, max(2, int(max_len * 0.30)))
            accepted = (
                (best_dist <= max_allowed_dist and char_sim >= 0.70)
                or (exact_phon and best_dist <= max_allowed_dist + 1 and char_sim >= 0.62)
                or (phon_sim >= 0.80 and best_dist <= max_allowed_dist and char_sim >= 0.65)
            )

        if not accepted:
            continue

        same_start = 0.03 if (in_compact[0] == cand_compact[0] or (in_phon and cand_phon and in_phon[0] == cand_phon[0])) else 0.0
        phon_bonus = 0.14 if exact_phon else (0.08 * phon_sim)
        score = (char_sim * 0.82) + phon_bonus + same_start + tier_familiarity.get(tier_id, 0.0)
        if best is None or score > best[0]:
            best = (score, tier_id, canonical)

    if best is not None:
        _, tier_id, canonical = best
        t = DEEP_DIVE_TIERS[tier_id]
        return {
            "matched": True,
            "canonical": canonical,
            "rawAnswer": raw,
            "spellCorrected": True,
            "tier": tier_id,
            "tierLabel": t["label"],
            "points": t["points"],
            "depth": t["depth"],
            "zone": t["zone"],
        }

    return {
        "matched": False,
        "canonical": "",
        "rawAnswer": raw,
        "spellCorrected": False,
        "tier": "invalid",
        "tierLabel": invalid_tier["label"],
        "points": 0,
        "depth": 0,
        "zone": invalid_tier["zone"],
    }


def build_the_catch(prompt: Dict, player_matches: List[str], max_per_tier: int = 8) -> List[Dict]:
    """Build 'The Catch' summary showing sample answers across every rarity tier, highlighting room guesses."""
    if not prompt:
        return []
    tiers = prompt.get("tiers") or {}
    guessed_set = {normalize_dd_text(m) for m in player_matches if m}
    out: List[Dict] = []
    for tier_id in reversed(TIER_ORDER):  # Deepest (Krillion) down to Surface (Plankton)
        meta = DEEP_DIVE_TIERS[tier_id]
        entries = tiers.get(tier_id) or []
        names = [e["name"] if isinstance(e, dict) else str(e) for e in entries]
        picked_in_tier = [n for n in names if normalize_dd_text(n) in guessed_set]
        others = [n for n in names if normalize_dd_text(n) not in guessed_set]
        # Always include any answers guessed by players in this room, plus representative samples
        shown = picked_in_tier + others[: max(0, max_per_tier - len(picked_in_tier))]
        out.append(
            {
                "tier": tier_id,
                "label": meta["label"],
                "points": meta["points"],
                "depth": meta["depth"],
                "zone": meta["zone"],
                "totalCount": len(names),
                "samples": [
                    {"name": n, "guessed": normalize_dd_text(n) in guessed_set}
                    for n in shown
                ],
            }
        )
    return out
