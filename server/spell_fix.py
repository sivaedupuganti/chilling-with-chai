"""Auto spell-check and spelling-aware grouping for Think Alike (blank-slate).

Fixes player typos and matches spelling variants automatically without wrongly
merging distinct valid English words (e.g., HOUSE vs MOUSE, NIGHT vs LIGHT):
  1. Normalization: trims whitespace, folds Unicode accents, cleans punctuation,
     and collapses 3+ repeated characters (e.g., "pizzza" -> "pizza").
  2. Standard equivalences: US/UK spelling variants ("colour" <-> "color"),
     curated high-frequency misspellings ("choclate" -> "chocolate"), spacing /
     compound variants ("ice cream" <-> "icecream"), and regular singular/plural
     forms ("cookie" <-> "cookies") with guards for meaning-changing words.
  3. Dictionary-backed auto-correction: uses a fast 1-delete + phonetic index
     over curated everyday English vocabulary + arcade word banks, guarded by
     morphological validation and ambiguity checks so valid words and proper
     nouns (e.g., "chai", "sweeter", "house") are never corrupted.
  4. Cross-player OOV fuzzy grouping: merges obvious typos between players even
     for proper nouns, brands, or slang not in the dictionary ("Pikachu" +
     "Pikachuu"), while strictly refusing to merge two distinct known words.
"""

import re
import unicodedata
from typing import Dict, List, Optional, Set, Tuple

from server.english_words import ENGLISH_CLUE_THEMES, ENGLISH_CODENAMES_WORDS
from server.prompts import RAW_PROMPTS
from server.starshot_bank import STARSHOT_QUESTIONS, _damerau_levenshtein, _phonetic_key
from server.trivia_bank import TRIVIA_QUESTIONS

# ---------------------------------------------------------------------------
# US / UK & standard spelling variant map (variant -> canonical US spelling)
# ---------------------------------------------------------------------------
US_UK_VARIANTS: Dict[str, str] = {
    "colour": "color",
    "colours": "colors",
    "coloured": "colored",
    "colourful": "colorful",
    "flavour": "flavor",
    "flavours": "flavors",
    "flavoured": "flavored",
    "flavourful": "flavorful",
    "honour": "honor",
    "honours": "honors",
    "honoured": "honored",
    "humour": "humor",
    "humours": "humors",
    "labour": "labor",
    "labours": "labors",
    "neighbour": "neighbor",
    "neighbours": "neighbors",
    "neighbourhood": "neighborhood",
    "favourite": "favorite",
    "favourites": "favorites",
    "favour": "favor",
    "favours": "favors",
    "harbour": "harbor",
    "harbours": "harbors",
    "armour": "armor",
    "armoured": "armored",
    "behaviour": "behavior",
    "behaviours": "behaviors",
    "saviour": "savior",
    "rumour": "rumor",
    "rumours": "rumors",
    "valour": "valor",
    "odour": "odor",
    "odours": "odors",
    "vigour": "vigor",
    "parlour": "parlor",
    "splendour": "splendor",
    "tumour": "tumor",
    "vapour": "vapor",
    "centre": "center",
    "centres": "centers",
    "centred": "centered",
    "theatre": "theater",
    "theatres": "theaters",
    "metre": "meter",
    "metres": "meters",
    "litre": "liter",
    "litres": "liters",
    "fibre": "fiber",
    "fibres": "fibers",
    "sceptre": "scepter",
    "sombre": "somber",
    "lustre": "luster",
    "spectre": "specter",
    "calibre": "caliber",
    "sabre": "saber",
    "grey": "gray",
    "greys": "grays",
    "pyjama": "pajama",
    "pyjamas": "pajamas",
    "doughnut": "donut",
    "doughnuts": "donuts",
    "tyre": "tire",
    "tyres": "tires",
    "cheque": "check",
    "cheques": "checks",
    "catalogue": "catalog",
    "catalogues": "catalogs",
    "dialogue": "dialog",
    "dialogues": "dialogs",
    "analogue": "analog",
    "monologue": "monolog",
    "prologue": "prolog",
    "defence": "defense",
    "offence": "offense",
    "licence": "license",
    "pretence": "pretense",
    "practise": "practice",
    "jewellery": "jewelry",
    "aluminium": "aluminum",
    "mum": "mom",
    "mummy": "mommy",
    "moustache": "mustache",
    "moustaches": "mustaches",
    "plough": "plow",
    "axe": "ax",
    "mould": "mold",
    "mouldy": "moldy",
    "woollen": "woolen",
    "traveller": "traveler",
    "travellers": "travelers",
    "travelling": "traveling",
    "travelled": "traveled",
    "cancelled": "canceled",
    "cancelling": "canceling",
    "labelled": "labeled",
    "labelling": "labeling",
    "modelled": "modeled",
    "modelling": "modeling",
    "marvellous": "marvelous",
    "programme": "program",
    "programmes": "programs",
    "cosy": "cozy",
    "sceptical": "skeptical",
    "whisky": "whiskey",
    "yoghurt": "yogurt",
    "yoghourt": "yogurt",
    "catsup": "ketchup",
    "barbeque": "barbecue",
    "omelette": "omelet",
    "ageing": "aging",
    "judgement": "judgment",
    "acknowledgement": "acknowledgment",
    "skilful": "skillful",
    "fulfil": "fulfill",
    "enrol": "enroll",
    "aeroplane": "airplane",
    "manoeuvre": "maneuver",
    "paediatric": "pediatric",
    "anaemia": "anemia",
    "archaeology": "archeology",
    "encyclopaedia": "encyclopedia",
    "organise": "organize",
    "organised": "organized",
    "realise": "realize",
    "realised": "realized",
    "recognise": "recognize",
    "recognised": "recognized",
    "apologise": "apologize",
    "analyse": "analyze",
    "criticise": "criticize",
    "memorise": "memorize",
    "summarise": "summarize",
    "customise": "customize",
    "visualise": "visualize",
    "optimise": "optimize",
    "specialise": "specialize",
    "emphasise": "emphasize",
    "fantasise": "fantasize",
    "hypnotise": "hypnotize",
    "modernise": "modernize",
    "socialise": "socialize",
    "authorise": "authorize",
    "finalise": "finalize",
    "normalise": "normalize",
    "personalise": "personalize",
    "dramatise": "dramatize",
    "maximise": "maximize",
    "minimise": "minimize",
    "prioritise": "prioritize",
    "sanitise": "sanitize",
    "paralyse": "paralyze",
    "appetiser": "appetizer",
    "caramelise": "caramelize",
    "caramelised": "caramelized",
}

