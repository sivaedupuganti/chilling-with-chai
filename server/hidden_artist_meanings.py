"""Other words Hidden Artist accepts for a card, worked out ahead of time so no model runs during a game.

One card per line: "card: meaning|meaning". A meaning is a word someone would fairly use for that drawing.
Related but different things stay out ("dog" never counts for Cat). Where a meaning is also another card's
name, the pair must be listed in CARD_NAMES_ALLOWED in the tests, so that it is always a deliberate choice.
"""

_LINES = """\
leaf: leaves
panda: panda bear
violin: fiddle
saxophone: sax
accordion: squeezebox
acorn: oak nut
action camera: gopro|action cam
airport: aerodrome|airfield
ambulance: hospital van
anchor: ship anchor|boat anchor
anchor chain: ship chain
applauding: applause|clapping|clap|claps|clapping hands
arcade: video arcade|game arcade
arrow: dart arrow
autograph: signature|signing
avalanche: snow slide|snowslide
backstage pass: vip pass|access pass
bagpipes: bagpipe|pipes
baking: bake
balance beam: gymnastics beam|beam
balancing: balance
ball: sports ball
bangle: bangles|bracelet|gaju
banyan tree: banyan|marri chettu
bat: flying fox
battery: cell
beach: seaside|seashore|sea shore
bed: cot|crib|mattress
bedtime story: story time|storytime|reading a story
birthday cake: cake
biryani pot: biryani|biryani handi|handi
black hole: blackhole
blender: mixer|mixie
blushing: blush
boardwalk: promenade|wooden walkway
boat: ship
bonfire: campfire|camp fire|fire
book: novel
bow: bow and arrow
bowing: bow down|taking a bow
bowling alley: bowling lane
broom: broomstick
brush: paintbrush|paint brush|hairbrush|hair brush
bubble wand: bubble blower
bunny ears: rabbit ears
buoy: life buoy
bush: shrub
camouflage: camo
campfire: bonfire|fire
camping: camp
candle: wax candle
candy cane: peppermint stick
canyon: gorge|ravine
cape: cloak
carol singers: carolers|carols|carol singing|choir
cassette tape: cassette|audio tape|tape
cat: kitten|kitty|pussycat
cave: cavern
chair: seat
chai cup: cup
chalk rangoli: rangoli|kolam|muggu
claw machine: crane game|claw game|toy crane
clay pot: earthen pot|matka|kunda
cliff: precipice
comic book: comic|comics
constellation: star pattern
coconut tree: palm tree
coral island: atoll
cornucopia: horn of plenty
cozy attic: attic|loft
crayon box: crayons|color pencils
cricket bat: bat
crib: bed|baby bed
crown: tiara
cuckoo clock: clock
cup: mug|teacup|tea cup
daydreaming: daydream|dreaming
desert island: deserted island
detour: diversion
dholak: dhol|dholki
drawbridge: draw bridge
driftwood: drift wood
drum: drums
drum kit: drums|drum set|drumset
duck: duckling
echo: echoing
electricity: electric current|current|power
farm field: farm|field|paddy field
festival drum: dhol|drum
film reel: reel|movie reel
finger painting: hand painting
finish line: finishing line
fire: flame|flames
fire escape: emergency stairs|fire exit
fireplace: hearth|chimney fire
fishing: angling
flag: banner
flower basket: basket of flowers
flying carpet: magic carpet
folding laundry: folding clothes
footprint: foot mark|footmark
gardening: gardener
gift bow: ribbon|bow
goat: billy goat
gold star: star
grandfather clock: pendulum clock|clock
greenhouse: glasshouse
green screen: chroma key
handshake: shaking hands
handstand: hand stand
harvest sheaf: sheaf|wheat bundle|hay bundle
hat: cap
heart: love
hibernation: hibernating|hibernate
holiday sweater: sweater|christmas sweater|jumper
hospital: clinic
hula hoop: hoop
iceberg: ice berg
idli: idly
igloo: snow house|ice house
ironing: iron|pressing clothes
island: isle
jalebi: jilebi
juggling: juggler|juggle
kaleidoscope: kaleidescope
karaoke night: karaoke|singing
kite spool: spool|manja|thread roll
kite string: string|manja
kite tail: tail
knitting: knit
kurta: kurti
lantern festival: sky lanterns|lanterns
lazy river: water ride
lemonade stand: lemonade stall|juice stall
lighthouse beam: lighthouse|beacon
limbo: limbo dance
log: timber|wood
lotus: water lily
lunchbox: lunch box|tiffin box|tiffin
magic lamp: genie lamp|aladdin lamp
magic wand: wand
magnetism: magnetic field|magnet
makar sankranti: sankranti|pongal
mango lassi: lassi
marigold garland: garland|marigold|flower garland|dandalu
medal: medallion
megaphone: loudspeaker|loud speaker
mermaid: mermaids
message bottle: message in a bottle|bottle message
migration: migrating birds|migrating
mirror: looking glass
monsoon puddle: puddle
morning sun: sunrise|sun rise
mountain: mountains|mount
murphy bed: wall bed|folding bed|bed
music box: musical box
musical chairs: chair game
neon sign: neon light
new year countdown: countdown|new year
ornament: bauble|christmas ball|decoration
oscar trophy: oscar|trophy|award
painting: paint|picture|drawing
paper boat: boat
parade float: float
party balloon: balloon
peacock feather: feather
pillow fort: blanket fort
pine tree: pine|christmas tree|fir
palm tree: coconut tree
paper airplane: airplane|plane
pinwheel: paper windmill
pixel heart: heart
planting: plantation|planting a tree
plate: dish
plot twist: twist
podcast mic: mic|microphone|mike
popcorn bucket: popcorn
popcorn maker: popcorn machine
praying mantis: mantis
pyramid: pyramids
radar dish: radar|satellite dish|dish antenna|antenna
red carpet: carpet
redwood: sequoia
reflection: mirror image
revolving door: rotating door
river: stream
rock climbing: climbing|mountain climbing
rollerblading: roller skating|rollerskating|skating|inline skating
rooftop: roof|terrace
rooftop garden: terrace garden|roof garden
safety net: net
safety pin: pin
sand dune: dune|sand hill
saturn: ringed planet
savanna: savannah|grassland
saw: hand saw|handsaw
school bus: bus
science lab: laboratory|lab
secret tunnel: tunnel
sesame ball: sesame laddu|til laddu|nuvvula laddu
sewing: stitching|tailoring
ship: boat
shadow: silhouette
shield: armor shield
shivering: shiver|feeling cold
shortcut: short cut
show and tell: show n tell
skateboarding: skateboard|skating
ski lift: cable car|chairlift|chair lift|ropeway
skiing: ski
skydiving: sky diving
slide: playground slide
slime jar: slime
slipping: slip|slipped|falling
sneezing: sneeze
snoring: snore
snorkeling: snorkelling|snorkel
snow fort: igloo wall|snow castle
snow globe: snow ball globe
snow shovel: shovel
snowboarding: snowboard
snowman hat: hat
sound wave: sound|audio wave
sparkler: phuljhari
speech bubble: speech balloon|chat bubble
speed bump: speed breaker|hump|speed hump
spotlight stage: spotlight|stage
stage curtain: curtain|curtains
star: stars
stethoscope: stethescope
sticker star: star sticker|sticker|star
stocking: christmas stocking|sock
string lights: fairy lights|christmas lights|decorative lights|lights
stunt ramp: ramp
sun: sunshine
surfing: surf|surfer
sweating: sweat|sweaty
sweet pongal: pongal|chakkara pongali
swamp: marsh
tambourine: tamborine|daf
tangled strings: tangled wires|knots|tangle
telescope: spyglass
ticket: pass
tiffin box: tiffin|lunch box|lunchbox
time machine: time travel
tip toeing: tiptoe|tiptoeing|sneaking
toy train: train
tractor: farm tractor
traffic jam: traffic
train: railway|locomotive
treasure hunt: treasure search
treasure map: map
trophy: cup trophy|award
tumbleweed: tumble weed
turkey dinner: turkey|roast turkey
turmeric pot: pasupu|turmeric
underground cave: cave|cavern
vending machine: snack machine|drink machine
village courtyard: courtyard
volcano: volcanic eruption|eruption
walking dog: dog walking|walking a dog|walking the dog
water park: aqua park|waterpark
watering: watering plants|watering the plants
wheel: tyre|tire
whistling: whistle
wickets: wicket|stumps
willow tree: willow|weeping willow
wind gust: wind|breeze|windy
wind turbine: windmill
winking: wink
wreath: christmas wreath
yawning: yawn
zebra: zebras
"""