# ---------------------------------------------------------------------------
# Curated common English misspellings (typo -> canonical spelling)
# ---------------------------------------------------------------------------
COMMON_MISSPELLINGS: Dict[str, str] = {
    # Food & drink
    "choclate": "chocolate",
    "chocolat": "chocolate",
    "chocklate": "chocolate",
    "chocolte": "chocolate",
    "chocloate": "chocolate",
    "chocolatte": "chocolate",
    "straberry": "strawberry",
    "strawbery": "strawberry",
    "stawberry": "strawberry",
    "strawbry": "strawberry",
    "bluebery": "blueberry",
    "rasberry": "raspberry",
    "raspbery": "raspberry",
    "blackbery": "blackberry",
    "cranbery": "cranberry",
    "bannana": "banana",
    "bananna": "banana",
    "pineaple": "pineapple",
    "watrmelon": "watermelon",
    "watermellon": "watermelon",
    "cantalope": "cantaloupe",
    "grapefrut": "grapefruit",
    "pomegranite": "pomegranate",
    "avacado": "avocado",
    "brocoli": "broccoli",
    "broccolli": "broccoli",
    "patato": "potato",
    "potatoe": "potato",
    "tamato": "tomato",
    "tomatoe": "tomato",
    "chiken": "chicken",
    "chikken": "chicken",
    "chickn": "chicken",
    "sandwhich": "sandwich",
    "sanwich": "sandwich",
    "sandwitch": "sandwich",
    "cheeze": "cheese",
    "chese": "cheese",
    "cheesburger": "cheeseburger",
    "hamberger": "hamburger",
    "piza": "pizza",
    "pizzza": "pizza",
    "coffe": "coffee",
    "cofee": "coffee",
    "coffie": "coffee",
    "expresso": "espresso",
    "capuccino": "cappuccino",
    "cappucino": "cappuccino",
    "machiatto": "macchiato",
    "vanila": "vanilla",
    "carmel": "caramel",
    "cinamon": "cinnamon",
    "cinnimon": "cinnamon",
    "marshmellow": "marshmallow",
    "marshmalow": "marshmallow",
    "penut": "peanut",
    "peenut": "peanut",
    "buter": "butter",
    "kechup": "ketchup",
    "katchup": "ketchup",
    "mayonaise": "mayonnaise",
    "mayonaisse": "mayonnaise",
    "yogert": "yogurt",
    "spagetti": "spaghetti",
    "spagheti": "spaghetti",
    "macoroni": "macaroni",
    "maccaroni": "macaroni",
    "lasanga": "lasagna",
    "raviolli": "ravioli",
    "fettucini": "fettuccine",
    "peperoni": "pepperoni",
    "mozarella": "mozzarella",
    "mozzarela": "mozzarella",
    "parmesian": "parmesan",
    "chedar": "cheddar",
    "sausge": "sausage",
    "sausag": "sausage",
    "burito": "burrito",
    "quesadila": "quesadilla",
    "guacamoli": "guacamole",
    "jalepeno": "jalapeno",
    "siracha": "sriracha",
    "croisant": "croissant",
    "baggete": "baguette",
    "tiramazu": "tiramisu",
    "pankake": "pancake",
    "cupkake": "cupcake",
    "popcron": "popcorn",
    "pretzle": "pretzel",
    "biscut": "biscuit",
    "cooki": "cookie",
    "cooky": "cookie",
    "browni": "brownie",
    "mufin": "muffin",
    "wafel": "waffle",
    "wafle": "waffle",
    "milkshak": "milkshake",
    "smoothi": "smoothie",
    "lemonad": "lemonade",
    "pepermint": "peppermint",
    "bubblegm": "bubblegum",
    "icecreem": "ice cream",
    "icecrem": "ice cream",
    "brekfast": "breakfast",
    "breakfest": "breakfast",
    "resturant": "restaurant",
    "restaraunt": "restaurant",
    "restarant": "restaurant",
    "dessrt": "dessert",
    "desrt": "desert",
    "snak": "snack",
    "froot": "fruit",
    "jooce": "juice",
    # Sports & games
    "footbal": "football",
    "basebal": "baseball",
    "basketbal": "basketball",
    "baskteball": "basketball",
    "basktebal": "basketball",
    "voleyball": "volleyball",
    "volyball": "volleyball",
    "socker": "soccer",
    "tenis": "tennis",
    "hocky": "hockey",
    "baskit": "basket",
    # Animals & nature
    "squirel": "squirrel",
    "squirrell": "squirrel",
    "pengiun": "penguin",
    "penguine": "penguin",
    "girafe": "giraffe",
    "elefant": "elephant",
    "dolfin": "dolphin",
    "octupus": "octopus",
    "dinosour": "dinosaur",
    "dinosaure": "dinosaur",
    "buterfly": "butterfly",
    "butterly": "butterfly",
    "cameleon": "chameleon",
    "chamelean": "chameleon",
    "racoon": "raccoon",
    "flaminggo": "flamingo",
    "hedghog": "hedgehog",
    "kangaro": "kangaroo",
    "unikorn": "unicorn",
    "mountian": "mountain",
    "moutain": "mountain",
    "iland": "island",
    "forrest": "forest",
    "ocen": "ocean",
    "oshean": "ocean",
    "jungel": "jungle",
    "volkano": "volcano",
    "huricane": "hurricane",
    "tornedo": "tornado",
    "blizard": "blizzard",
    "avalanch": "avalanche",
    "waterfal": "waterfall",
    "iceburg": "iceberg",
    "rainbo": "rainbow",
    "thundr": "thunder",
    "lightening": "lightning",
    "sumer": "summer",
    "wintr": "winter",
    "autum": "autumn",
    "atumn": "autumn",
    "flowr": "flower",
    "gardin": "garden",
    "watr": "water",
    "wter": "water",
    "snwo": "snow",
    # Everyday objects, places & concepts
    "birtday": "birthday",
    "brithday": "birthday",
    "birhtday": "birthday",
    "bithday": "birthday",
    "weding": "wedding",
    "baloon": "balloon",
    "ballon": "balloon",
    "pilow": "pillow",
    "kichen": "kitchen",
    "blankit": "blanket",
    "sweter": "sweater",
    "sneeker": "sneaker",
    "backpak": "backpack",
    "suitkase": "suitcase",
    "notebok": "notebook",
    "homwork": "homework",
    "techer": "teacher",
    "docter": "doctor",
    "polise": "police",
    "mistery": "mystery",
    "majic": "magic",
    "tresure": "treasure",
    "secrit": "secret",
    "umbrela": "umbrella",
    "miror": "mirror",
    "windo": "window",
    "candel": "candle",
    "castel": "castle",
    "piramid": "pyramid",
    "tunel": "tunnel",
    "brige": "bridge",
    "musem": "museum",
    "libary": "library",
    "librry": "library",
    "grocry": "grocery",
    "bakry": "bakery",
    "dimond": "diamond",
    "diamnd": "diamond",
    "saphire": "sapphire",
    "braclet": "bracelet",
    "earing": "earring",
    "shampo": "shampoo",
    "gutar": "guitar",
    "pianno": "piano",
    "vampier": "vampire",
    "zombe": "zombie",
    "roket": "rocket",
    "plannet": "planet",
    "bycicle": "bicycle",
    "bicykle": "bicycle",
    "helicoptor": "helicopter",
    "airplain": "airplane",
    "spaseship": "spaceship",
    "submareen": "submarine",
    "keybord": "keyboard",
    "computr": "computer",
    "camra": "camera",
    "batery": "battery",
    "skool": "school",
    "shool": "school",
    "hospitel": "hospital",
    "airpot": "airport",
    "vacume": "vacuum",
    "vaccum": "vacuum",
    "tounge": "tongue",
    # High-frequency tricky English words
    "tomorow": "tomorrow",
    "tommorow": "tomorrow",
    "tommorrow": "tomorrow",
    "wensday": "wednesday",
    "wednsday": "wednesday",
    "febuary": "february",
    "calender": "calendar",
    "definately": "definitely",
    "definitly": "definitely",
    "definatly": "definitely",
    "seperate": "separate",
    "neccessary": "necessary",
    "necesary": "necessary",
    "wierd": "weird",
    "peice": "piece",
    "freind": "friend",
    "frind": "friend",
    "recieve": "receive",
    "beleive": "believe",
    "suprise": "surprise",
    "suprize": "surprise",
    "goverment": "government",
    "enviroment": "environment",
    "diffrent": "different",
    "intresting": "interesting",
    "buisness": "business",
    "busines": "business",
    "adress": "address",
    "begining": "beginning",
    "comming": "coming",
    "disapear": "disappear",
    "embarass": "embarrass",
    "excersize": "exercise",
    "grammer": "grammar",
    "happend": "happened",
    "immediatly": "immediately",
    "independant": "independent",
    "knowlege": "knowledge",
    "mispell": "misspell",
    "occured": "occurred",
    "posession": "possession",
    "priviledge": "privilege",
    "profesor": "professor",
    "recomend": "recommend",
    "refered": "referred",
    "rythm": "rhythm",
    "schedual": "schedule",
    "succesful": "successful",
    "untill": "until",
    "vehical": "vehicle",
    "vaccation": "vacation",
    "vacaton": "vacation",
    "awesom": "awesome",
    "awsome": "awesome",
    "beautifull": "beautiful",
    "beutiful": "beautiful",
    "delicous": "delicious",
    "delishus": "delicious",
    "favorit": "favorite",
    "favrite": "favorite",
    "famly": "family",
    "frend": "friend",
    "happpy": "happy",
    "peopel": "people",
    "poeple": "people",
    "realy": "really",
    "thier": "their",
    "togeather": "together",
    "togther": "together",
    "truely": "truly",
    "usally": "usually",
    "usully": "usually",
    "writting": "writing",
    "runing": "running",
    "swiming": "swimming",
    "shoping": "shopping",
    "stoping": "stopping",
    "planing": "planning",
    "diner": "diner",  # keep valid word untouched
}
# Ensure valid words are never remapped in COMMON_MISSPELLINGS
COMMON_MISSPELLINGS.pop("diner", None)

# ---------------------------------------------------------------------------
# Curated everyday English vocabulary (Tier 1)
# Complements the noun-heavy Codenames / Prompts / Starshot banks with common
# verbs, adjectives, adverbs, compounds, everyday nouns, and cultural foods so
# valid words are never wrongly merged or corrupted.
# ---------------------------------------------------------------------------
EVERYDAY_WORDS_TEXT = """
about above across act action active actor actual add address adult adventure advice
after afternoon again against age agency agent ago agree ahead air airline airplane
airport alarm album alien alive all alley allow almost alone along already also always
amaze amazing america american among amount ancient angel anger angle angry animal ankle
announce annual another answer ant antique anxiety any anybody anyone anything anyway
anywhere apart apartment apology appear apple apply approach april apron arcade arch
area argue arm armor army around arrange arrest arrive arrow art artist ash aside ask
asleep aspect assist assume astronaut ate athlete atlas atom attack attempt attend
attention attic attitude attract auction audience audio august aunt author auto autumn
avalanche available avenue average avocado avoid awake award aware away awesome awful
awkward axe baby back backpack bacon bad badge badger bag bagel baggage baguette bake
baker bakery balance balcony bald ball ballet balloon ballot bamboo banana band bandage
bang banjo bank banner banquet bar barbecue barber bare bargain bark barn barrel base
baseball basement basic basil basin basis basket basketball bass bat batch bath bathrobe
bathroom battery battle bay beach bead beak beam bean bear beard beast beat beautiful
beauty beaver because become bed bedroom bee beef beehive beer beet beetle before beg
begin beginner beginning behave behavior behind beige being belief believe bell belly
belong below belt bench bend beneath benefit berry beside best bet better between beyond
bible bicycle bid big bike bikini bill billion bin bind bingo biology bird birth birthday
biscuit bison bit bite bitter black blackberry blackboard blade blame blank blanket blast
blaze bleach blend bless blind blink bliss blizzard block blond blonde blood bloom
blossom blot blouse blow blue blueberry blush board boat boba bobcat body boil bold bolt
bomb bond bone bonfire bonnet bonus book bookcase bookmark boom boost boot booth border
bore bored boring born borrow boss both bother bottle bottom bounce bound bouquet bow
bowl box boxer boxing boy boyfriend bracelet bracket braid brain brake branch brand brass
brave bread break breakfast breath breathe breeze brew brick bride bridge brief bright
brilliant bring brisk broad broccoli broil broke broken bronze brood brook broom broth
brother brought brown brownie bruise brush bubble bubblegum buck bucket buckle bud buddy
budget buffalo buffet bug build builder building bulb bulk bull bullet bully bump bumper
bun bunch bundle bungalow bunny burger burglar burial burn burst bury bus bush business
bust busy but butcher butter butterfly button buy buyer buzz bye cab cabbage cabin
cabinet cable cacao cactus cafe cafeteria cage cake calcium calendar calf call calm camel
camera camp campfire campus can canal canary cancel cancer candle candy cane cannon canoe
canopy cantaloupe canvas canyon cap capable capacity cape capital captain caption capture
car caramel caravan carbon card cardboard cardinal care career careful careless caress
cargo caribou carnival carol carpet carrot carry cart carton cartoon carve case cash
cashew casino cast castle casual cat catalog catch catcher category caterpillar cathedral
cattle caught cause caution cave cavern caviar cease cedar ceiling celebrate celebration
celery cell cellar cello cement cemetery cent center central century cereal ceremony
certain chain chair chai chalk challenge chamber chameleon champ champion chance change
channel chant chaos chap chapel chapter character charcoal charge charity charm chart
chase chat cheap cheat check checker cheddar cheek cheer cheerful cheese cheeseburger
cheetah chef chemical chemistry cherry chess chest chestnut chew chewy chick chicken
chief child childhood chili chill chilly chime chimney chimp chimpanzee chin china chip
chipmunk chipotle chirp chisel chocolate choice choir choke choose chop chord chorus
chose chosen chowder chrome chuckle chunk church churn churro cider cigar cilantro
cinema cinnamon circle circuit circus citizen citrus city civil claim clam clamp clan
clap clarify clash clasp class classic classroom clatter claw clay clean cleaner clear
clerk clever click client cliff climate climb cling clinic clip cloak clock clog clone
close closed closet cloth clothes cloud cloudy clove clover clown club clue clump clumsy
cluster clutch coach coal coast coaster coat cobra cobweb cockatoo cocoa coconut cod code
coffee coffin cog coil coin cola cold collar collect college collide colony color
colorful colt column comb combat combine come comedy comet comfort comic comma command
comment commerce commercial commit common community compact company compare compass
compete complain complete complex compliment compose composer compound compress computer
concept concern concert concrete condense condition condo conduct conductor cone
confess confetti confident confirm conflict confuse connect conquer conscious consent
consider consist console constant construct consult consume contact contain container
content contest context continent continue contract contrast control convert convey
convince cook cookbook cookie cooking cool coop cooperate cope copper copy coral cord
core cork corn corner cornet corona correct corridor cost costume cozy cot cottage
cotton couch cougar cough could council count counter country county couple coupon
courage course court courtyard cousin cover cow coward cowboy coyote crab crack cracker
cradle craft craftsman cram cramp crane crank crash crate crater crave crawl crayon crazy
creak cream creamy crease create creative creator creature credit creek creep crepe
crescent crest crew crib cricket crime criminal crimson cringe crisp crispy critic
crocodile croissant crook crop cross crosswalk crow crowd crowded crown crucial crude
cruel cruise crumb crumble crunch crunchy crush crust crutch cry crystal cub cube cubic
cuckoo cucumber cuddle cue cuff cuisine cult culture cup cupboard cupcake cupid curb curd
cure curiosity curious curl curly currant current curry curse curtain curve cushion
custard custom customer cut cute cutlery cycle cyclone cylinder cymbal cypress dad daddy
daffodil dagger daily dairy daisy dale dam damage damp dance dancer dandelion danger
dangerous dangle dare daring dark darken darkness darling dart dash data database date
daughter dawn day daydream daylight dazzle dead deadline deaf deal dealer dean dear
death debate debris debt decade decay december decent decide decision deck declare
decline decode decorate decoration decoy decrease dedicate deep deer defeat defend
defense define definite definitely degree delay delete delicate delicious delight deliver
delivery delta deluxe demand demo demon demonstrate denim dense dent dentist deny
depart department depend deposit depot depth deputy derby derive descend describe
description desert deserve design designer desire desk desktop despair dessert destiny
destroy detail detect detective detector determine detour develop device devil devote
dew diagonal diagram dial dialect dialog diamond diaper diary dice dictate dictionary did
die diesel diet differ difference different difficult dig digest digit digital dignity
dilemma dime dimple dine diner dining dinner dinosaur dip diploma direct direction
director dirt dirty disable disagree disappear disaster disc discard discipline disco
discount discover discovery discuss discussion disease dish disk dislike dismiss display
distance distant distinct distract distribute district ditch dive diver diverse divide
divine division divorce dizzy do dock doctor document dodge doe dog doll dollar dolphin
domain dome domestic dominant dominate donate done donkey donor donut doodle doom door
doorbell doormat doorway dope dormant dorsal dosa dose dot double doubt dough dove down
download downtown dozen drab draft drag dragon dragonfly drain drama dramatic drank
drape drastic draw drawer drawing drawn dread dream dreamy dreary dress dresser drew
dribble drift drill drink drip drive driver driveway drizzle drone droop drop drought
drove drown drowsy drug drum drummer drunk dry dual dub duck duct dude due duel duet
dug duke dull dumb dummy dump dumpling dune dung dungeon dunk duo duplicate durable
during dusk dust dusty duty dwarf dwell dye dynamic dynamite dynasty each eager eagle
ear early earn earnest earring earth earthquake ease easel east eastern easy eat echo
eclair eclipse eco economy edge edible edit editor educate education eel effect effective
effort egg eggplant ego eight eighteen eighth eighty either elbow elder elect election
electric electricity electron elegant element elephant elevate elevator eleven elf
eligible eliminate elite elk elm else elsewhere email embark embarrass embassy ember
emblem embody embrace embroider emerald emerge emergency emotion emperor emphasis
empire employ employee employer empty enable enamel enchant enclose encore encounter
encourage end endless endorse endure enemy energy enforce engage engine engineer english
engrave enhance enjoy enormous enough enrich enroll ensure enter enterprise entertain
enthusiasm entire entrance entry envelope environment envy epic episode equal equator
equip equipment era erase eraser erect errand error erupt escape escort especially
espresso essay essence essential establish estate estimate eternal ether ethics ethnic
euro europe european evacuate evade evaluate evaporate eve even evening event eventual
ever evergreen every everybody everyday everyone everything everywhere evidence evil
evolve exact exam examine example exceed excel excellent except exchange excite excited
exciting exclaim exclude excuse execute executive exercise exhaust exhibit exile exist
exit exotic expand expect expense expensive experience experiment expert explain explode
exploit explore explorer explosion export expose express extend extent exterior external
extra extract extreme eye eyebrow eyelash eyelid fable fabric face facility fact factor
factory fade fail failure faint fair fairy faith fake falcon fall false fame familiar
family famine famous fan fancy fang fantastic fantasy far farce fare farewell farm
farmer farmhouse fashion fast fasten fat fatal fate father fatigue faucet fault favor
favorite fawn fear feast feat feather feature february fed federal fee feed feel feet
fell fellow felt female fence fennel fender ferment fern ferret ferry fertile festival
festive fetch feta fever few fiber fiction fiddle field fierce fiesta fifteen fifth fifty
fig fight fighter figure file fill fillet film filter filth fin final finally finance
find fine finger finish fir fire firecracker firefighter firefly fireplace firework firm
first fish fisher fisherman fishing fist fit five fix fizz fjord flag flake flame
flamingo flange flank flap flare flash flashlight flask flat flatter flavor flaw flea
fled flee fleece fleet flesh flew flex flexible flick flicker flight fling flint flip
flipper flirt float flock flood floor flop flora floral florist floss flour flourish
flow flower flu fluff fluffy fluid fluke flute flutter fly foam focus fog foggy foil
fold folder folk follow fond food fool foot football footprint footstep for forbid
force forecast forehead foreign forest forever forge forget forgive fork form formal
format former formula fort forth fortune forty forum forward fossil foster fought foul
found foundation fountain four fourteen fourth fowl fox foyer fraction fragile fragment
frame france franchise frank frantic fraud fray freak freckle free freedom freeze
freezer freight french frenzy frequent fresh fret friday fridge friend friendly
friendship fries fright frighten frigid frill fringe frisbee frisk frog frolic from
front frost frosty froth frown froze frozen fruit fruity fry fudge fuel fulfill full
fumble fume fun function fund fundamental funeral fungus funnel funny fur furious furnace
furnish furniture furry further fury fuse fusion fuss future fuzz fuzzy gadget gag gain
gala galaxy gale gallery gallop gamble game gang gap garage garbage garden garlic
garment garnish gas gash gasp gate gather gauge gave gay gaze gear gecko gee geek gel
gelato gem gender gene general generate generation generous genie genius gentle
gentleman genuine geography geology geometry germ german gesture get geyser ghost giant
gift giggle gild gill gin ginger gingerbread giraffe girl girlfriend give given glacier
glad glade glamour glance gland glare glass glasses glaze gleam glee glen glide glider
glimmer glimpse glint glisten glitch glitter globe gloom gloomy glory gloss glossy
glove glow glue glum glutton gnome go goal goat goblet goblin god goddess gold golden
golf gondola gong good goodbye goods goofy goose gopher gorge gorgeous gorilla gospel
gossip got gouda gourd govern government gown grab grace graceful grade gradual graduate
graffiti grain gram grammar grand grandchild grandfather grandma grandmother grandpa
grandson granite grant grape grapefruit graph graphic grasp grass grasshopper grate
grateful gratify grave gravel gravity gravy gray graze grease greasy great greed greedy
green greenhouse greet greeting grew grey grid grief grill grim grime grin grind grip
grit grizzly groan grocer grocery groom groove grope gross grotto ground group grove
grow growl grown growth grub grudge gruel gruff grumble grumpy grunt guacamole guarantee
guard guardian guava guess guest guide guild guilt guilty guitar gulf gull gulp gum
gummy gun guppy guru gush gust gut gutter guy gym gymnast gymnastics gyro habit habitat
hack haddock hag hail hair haircut hairdresser hairy hake half halibut hall hallway halo
halt halve ham hamburger hammer hammock hamper hamster hand handbag handful handicap
handle handmade handsome hang hangar happen happy harbor hard harden hardly hardware
hare harm harmony harness harp harpoon harsh harvest has hash haste hasty hat hatch
hate haul haunt have haven hawk hay hazard haze hazel hazy he head headache headline
headphone headphones headquarters heal health healthy heap hear heard heart hearth hearty
heat heater heath heather heave heaven heavy heckle hectic hedge hedgehog heed heel
heft hefty height heir held helicopter helium hell hello helm helmet help helper helpful
hem hemisphere hemp hen hence henna herb herd here heritage hermit hero heroic heroin
heron herring hers herself hesitate hexagon hey hi hibernate hiccup hickory hid hidden
hide high highland highlight highway hike hill hillside hilt him himself hind hinge hint
hip hippo hippopotamus hire his hiss history hit hitch hive hoagie hoard hoarse hoax hob
hobbit hobby hockey hocus hoe hog hoist hold holder hole holiday hollow holly hologram
holy home homeland homemade homesick hometown homework honest honey honeycomb honeymoon
honk honor hood hoof hook hoop hoot hop hope hopeful horizon horn hornet horrible horror
horse horseshoe hose hospital host hostage hostel hot hotdog hotel hound hour house
household hover how however howl hub hubbub huddle hue huff hug huge hula hulk hull hum
human humble humid humidity hummus humor hump humus hunch hundred hung hunger hungry hunk
hunt hunter hurdle hurl hurricane hurry hurt husband hush husk husky hustle hut hyacinth
hybrid hydrant hydraulic hydro hyena hygiene hymn hype hyper hyphen hypnosis hypnotic
ice iceberg icicle icing icon icy idea ideal identical identify identity idiom idiot idle
idli idol if igloo ignite ignore iguana ill illegal illness illusion illustrate image
imagine imitate immense immune impact impair impala impart impatient impeach impede
impel imperial implement imply import impose impossible impress impression impressive
improve impulse in inch incident incline include income incoming increase incredible
incubate indeed indent independent index india indian indicate indigo indirect individual
indoor indulge industry infant infect infer inferior infinite inflate influence info
inform informal information infrared infuse genius inhabit inhale inherit initial inject
injure injury ink inland inlay inlet inn inner inning innocent innovate input inquire
inquiry insect insert inside insight insist inspect inspector inspire install instance
instant instead instinct institute instruct instrument insult insure intact intake
integer integral integrate integrity intellect intelligent intend intense intent interact
interest interesting interfere interior internal international internet interpret
interrupt interval intervene interview intimate into intrigue introduce invade invalid
invent invention inventor inventory invert invest investigate invite invoice invoke
involve inward iris iron irony island isle isolate issue it italian italic itch item
ivory ivy jab jack jacket jackpot jade jag jaguar jail jalapeno jam jamboree jammy jan
janitor january japan japanese jar jargon jasmine jasper java jaw jay jazz jealous jeans
jeep jeer jelly jellyfish jerk jersey jest jester jet jewel jewelry jib jigsaw jilt
jingle jinx jitter job jockey jog join joint joke joker jolly jolt journal journey joust
joy joyful joystick judge judgment judo jug juggle juice juicy jukebox july jumble jumbo
jump jumper junction june jungle junior juniper junk junta jury just justice justify jut
juvenile kale kangaroo karaoke karat karate kayak kebab keel keen keep keeper keg kelp
kennel kept kerchief kernel kerosene ketchup kettle key keyboard keyhole keypad khaki
kick kid kidnap kidney kill killer kilo kilogram kilometer kilt kimchi kin kind kinder
kindergarten kindle kindly kindness king kingdom kink kiosk kipper kiss kit kitchen kite
kitten kiwi knack knapsack knead knee kneel knelt knew knickers knife knight knit knob
knock knoll knot know knowledge known knuckle koala korma kpop krill kudos kung lab label
labor laboratory lace lack lacquer lad ladder ladle lady ladybug lag lagoon laid lain
lair lake lamb lame lament lamp lance land landfill landing landlord landmark landscape
lane language lantern lap lapel lapse laptop lard large largely lark larva lasagna laser
lash lass lasso last latch late lately later latest latex lath lather latin latitude
latter lattice laud laugh laughter launch laundry laurel lava lavender lavish law lawn
lawsuit lawyer lax lay layer layout lazy lead leader leaf leaflet league leak lean leap
learn lease leash least leather leave lecture led ledge ledger lee leech leek leer left
leg legacy legal legend legendary legging legion legislate leisure lemon lemonade lemur
lend length lens lent lentil leopard leotard less lessen lesson lest let lethal letter
lettuce level lever levy lewd liars libel liberal liberty library lice license lick lid
lie life lifeguard lifeless lifetime lift light lighten lighter lighthouse lightning like
likely lilac lilt lily limb lime limerick limit limp linden line linen liner linger
lingo link linseed lint lion lip lipstick liquid liquor lisp list listen lit liter
literal literature lithe litter little live lively liver livestock livid living lizard
llama load loaf loam loan loathe lobby lobe lobster local locate location lock locker
locket locomotive locust lodge loft lofty log logic logo loin loiter loll lollipop lone
lonely long look loom loop loose loot lop lord lore lorry lose loser loss lost lot
lotion lottery lotus loud lounge louse lousy love lovely lover low lower loyal lozenge
lubricate luck lucky lucrative lug luggage lukewarm lull lullaby lumber lump lumpy lunar
lunch luncheon lung lunge lupine lure lurk lush lust luster lute luxury lychee lye lying
lynx lyre lyric mac macaron macaroni macaroon mace machete machine mackerel macro mad
madam madden made magazine magenta maggot magic magician magma magnet magnetic magnolia
magpie maid maiden mail mailbox main mainland mainly maintain maize major majority make
maker makeup malady malaria male mall mallard mallet mallow malt mama mammal mammoth man
manage manager manatee mandarin mandate mane maneuver manga mango mangrove mania maniac
manifest manifold manipulate mankind manner manor mansion mantel mantis mantle manual
manufacture manure manuscript many map maple mar marathon marble march mare margarine
margin marigold marina marinara marine mariner marionette mark marker market marmalade
marmot maroon marquee marriage married marrow marry marsh marshmallow marsupial mart
martial martin marvel marvelous masala mascot mash mask mason masquerade mass massacre
massage massive mast master mat match mate material maternal math mathematics matrix
matter mattress mature maul mauve maverick maw max maxim maximum may maybe mayhem
mayonnaise mayor maze me meadow meager meal mean meaning meantime meanwhile measles
measure meat mecca mechanic medal meddle media medical medicine medieval medium medley
meek meet meeting mega megaphone melancholy mellow melody melon melt member membrane
memo memoir memory men menace mend mental mention menu meow merchandise merchant mercury
mercy mere merge merit mermaid merry mesh mess message messenger messy met metal meteor
meter method metro metronome mew mexican mexico mice micro microchip microphone
microscope microwave mid midday middle midget midnight midst might mighty migrate mild
mildew mile military milk milkshake mill millennium millet millimeter million mime mimic
mince mind mine mineral mingle mini miniature minimal minimum mining minister mink minor
minority mint minus minute miracle mirage mire mirror mirth misbehave mischief miserable
misery misfit mishap mislead miss missile mission mist mistake mister mistress misty
mite mitten mix mixer mixture moan moat mob mobile mocha mock mode model moderate
modern modest modify module mohawk moist moisture molar molasses mold mole molecule
mollusk molt mom moment mommy monarch monastery monday money mongoose monitor monk
monkey mono monologue monopoly monster montage month monthly monument moo mood moody
moon moonlight moor moose mop moped moral morale more moreover morning morose morsel
mortal mortar mosaic mosque mosquito moss most mostly motel moth mother motion motive
motor motorbike motorcycle motto mound mount mountain mourn mouse moustache mouth move
movement movie mow much muck mud muddy muffin mug muggy mulch mule mull multi multiple
multiply mumble mummy munch mundane municipal mural murder murmur muscle museum mush
mushroom mushy music musical musician musk musket muskrat mussel must mustache mustard
muster musty mutant mutate mute mutiny mutt mutter mutton mutual muzzle my myself mystery
mystic myth mythology nab nacho nag nail naive naked name nanny nap nape napkin narcissus
narrate narrow nasal nasty nation national native natural nature naught naughty nausea
nautical naval nave navel navigate navy near nearby nearly neat nebula necessary neck
necklace nectar need needle negative neglect negotiate neighbor neighborhood neither neon
nephew nerd nerve nervous nest net network neutral never new newborn newly news
newsletter newspaper next nib nibble nice niche nick nickel nickname niece nifty night
nightgown nightmare nil nimble nine nineteen ninety ninth nip nipple nit nitrogen no
noble nobody nod node noise noisy nomad none noodle nook noon noose nor norm normal
north northern nose nostril not notable notch note notebook nothing notice notify notion
noun nourish novel novelty november novice now nowhere nozzle nuclear nucleus nude
nudge nugget nuisance null numb number numeral numerous nun nurse nursery nut nutmeg
nutrient nutrition nutshell nuzzle nylon nymph oaf oak oar oasis oat oath oatmeal obey
object oblige oblique oblong obscure observe obsess obsidian obstacle obtain obvious
occasion occupy occur ocean ocelot octagon octave october octopus odd odds ode odor of
off offend offense offer office officer official offset often ogre oh oil ointment ok
okay okra old olive olympic omelet omen omit on once one onion online only onset onto
onyx ooze opal opaque open opera operate opinion opossum opponent opportunity oppose
opposite optic optical option opulent or oracle oral orange orangutan orbit orchard
orchestra orchid ordain ordeal order ordinary ore oregano organ organic organism organize
orient origami origin original oriole ornament orphan ostrich other otter ought ounce our
ours ourselves out outbreak outcome outdoor outer outfit outing outlaw outlet outline
outlook output outrage outset outside outskirts oval oven over overall overcoat overcome
overdue overflow overhead overlap overlook overnight overseas overtake overthrow overtime
overture overview owe owl own owner ox oxide oxygen oyster ozone pace pack package packet
pact pad paddle paddock padlock pagan page pageant pagoda paid pail pain painful paint
painter painting pair pajama palace palate pale palette pall pallet palm pamper pan
pancake panda pane panel paneer pang panic panorama pansy pant panther pantry pants papa
papaya paper paprika papyrus par parachute parade paradise paradox paraffin paragraph
parallel paralyze paramedic paramount parasol parcel parch parchment pardon parent park
parka parliament parlor parmesan parrot parse parsley parsnip part partial participate
particle particular partner partridge party pass passage passenger passion passive
passport password past pasta paste pastel pastime pastor pastry pasture pat patch pate
patent path pathetic patience patient patio patrol patron patter pattern patty pause pave
pavement pavilion paw pawn pay payment pea peace peaceful peach peacock peak peal peanut
pear pearl peasant peat pebble pecan peck pedal peddle pedestal pedestrian peek peel peep
peer peg pelican pellet pelt pen penalty pencil pendant pending pendulum penguin peninsula
pennant penny pension peony people pep pepper pepperoni peppermint per perceive percent
perch perfect perform perfume perhaps peril period perish perk permanent permit
perpetual perplex persist person personal persuade pest pester pesto pet petal peter
petite petition petrify petrol petty petunia pew pewter phantom pharmacy phase pheasant
phenomenon phial phlegm pho phobia phoenix phone phony photo photograph phrase physical
piano piccolo pick picket pickle picnic picture pie piece pier pierce pig pigeon pigment
pike pile pilgrim pill pillar pillow pilot pimp pimple pin pinch pine pineapple ping pink
pinnacle pint pinto pioneer pious pipe pirate pistol piston pit pita pitch pitcher pith
pity pivot pixel pizza place placid plague plaid plain plan plane planet plank plant
plasma plaster plastic plate plateau platform platinum platoon platter play player
playful playground plaza plea plead pleasant please pleasure pleat pledge plenty pliable
pliers plight plod plop plot plow ploy pluck plug plum plumb plumber plume plump plunder
plunge plural plus plush ply plywood poach pocket pod podium poem poet poetry point poise
poison poke poker polar pole police policy polish polite polka poll pollen pollute polo
polygon polyp pomegranate pomp pompadour pond ponder pony poodle pool poop poor pop
popcorn pope poplar poppy popular porch pore pork porous porridge port portable portal
porter portfolio portion portrait pose position positive possess possible post postage
postal poster posture pot potato potent potion pottery pouch pounce pound pour pout
poverty powder power powerful pox practical practice prairie praise pram prank prawn pray
prayer preach precede precious precise predator predict prefer prefix pregnant prehistoric
prejudice premier premise premium prepare prescribe presence present preserve preside
president press pressure prestige presume pretend pretty pretzel prevail prevent preview
previous prey price prick pride priest primary prime primitive prince princess principal
principle print printer prior prism prison prisoner privacy private privilege prize pro
probable probe problem proceed process proclaim prod produce product profession professor
profile profit profound program progress prohibit project prolong prom prominent promise
promote prompt prone prong proof prop propel proper property prophecy prophet propose
prose prospect prosper protect protein protest protocol proud prove proverb provide
province provolone provoke prowl proxy prude prune pry psalm pub public publish puck
pudding puddle puff puffin pug pull pulley pulp pulpit pulse puma pump pumpkin pun punch
punctual puncture pundit pungent punish punk punt puny pup pupil puppet puppy purchase
pure puree purge purple purpose purr purse pursue push pussy put putrid putt putty puzzle
pygmy pyramid python quack quad quail quaint quake qualify quality quantity quarrel
quarry quart quarter quartz quash quay queen queer quell quench query quesadilla quest
question queue quibble quick quiet quill quilt quince quinine quintet quip quirk quit
quite quiver quiz quota quote rabbit rabble rabid race raccoon rack racket radar radial
radiant radiate radical radio radish radius raffle raft rafter rag rage ragged raid rail
railing railroad rain rainbow raincoat rainy raise raisin raita rake rally ram ramble
ramen ramp rampage rampart ramrod ran ranch rancid random rang range ranger rank ransom
rant rap rapid rapids raptor rare rascal rash rasp raspberry rat rate rather ratio ration
rattle raucous ravage rave raven ravine ravioli raw ray rayon raze razor reach react read
reader ready real realize really realm ream reap rear reason rebel reboot rebuild recall
receipt receive recent recipe recite reckless reckon reclaim recline recognize recoil
recommend record recover recruit rectangle red redden redeem reduce reed reef reek reel
refer referee refine reflect reform refrain refresh refuge refund refuse regal regard
regime region register regret regular regulate reign reinforce reject rejoice relate
relation relative relax relay release relentless relevant reliable relic relief relieve
religion relish reluctant rely remain remark remedy remember remind reminisce remnant
remote remove rename render renew rent repair repeat repel repent replace replay reply
report repose represent reptile republic request require rescue research resemble resent
reserve reservoir reside resident residue resign resist resolve resort resource respect
respond response rest restaurant restore restrain restrict result resume retail retain
retire retort retreat retrieve retro return reveal revel revenge revenue revere reverse
revert review revise revive revoke revolt revolution revolve reward rewind rewrite
rhapsody rhetoric rhino rhinoceros rhombus rhubarb rhyme rhythm rib ribbon rice rich rick
rid riddle ride rider ridge ridicule rifle rift rig right rigid rigor rile rim rind ring
rink rinse riot rip ripe ripple rise risk risotto rite ritual rival river rivet road
roam roar roast rob robber robe robin robot robust rock rocket rocky rod rode rodent
rodeo rogue role roll roller rollercoaster romance romantic romp roof rook rookie room
roommate roost rooster root rope rose rosemary rosin roster rosy rot rotate rotten
rouge rough round rouse route routine rove row royal rub rubber rubbish rubble ruby
ruckus rudder ruddy rude rue ruff ruffle rug rugby rugged ruin rule ruler rum rumble
rummage rumor rump run rung runner runway rupture rural rush rust rustic rustle rut
ruthless rye sabbath saber sable sabotage sac sack sacred sacrifice sad saddle safari
safe safety saffron sag saga sage said sail sailor saint sake salad salami salary sale
saliva salmon salon salsa salt salty salute salvage same samosa sample samurai sand
sandal sandbox sandwich sandy sane sang sank santa sap sapphire sarcasm sardine sari
sash sashimi sass sassy sat satan satchel satin satire satisfy saturate saturday saturn
sauce saucepan saucer saucy sauna saunter sausage saute savage savanna save savior savor
savory saw sax saxophone say scab scaffold scald scale scallop scalp scam scamp scan
scandal scanner scant scar scarce scare scarecrow scarf scarlet scary scatter scene
scenery scent scepter schedule scheme scholar school science scientist scissors scoff
scold scoop scoot scooter scope scorch score scorn scorpion scotch scour scout scowl
scramble scrap scrape scratch scrawl scream screech screen screw scribble scribe script
scroll scrub scruff sculpt sculpture scum sea seabird seafood seagull seal seam search
season seat seaweed secede second secret section sector secure sedan sedate see seed seek
seem seen seep seesaw segment seize seldom select self selfish sell seller seltzer
semester semi senate send senior sensation sense sensible sensitive sentence sentiment
sentry separate september sequel sequence serene serial series serious sermon serpent
serum servant serve server service sesame session set settle seven seventeen seventh
seventy several severe sew sewer sex shabby shack shade shadow shady shaft shag shake
shaky shale shall shallow sham shame shampoo shamrock shank shape shard share shark
sharp shatter shave shawl shawarma she sheaf shear sheath shed sheen sheep sheer sheet
shelf shell shelter shepherd sherbet sheriff sherry shield shift shimmer shin shine
shingle shiny ship shirt shiver shoal shock shoe shone shook shoot shop shore short
shorts shot should shoulder shout shove shovel show shower shown shrank shred shrewd
shriek shrill shrimp shrine shrink shroud shrub shrug shrunk shuck shudder shuffle shun
shunt shut shutter shuttle shy sibling sick side sidewalk siege sierra sieve sift sigh
sight sign signal signature silent silhouette silk silky sill silly silo silt silver
similar simmer simple simply sin since sincere sinew sing singer single singular sink
sip sir siren sirloin sister sit site situate six sixteen sixth sixty size sizzle skate
skeleton skeptic sketch skew skewer ski skid skill skillet skillful skim skimp skin
skinny skip skirt skit skull skunk sky skylight skyline skyscraper slab slack slag slam
slander slang slant slap slash slate slattern slaughter slave slaw slay sled sledge
sleek sleep sleepy sleet sleeve sleigh slender slept slice slick slid slide slight slim
slime slimy sling slink slip slipper slippery slit sliver slob slog slogan sloop slop
slope sloppy slot sloth slouch slough slow slug sluggish sluice slum slumber slump slung
slur slurp slush sly smack small smart smash smear smell smelly smelt smile smirk smite
smith smock smog smoke smoky smooth smother smudge smug snack snag snail snake snap
snare snarl snatch sneak sneaker sneer sneeze sniff snip snipe snob snoop snooze snore
snorkel snort snout snow snowball snowman snowy snub snuff snug snuggle so soak soap
soapy soar sob sober soccer social society sock socket soda sofa soft soften soggy
soil solar sold soldier sole solemn solid solo solstice solution solve somber some
somebody somehow someone something sometime somewhat somewhere son sonar song sonic
sonnet soon soot soothe sop soprano sorbet sorcerer sordid sore sorrow sorry sort soul
soulmate sound soup sour source south southern souvenir sow soy space spaceship spade
spaghetti span spank spar spare spark sparkle sparkler sparrow sparse spasm spat spatial
spatter spatula spawn speak speaker spear special species specific speck spectacle
spectrum speech speed spell spend spent sperm spew sphere spice spicy spider spike
spill spin spinach spinal spindle spine spinner spiral spire spirit spit spite splash
splatter splay spleen splendid splendor splice splint splinter split spoil spoke sponge
sponsor spoof spook spooky spool spoon spore sport spot spotlight spouse spout sprain
sprang sprawl spray spread spree sprig spring sprinkle sprint sprout spruce sprung spud
spunk spur spurn spurt spy squad square squash squat squawk squeak squeal squeeze squid
squint squirm squirrel squirt stab stable stack stadium staff stag stage stagger stain
stair staircase stake stale stalk stall stallion stamen stammer stamp stampede stance
stand standard stanza staple star starch stare stark starlight start startle starve
stash state static station statue status stay stead steady steak steal steam steamer
steed steel steep steer stein stem stench stencil step stereo sterile stern stew stick
sticker sticky stiff stifle stigma stile still stilt stimulate sting stingy stink stint
stipend stir stirrup stitch stock stocking stodgy stoic stoke stole stolen stomach stomp
stone stony stood stool stoop stop storage store stork storm stormy story stout stove
stow straddle straight strain strait strand strange stranger strangle strap strata
strategy straw strawberry stray streak stream street strength stress stretch strict
stride strife strike string strip stripe strive strobe stroke stroll strong struck
structure struggle strum strung strut stub stubble stubborn stucco stuck stud student
studio study stuff stuffy stumble stump stun stung stunt stupid stupor sturdy stutter
sty style stylus suave sub submarine submit subscribe subset subtle subtract suburb
subway succeed success such suck suction sudden suds sue suede suffer suffice suffix
sugar suggest suit suitable suitcase suite suitor sulfur sulk sullen sultan sultry sum
summary summer summit summon sumo sun sunburn sundae sunday sunflower sunglasses sunlight
sunny sunrise sunset sunshine super superb superior supermarket superpower supper supple
supply support suppose supreme sure surf surface surge surgeon surgery surly surname
surpass surplus surprise surrender surround survey survive sushi suspect suspend suspense
suspicion sustain swab swaddle swagger swallow swam swamp swan swap swarm swarthy
swash swat swath sway swear sweat sweater sweep sweet sweetheart swell swelter swept
swerve swift swig swim swimmer swindle swine swing swipe swirl swish swiss switch
swivel swollen swoon swoop sword swore sworn swung sycamore syllable symbol symmetry
sympathy symphony symptom sync syndicate syndrome synergy synonym syntax synth synthesis
syrup system tab tabby table tablet taboo tack tackle taco tact tactic tad tadpole taffy
tag tahini tail tailor taint take tale talent talk tall tallow tally talon tamale tame
tamper tan tandem tang tangerine tangle tango tangy tank tanker tantrum tap tape taper
tapestry tapioca tar tarantula tardy target tariff tarnish taro tarp tart task tassel
taste tasty tatter tattle tattoo taught taunt taut tavern tax taxi tea teach teacher teak
teal team teammate tear tease teaspoon teat tech technical technique teddy tedious tee
teem teen teenager teeter teeth teflon telegraph telephone telescope television tell
temper tempera temperature tempest temple tempo temporary tempt tempura ten tenable
tenant tend tender tendon tenet tennis tenor tense tent tenth tepid term terminal termite
terrace terrain terrible terrier terrific terrify territory terror terse test testament
testify tether text textile texture than thank that thatch thaw the theater theft their
them theme then theory therapy there thermal thermos these thesis they thick thicken
thicket thief thigh thimble thin thing think third thirst thirsty thirteen thirty this
thistle thong thorn thorough those though thought thousand thrash thread threat three
thresh threshold threw thrift thrill thrive throat throb throne throng throttle through
throw thrush thrust thud thug thumb thump thunder thursday thus thwart thyme tiara tic
tick ticket tickle tidal tide tidy tie tier tiger tight tikka tile till tilt timber time
timid tin tinder tine tingle tinker tinkle tinsel tint tiny tip tiptoe tirade tiramisu
tire tired tissue titan title titter to toad toast tobacco toboggan today toddler toe
toffee tofu toga together toggle toil toilet token told tolerate toll tomahawk tomato tomb
tome tomorrow ton tone tong tongs tongue tonic tonight tonsil too took tool toot tooth
toothbrush toothpaste top topaz topic topple torch tore torment tornado torpedo torrent
torso tortilla tortoise toss tot total tote totem totter touch tough toupee tour tourist
tournament tousle tout tow toward towel tower town toxic toy trace track tract tractor
trade tradition traffic tragedy trail trailer train trait traitor tram tramp trample
trance tranquil transact transfer transform transit translate transmit transparent
transplant transport trap trapeze trash trauma travel traveler traverse tray tread
treason treasure treat treaty treble tree trek trellis tremble tremendous tremor trench
trend trendy trespass tress trial triangle tribe tribunal tribute trick trickle trident
trifle trigger trill trim trio trip triple tripod trite triumph trivia trivial trod troll
trombone troop trophy tropic tropical trot trouble trough troupe trouser trout trowel
troy truce truck trudge true truffle truly trump trumpet truncate trundle trunk trust
truth try tub tuba tube tuck tuesday tuft tug tulip tulle tumble tummy tumor tuna tundra
tune tunic tunnel turban turbine turf turkey turmoil turn turnip turquoise turret turtle
tusk tussle tutor tuxedo twang tweak tweed tweet tweezers twelve twenty twice twig
twilight twin twine twinge twinkle twirl twist twit twitch two tycoon type typhoon
typical tyrant tzatziki udder udon ugly ukulele ulcer ultimate ultra umbrella umpire
unable unanimous unaware uncle uncover under undergo underground underline undermine
underneath understand undertake underwear undo undress uneasy uneven unexpected unfair
unfold unfortunate unhappy unicorn uniform unify union unique unison unit unite unity
universe university unjust unkind unknown unless unlike unlikely unload unlock unlucky
unmask unpack unpaid unpleasant unplug unreal unruly unsafe unscrew unseen untidy untie
until untimely untold unusual unveil unwind unwise unwrap up update upgrade uphold upkeep
upland uplift upload upon upper upright uproar uproot upset upside upstairs upstart
upstream uptake uptown upward uranium urban urchin urge urgent urn us usable usage use
useful useless user usher usual utensil utility utilize utmost utopia utter vacant
vacation vaccine vacuum vagabond vagrant vague vain vale valentine valet valiant valid
valley valor value valve vampire van vandal vane vanilla vanish vanity vanquish vantage
vapor variable variant variation variety various varnish varsity vary vase vast vat vault
veal vector veer vegan vegetable vegetarian vehicle veil vein velcro vellum velocity
velvet vend vendor veneer vengeance venison venom vent ventilate venture venue venus
veranda verb verbal verdict verge verify vermicelli vermin vernacular versatile verse
version versus vertebra vertical very vessel vest veteran veto vex via viable viaduct
vial vibrant vibrate vicar vice vicinity vicious victim victor victory video vie view
vigil vigor viking vile villa village villain vim vine vinegar vineyard vintage viola
violate violent violet violin viper viral virgin virtual virtue virus visa visage viscous
vise visible vision visit visitor visor vista visual vital vitamin vivid vixen vocal
vodka vogue voice void volatile volcano volley volleyball volt voltage volume volunteer
vomit voodoo voracious vortex vote voter vouch vow vowel voyage vulgar vulture vying wad
waddle wade wafer waffle waft wag wage wager wagon waif wail waist wait waiter waitress
waive wake walk walker wall wallaby wallet wallop wallow wallpaper walnut walrus waltz
wan wand wander wane want war ward warden wardrobe ware warehouse warfare warm warmth
warn warp warrant warren warrior wart wary was wash wasp waste watch water waterfall
watermelon waterproof watt wave waver wax way weak weaken wealth wealthy wean weapon
wear weary weasel weather weave web wed wedding wedge wednesday wee weed week weekday
weekend weekly weep weevil weigh weight weird welcome weld welfare well welt wench went
wept were west western wet whale wharf what wheat wheel wheeze whelp when where whereas
whet whether which whiff while whim whimper whimsical whine whinny whip whir whirl
whisk whisker whiskey whisper whistle white whittle whiz who whoever whole wholesale
wholesome whom whoop whoosh whose why wick wicked wicker wide widen widow width wield
wife wig wiggle wild wilderness wildlife wile will willow wilt wily wimp win wince winch
wind window windshield windy wine wing wink winner winter wipe wire wiry wisdom wise wish
wisp wistful wit witch with withdraw wither withhold within without witness witty wizard
wobble woe wok woke wolf woman womb won wonder wonderful wont woo wood wooden woodpecker
woods woody woof wool woolen word work worker world worm worn worry worse worship worst
worth worthy would wound wove woven wrangle wrap wrath wreak wreath wreck wren wrench
wrest wrestle wretch wriggle wring wrinkle wrist write writer writhe wrong wrote wrought
wrung wry yacht yak yam yank yap yard yarn yawn yea yeah year yearn yeast yell yellow
yelp yen yes yesterday yet yew yield yodel yoga yogi yogurt yoke yolk yonder you young
your yours yourself youth yowl yucca yuck yule yummy yurt zany zap zeal zebra zenith zero
zest zigzag zinc zing zip zipper zircon zit zodiac zombie zone zoo zoom zucchini
"""