CARD_MEANINGS = {
    card: tuple(meanings.split("|"))
    for card, meanings in (line.split(": ", 1) for line in _LINES.splitlines())
}

# Common real words that are one letter from a card word or a meaning. They are a different word, not a typo.
REAL_WORDS_NOT_SLIPS = frozenset("""
abby able aboard acne actin acton adrift affect afield afloat aide aint airy alas alight alloy aloud amid amir
amor andi anew ante anti arden arid arise arty ashore atrophy audi avid babble baggy banda bard barr barrow
bathe bawling bebe becket been beep bello benny berger bland bled blight blunder boast boko bona bondage bong
bonn bono boon boos borne bosom bots bouts bowel brag brash brat breach bred bree breed brice bridget brock
brom brow bruh bucs bumpy bums buttery cain caine came camo canon cant capt carb carlo caro carole carr carte
cary cass caste chan chet chino choral chump cindy classy clot cock colo cont conte cooke cora corny corral
coven cowell crap crock cunt curt cusp czar dogg domingo dont doug dreamt driven duane dunne duress ebook elon
emigration ennis esports ester ewing facet faction faire fairfield fishy flak footy forte foxx foxy fran frick
galley garde gardiner gardner gould grassy greene greta gripe gusto handy hanna hari harmonic harrow hart hast
hath hearst hess hilly holt hone horne horny hoyt icloud jens jody kant kurt lama landry lange leafy leigh
lien limo mage mana mani mann manu mari marian marr medial melo mich mick miley milly mobil muse nigh oily
ouch owing ozil paine parity peed pell photon plat puig rabbi rape realty redo reid ringo risen rivera robo
romo saloon sana santo sata scot sean secs sect seer sent sept sera shadowy shaw shay shea shit shorty slade
sludge snuck sped stan starr stature statute stinky storey sugary sung sunk thea thee theo ther toby tory tran
trope tsar tully tung turk wally watery writ
""".split())