# Words ending in 's' that should NOT be conflated with their stripped form
PLURAL_STRIP_EXCEPTIONS: Set[str] = {
    "news",
    "shorts",
    "glasses",
    "blues",
    "goods",
    "means",
    "savings",
    "grounds",
    "clothes",
    "pants",
    "jeans",
    "scissors",
    "customs",
    "politics",
    "physics",
    "maths",
    "series",
    "species",
    "headquarters",
    "woods",
    "arms",
    "times",
    "works",
    "mars",
    "venus",
    "paris",
    "texas",
    "vegas",
    "tennis",
    "christmas",
    "cactus",
    "octopus",
    "hippopotamus",
    "platypus",
    "walrus",
    "circus",
    "campus",
    "chorus",
    "citrus",
    "focus",
    "bonus",
    "lotus",
    "virus",
    "minus",
    "plus",
    "bus",
    "gas",
    "yes",
    "his",
    "has",
    "was",
    "this",
    "thus",
    "lens",
    "moss",
    "boss",
    "loss",
    "toss",
    "cross",
    "floss",
    "gloss",
    "glass",
    "grass",
    "class",
    "brass",
    "pass",
    "mass",
    "bass",
    "dress",
    "press",
    "chess",
    "bless",
    "guess",
    "mess",
    "less",
    "kiss",
    "miss",
    "bliss",
    "hiss",
    "swiss",
    "abyss",
    "fuss",
    "truss",
}


class _SpellIndex:
    """Lazy-built frequency-tiered English dictionary + 1-delete & phonetic index."""

    def __init__(self) -> None:
        self._built = False
        self.tier1: Set[str] = set()  # Highest priority everyday English words
        self.tier2: Set[str] = set()  # Common arcade / trivia / starshot words
        self.known: Set[str] = set()  # All valid words (never auto-corrected away)
        self.weights: Dict[str, float] = {}
        self.delete1: Dict[str, List[str]] = {}
        self.phonetic: Dict[str, List[str]] = {}

    def ensure_built(self) -> None:
        if self._built:
            return
        self._built = True

        t1: Set[str] = set()
        for tok in re.findall(r"[a-z]+", EVERYDAY_WORDS_TEXT.lower()):
            if len(tok) >= 2:
                t1.add(tok)
        for _, w in RAW_PROMPTS:
            for tok in re.findall(r"[a-z]+", str(w).lower()):
                if len(tok) >= 2:
                    t1.add(tok)
        for w in ENGLISH_CODENAMES_WORDS:
            for tok in re.findall(r"[a-z]+", str(w).lower()):
                if len(tok) >= 2:
                    t1.add(tok)
        for k, vs in ENGLISH_CLUE_THEMES.items():
            for s in [k] + list(vs):
                for tok in re.findall(r"[a-z]+", str(s).lower()):
                    if len(tok) >= 2:
                        t1.add(tok)
        for canon in US_UK_VARIANTS.values():
            t1.add(canon)
        for canon in COMMON_MISSPELLINGS.values():
            for tok in re.findall(r"[a-z]+", canon.lower()):
                if len(tok) >= 2:
                    t1.add(tok)

        t2: Set[str] = set()
        for q in TRIVIA_QUESTIONS:
            for s in [q.get("text", "")] + list(q.get("options") or []):
                for tok in re.findall(r"[a-z]+", str(s).lower()):
                    if len(tok) >= 3 and tok not in t1:
                        t2.add(tok)
        for q in STARSHOT_QUESTIONS:
            for tid in ("liftoff", "stratosphere", "low_orbit"):
                for it in q.get("tiers", {}).get(tid, []):
                    for tok in re.findall(r"[a-z]+", str(it.get("name") or "").lower()):
                        if len(tok) >= 3 and tok not in t1:
                            t2.add(tok)

        t3: Set[str] = set()
        for q in STARSHOT_QUESTIONS:
            for it in q.get("tiers", {}).get("lunar", []):
                for tok in re.findall(r"[a-z]+", str(it.get("name") or "").lower()):
                    if len(tok) >= 3 and tok not in t1 and tok not in t2:
                        t3.add(tok)

        self.tier1 = t1
        self.tier2 = t2
        self.known = t1 | t2 | t3 | set(US_UK_VARIANTS.keys())

        # Index Tier 1 and Tier 2 words as auto-correction targets
        for w in t1:
            self.weights[w] = 1.0
        for w in t2:
            self.weights[w] = 0.72

        del1: Dict[str, List[str]] = {}
        phon: Dict[str, List[str]] = {}
        for w in self.weights:
            if len(w) < 3:
                continue
            del1.setdefault(w, []).append(w)
            for i in range(len(w)):
                d = w[:i] + w[i + 1 :]
                del1.setdefault(d, []).append(w)
            pk = _phonetic_key(w)
            if pk:
                phon.setdefault(pk, []).append(w)

        self.delete1 = del1
        self.phonetic = phon

    def is_known_word(self, word: str, extra_known: Optional[Set[str]] = None) -> bool:
        self.ensure_built()
        w = word.lower()
        if not w or not w.isalpha():
            return False
        if w in self.known or (extra_known and w in extra_known):
            return True
        # Safe morphological inflection check against Tier 1 + Tier 2 stems
        stems = self.tier1 | self.tier2
        lw = len(w)
        if lw > 4 and w.endswith("ies") and (w[:-3] + "y") in stems:
            return True
        if lw > 4 and w.endswith("ves") and ((w[:-3] + "f") in stems or (w[:-3] + "fe") in stems):
            return True
        if lw > 4 and w.endswith("es") and w[:-2] in stems:
            return True
        if lw > 3 and w.endswith("s") and not w.endswith("ss") and w[:-1] in stems:
            return True
        if lw > 4 and w.endswith("ied") and (w[:-3] + "y") in stems:
            return True
        if lw > 4 and w.endswith("ed"):
            base = w[:-2]
            if base in stems or (w[:-1] in stems):
                return True
            if len(base) >= 3 and base[-1] == base[-2] and base[:-1] in stems:
                return True
        if lw > 5 and w.endswith("ing"):
            base = w[:-3]
            if base in stems or (base + "e") in stems:
                return True
            if len(base) >= 3 and base[-1] == base[-2] and base[:-1] in stems:
                return True
        if lw > 4 and w.endswith("ier") and (w[:-3] + "y") in stems:
            return True
        if lw > 5 and w.endswith("iest") and (w[:-4] + "y") in stems:
            return True
        if lw > 4 and w.endswith("er"):
            base = w[:-2]
            if base in stems or (w[:-1] in stems):
                return True
            if len(base) >= 3 and base[-1] == base[-2] and base[:-1] in stems:
                return True
        if lw > 5 and w.endswith("est"):
            base = w[:-3]
            if base in stems or (base + "e") in stems:
                return True
            if len(base) >= 3 and base[-1] == base[-2] and base[:-1] in stems:
                return True
        if lw > 5 and w.endswith("ily") and (w[:-3] + "y") in stems:
            return True
        if lw > 4 and w.endswith("ly") and w[:-2] in stems:
            return True
        if lw > 6 and w.endswith("ness") and (w[:-4] in stems or (w.endswith("iness") and (w[:-5] + "y") in stems)):
            return True
        if lw > 5 and w.endswith("ful") and w[:-3] in stems:
            return True
        if lw > 6 and w.endswith("less") and w[:-4] in stems:
            return True
        if lw > 5 and w.endswith("ish") and (w[:-3] in stems or (w[:-3] + "e") in stems):
            return True
        return False


_INDEX = _SpellIndex()


def is_known_english_word(word: str) -> bool:
    """Check the game's bundled English vocabulary, including common inflections."""
    return _INDEX.is_known_word(word)


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def _collapse_triple_letters(word: str) -> str:
    """Collapse 3+ consecutive identical letters (e.g. 'pizzza' -> 'pizza', 'coool' -> 'cool')."""
    return re.sub(r"([a-z])\1{2,}", r"\1\1", word)


def _collapse_triple_to_single(word: str) -> str:
    return re.sub(r"([a-z])\1{2,}", r"\1", word)


def _is_adjacent_transposition(a: str, b: str) -> bool:
    if len(a) != len(b):
        return False
    diffs = [i for i in range(len(a)) if a[i] != b[i]]
    return len(diffs) == 2 and diffs[1] == diffs[0] + 1 and a[diffs[0]] == b[diffs[1]] and a[diffs[1]] == b[diffs[0]]


def _is_double_letter_edit(a: str, b: str) -> bool:
    """True if one string is formed from the other by doubling or undoubling a single letter."""
    if abs(len(a) - len(b)) != 1:
        return False
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    for i in range(len(long_)):
        if long_[:i] + long_[i + 1 :] == short:
            if (i > 0 and long_[i] == long_[i - 1]) or (i + 1 < len(long_) and long_[i] == long_[i + 1]):
                return True
    return False


def _canonical_singular(word: str) -> str:
    """Reduce regular plural words to singular for matching (avoiding meaning-changing words)."""
    w = word.lower().strip()
    if not w or w in PLURAL_STRIP_EXCEPTIONS or len(w) <= 3:
        return w
    if w.endswith("ies") and len(w) > 4:
        # Preserve -ie nouns like cookie/cookies, movie/movies, brownie/brownies
        if _INDEX.is_known_word(w[:-1]):
            return w[:-1]
        return w[:-3] + "y"
    if w.endswith("ves") and len(w) > 4:
        cand_f = w[:-3] + "f"
        cand_fe = w[:-3] + "fe"
        if _INDEX.is_known_word(cand_fe):
            return cand_fe
        if _INDEX.is_known_word(cand_f):
            return cand_f
    if w.endswith(("ches", "shes", "xes", "zes", "sses")) and len(w) > 4:
        return w[:-2]
    if w.endswith("oes") and len(w) > 4:
        cand = w[:-2]
        if _INDEX.is_known_word(cand):
            return cand
    if w.endswith("s") and not w.endswith(("ss", "us", "is")):
        return w[:-1]
    return w


def _strip_leading_article(text: str) -> str:
    for art in ("the ", "an ", "a "):
        if text.startswith(art) and len(text) > len(art) + 1:
            return text[len(art) :].strip()
    return text


def _canonical_uk_to_us(word: str) -> str:
    w = word.lower()
    if w in US_UK_VARIANTS:
        return US_UK_VARIANTS[w]
    # Handle general British -ise / -ised / -ising / -our endings safely when US form is known
    if len(w) >= 6 and w.endswith("ise"):
        us = w[:-3] + "ize"
        if _INDEX.is_known_word(us):
            return us
    if len(w) >= 7 and w.endswith("ised"):
        us = w[:-4] + "ized"
        if _INDEX.is_known_word(us):
            return us
    if len(w) >= 5 and w.endswith("our"):
        us = w[:-3] + "or"
        if _INDEX.is_known_word(us):
            return us
    return w


def fix_word_spelling(word: str, extra_known: Optional[Set[str]] = None) -> Tuple[str, bool]:
    """Return (fixed_word_lowercase, was_spell_corrected) for a single alphabetic token.

    Guarantees:
      - Valid known English words (and their inflections) are NEVER altered.
      - US/UK variants are normalized consistently during matching without being
        flagged as typos unless explicitly misspelled.
      - Short OOV words/names (e.g., "chai", "boba", "kpop") are protected.
    """
    _INDEX.ensure_built()
    w = word.lower().strip()
    if not w or not w.isalpha():
        return w, False

    # 1. Explicit high-confidence misspelling map (checked before generic lookup)
    if w in COMMON_MISSPELLINGS:
        return COMMON_MISSPELLINGS[w], True

    # 2. Already a valid English word (or UK variant, or inflection)? Keep as-is!
    if _INDEX.is_known_word(w, extra_known=extra_known):
        return w, False

    # 3. Repeated 3+ letters (e.g. "pizzza" -> "pizza", "coool" -> "cool", "happpy" -> "happy")
    collapsed2 = _collapse_triple_letters(w)
    collapsed1 = _collapse_triple_to_single(w)
    if collapsed2 != w:
        if collapsed2 in COMMON_MISSPELLINGS:
            return COMMON_MISSPELLINGS[collapsed2], True
        if _INDEX.is_known_word(collapsed2, extra_known=extra_known):
            return collapsed2, True
        if _INDEX.is_known_word(collapsed1, extra_known=extra_known):
            return collapsed1, True
        # Continue searching with the collapsed form
        w_search = collapsed2
    else:
        w_search = w

    # 4. Require length >= 4 for automatic dictionary spelling correction
    if len(w_search) < 4:
        return w, False

    # 5. Gather candidates via 1-delete index + adjacent transpositions + phonetic skeleton
    cands: Set[str] = set()
    if w_search in _INDEX.delete1:
        cands.update(_INDEX.delete1[w_search])
    for i in range(len(w_search)):
        d = w_search[:i] + w_search[i + 1 :]
        if d in _INDEX.delete1:
            cands.update(_INDEX.delete1[d])
    for i in range(len(w_search) - 1):
        swapped = w_search[:i] + w_search[i + 1] + w_search[i] + w_search[i + 2 :]
        if swapped in _INDEX.weights:
            cands.add(swapped)

    in_phon = _phonetic_key(w_search)
    if in_phon and len(in_phon) >= 2 and in_phon in _INDEX.phonetic:
        cands.update(_INDEX.phonetic[in_phon])

    scored: List[Tuple[float, str]] = []
    lw = len(w_search)

    for cand in cands:
        if cand == w_search:
            continue
        lc = len(cand)
        max_len = max(lw, lc)
        if abs(lw - lc) > 2:
            continue
        dist = _damerau_levenshtein(w_search, cand)
        if dist == 0:
            continue

        char_sim = 1.0 - (dist / max_len)
        cand_phon = _phonetic_key(cand)
        phon_dist = _damerau_levenshtein(in_phon, cand_phon) if (in_phon and cand_phon) else 99
        phon_max = max(len(in_phon), len(cand_phon), 1)
        phon_sim = 1.0 - (phon_dist / phon_max)
        exact_phon = bool(in_phon and cand_phon and in_phon == cand_phon and len(in_phon) >= 2)
        same_start = (w_search[0] == cand[0]) or bool(in_phon and cand_phon and in_phon[0] == cand_phon[0])
        is_trans = _is_adjacent_transposition(w_search, cand)
        is_dbl = _is_double_letter_edit(w_search, cand)
        weight = _INDEX.weights.get(cand, 0.72)

        accepted = False
        if max_len <= 5:
            # Strict guard for 4-5 letter words so short names/slang are never corrupted
            if dist == 1 and weight >= 0.95:
                accepted = is_trans or is_dbl or (exact_phon and same_start)
        elif max_len <= 8:
            if dist == 1:
                accepted = same_start or is_trans or is_dbl or exact_phon
            elif dist == 2:
                accepted = (
                    (exact_phon and char_sim >= 0.70 and same_start)
                    or (phon_dist <= 1 and char_sim >= 0.75 and same_start and weight >= 0.95)
                )
        else:
            if dist <= 2 and char_sim >= 0.75:
                accepted = same_start or exact_phon or dist == 1
            elif dist == 3:
                accepted = (exact_phon or phon_dist <= 1) and char_sim >= 0.70 and same_start

        if not accepted:
            continue

        bonus = 0.0
        if is_trans:
            bonus += 0.18
        if is_dbl:
            bonus += 0.09
        if exact_phon:
            bonus += 0.14
        elif phon_dist == 1:
            bonus += 0.05
        if same_start:
            bonus += 0.04
        if lw == lc:
            bonus += 0.03
        # Avoid shrinking a 4-letter typo to a 3-letter word when a 4-letter fix exists
        if lc < 4 and lw >= 4:
            bonus -= 0.10
        # Tier-1 common words strongly preferred over obscure Tier-2 words
        score = (char_sim * 0.78) + (phon_sim * 0.10) + bonus + (weight * 0.12)
        scored.append((score, cand))

    if not scored:
        # Plural-stem fallback: e.g. "firewrks" -> "firework" -> "fireworks"
        if len(w_search) >= 5 and w_search.endswith("s") and not w_search.endswith("ss"):
            stem_fixed, stem_changed = fix_word_spelling(w_search[:-1], extra_known=extra_known)
            if stem_changed and stem_fixed:
                if stem_fixed.endswith(("s", "x", "z", "ch", "sh")):
                    return stem_fixed + "es", True
                if stem_fixed.endswith("y") and len(stem_fixed) >= 2 and stem_fixed[-2] not in "aeiou":
                    return stem_fixed[:-1] + "ies", True
                return stem_fixed + "s", True
        return w, False

    scored.sort(key=lambda item: (-item[0], item[1]))
    best_score, best_cand = scored[0]

    # Ambiguity guard for very short (4-5 letter) words: if two Tier-1 candidates
    # are nearly tied (e.g., "coke" vs "cake" if one weren't known), don't blindly guess
    if lw <= 5 and len(scored) >= 2:
        second_score, _ = scored[1]
        if (best_score - second_score) < 0.025:
            return w, False

    return best_cand, True


def fix_answer_spelling(raw_answer: str, extra_known: Optional[Set[str]] = None) -> Dict:
    """Fix spelling for a Think Alike entry (single or multi-word).

    Returns:
      {
        "raw": original trimmed string,
        "fixed": cleaned/spell-fixed display string (uppercase),
        "normalized": normalized lowercase string after spell-fix,
        "matchKey": canonical grouping key (US spelling, no spaces/articles, singularized),
        "compact": space-stripped lowercase fixed string,
        "spellCorrected": True if an actual misspelling was corrected,
        "isKnown": True if every token is a known valid English word,
      }
    """
    _INDEX.ensure_built()
    raw = re.sub(r"\s+", " ", str(raw_answer or "").strip())
    if not raw:
        return {
            "raw": "",
            "fixed": "",
            "normalized": "",
            "matchKey": "",
            "compact": "",
            "spellCorrected": False,
            "isKnown": False,
        }

    folded = _strip_accents(raw).lower().strip()
    cleaned = re.sub(r"[\'\"`’‘.,!?;:()\-_/\\]+", " ", folded)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return {
            "raw": raw,
            "fixed": raw.upper(),
            "normalized": "",
            "matchKey": "",
            "compact": "",
            "spellCorrected": False,
            "isKnown": False,
        }

    # Check whole-phrase misspelling first (e.g. "icecreem" -> "ice cream")
    if cleaned in COMMON_MISSPELLINGS:
        fixed_norm = COMMON_MISSPELLINGS[cleaned]
        spell_corrected = True
    else:
        tokens = cleaned.split()
        # If multi-word compact form is a known single word (e.g., "birth day" -> "birthday"),
        # keep the user's spacing in fixed unless a token is misspelled, and match via compact key.
        fixed_tokens: List[str] = []
        any_fixed = False
        for tok in tokens:
            f_tok, changed = fix_word_spelling(tok, extra_known=extra_known)
            fixed_tokens.append(f_tok)
            if changed:
                any_fixed = True
        fixed_norm = " ".join(fixed_tokens)
        spell_corrected = any_fixed

        # If a single-word compound wasn't known (e.g. "icecreem"), check compact misspelling
        if not spell_corrected and len(tokens) == 1:
            compact_single = tokens[0]
            if compact_single in COMMON_MISSPELLINGS:
                fixed_norm = COMMON_MISSPELLINGS[compact_single]
                spell_corrected = True

    fixed_tokens = fixed_norm.split()
    all_known = bool(fixed_tokens) and all(
        _INDEX.is_known_word(t, extra_known=extra_known) or t.isdigit() for t in fixed_tokens
    )
    # Also check if joined compound is known (e.g. "icecream" or "birthday")
    compact = fixed_norm.replace(" ", "")
    if not all_known and _INDEX.is_known_word(compact, extra_known=extra_known):
        all_known = True

    # Build canonical grouping key:
    # 1. Strip leading articles ("the moon" -> "moon")
    # 2. Canonicalize US/UK spelling per token ("colour" -> "color")
    # 3. Singularize the final token ("cookies" -> "cookie", "ice creams" -> "ice cream")
    # 4. Compact spaces ("ice cream" == "icecream", "birth day" == "birthday")
    no_art = _strip_leading_article(fixed_norm)
    key_tokens = [_canonical_uk_to_us(t) for t in no_art.split()]
    if key_tokens:
        key_tokens[-1] = _canonical_singular(key_tokens[-1])
    match_key = "".join(key_tokens)
    if not match_key:
        match_key = compact

    return {
        "raw": raw,
        "fixed": fixed_norm.upper(),
        "normalized": fixed_norm,
        "matchKey": match_key,
        "compact": compact,
        "spellCorrected": spell_corrected,
        "isKnown": all_known,
    }


def are_oov_spelling_matches(key_a: str, key_b: str, known_a: bool, known_b: bool) -> bool:
    """Return True if two distinct normalized keys should auto-merge as spelling variants/typos.

    GOLDEN GUARD: If both answers are distinct known valid English words (e.g.
    HOUSE vs MOUSE, NIGHT vs LIGHT, CREAM vs DREAM, SMILE vs SLIME), NEVER merge.
    """
    a = re.sub(r"[^a-z0-9]", "", str(key_a or "").lower())
    b = re.sub(r"[^a-z0-9]", "", str(key_b or "").lower())
    if not a or not b:
        return False
    if a == b:
        return True
    if known_a and known_b:
        return False

    # Collapse 3+ repeated letters before comparing (e.g. "pikachuuu" vs "pikachu")
    a_c = _collapse_triple_to_single(a)
    b_c = _collapse_triple_to_single(b)
    if a_c == b_c:
        return True

    max_len = max(len(a), len(b))
    min_len = min(len(a), len(b))
    if min_len < 4:
        return False

    dist = _damerau_levenshtein(a, b)
    char_sim = 1.0 - (dist / max_len)
    pa, pb = _phonetic_key(a), _phonetic_key(b)
    phon_dist = _damerau_levenshtein(pa, pb) if (pa and pb) else 99
    exact_phon = bool(pa and pb and pa == pb and len(pa) >= 2)
    same_start = (a[0] == b[0]) or bool(pa and pb and pa[0] == pb[0])
    is_trans = _is_adjacent_transposition(a, b)
    is_dbl = _is_double_letter_edit(a, b)

    if max_len <= 5:
        return dist == 1 and char_sim >= 0.75 and (same_start or is_trans or is_dbl or exact_phon)
    if max_len <= 8:
        return (
            (dist == 1 and char_sim >= 0.80 and (same_start or is_trans or is_dbl or exact_phon))
            or (dist <= 2 and (exact_phon or phon_dist <= 1) and char_sim >= 0.71 and same_start)
        )
    return (
        (dist <= 2 and char_sim >= 0.75)
        or (dist <= 3 and (exact_phon or phon_dist <= 1) and char_sim >= 0.68 and same_start)
    )
