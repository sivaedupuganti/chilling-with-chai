"""Kid-safe prompt bank for Quick Bluff (92 prompts across 4 themed packs).

Zero external dependencies — pure Python data and lookup helpers.
"""

from typing import Dict, List, Optional

QUICK_BLUFF_PACKS: List[Dict] = [
    {
        "id": "classic",
        "name": "Classic All-Ages",
        "icon": "🎭",
        "prompts": [
            {"id": "qb-1", "text": "The worst possible name for a pet goldfish."},
            {"id": "qb-2", "text": "A rejected flavor of ice cream that should never exist."},
            {"id": "qb-3", "text": "What your Wi-Fi router is secretly thinking about you."},
            {"id": "qb-4", "text": "The title of a very boring superhero movie."},
            {"id": "qb-5", "text": "A terrible thing to hear a pilot say over the intercom."},
            {"id": "qb-6", "text": "The real reason dinosaurs went extinct."},
            {"id": "qb-7", "text": "An honest slogan for Monday mornings."},
            {"id": "qb-8", "text": "The most useless superpower at a grocery store."},
            {"id": "qb-9", "text": "What aliens would definitely put in a Yelp review of Earth."},
            {"id": "qb-10", "text": "A suspiciously specific fortune cookie message."},
            {"id": "qb-11", "text": "The worst gift to bring to a housewarming party."},
            {"id": "qb-12", "text": "A new Olympic sport everyone in this room could medal in."},
            {"id": "qb-13", "text": "What the missing left sock is actually doing right now."},
            {"id": "qb-14", "text": "A polite way to say your friend's cooking is... adventurous."},
            {"id": "qb-15", "text": "The secret diary entry of a very tired alarm clock."},
            {"id": "qb-16", "text": "A restaurant rule that would immediately confuse everyone."},
            {"id": "qb-17", "text": "The worst slogan for a dentist's office."},
            {"id": "qb-18", "text": "What your phone's autocorrect is actually trying to achieve."},
            {"id": "qb-19", "text": "A terrible excuse for being late to your own birthday party."},
            {"id": "qb-20", "text": "The real reason cats knock things off tables."},
            {"id": "qb-21", "text": "An uninspiring title for a motivational self-help book."},
            {"id": "qb-22", "text": "The worst feature to add to a smart refrigerator."},
            {"id": "qb-23", "text": "What elevator music is secretly trying to hypnotize you into doing."},
            {"id": "qb-24", "text": "A museum exhibit nobody would pay to see."},
            {"id": "qb-25", "text": "The most dramatic thing to happen in a completely quiet library."},
            {"id": "qb-26", "text": "What dogs are really debating when they bark at nothing."},
            {"id": "qb-27", "text": "A rejected name for a luxury scented candle."},
            {"id": "qb-28", "text": "The one rule you would invent if you were mayor for a day."},
            {"id": "qb-29", "text": "A weird thing to clap for after it happens."},
            {"id": "qb-30", "text": "The honest warning label that should be printed on glitter."},
        ],
    },
    {
        "id": "holiday",
        "name": "Holiday & Winter",
        "icon": "🎄",
        "prompts": [
            {"id": "qb-h1", "text": "The most suspicious New Year's resolution nobody will keep past January 3rd."},
            {"id": "qb-h2", "text": "What Santa's reindeer gossip about when the sleigh is parked."},
            {"id": "qb-h3", "text": "A terrible replacement for a Thanksgiving turkey centerpiece."},
            {"id": "qb-h4", "text": "The worst prize to find inside a holiday cracker."},
            {"id": "qb-h5", "text": "What a snowman says during the first warm day of spring."},
            {"id": "qb-h6", "text": "The real reason fruitcake gets passed around every single year."},
            {"id": "qb-h7", "text": "A Super Bowl halftime show idea that would definitely get rejected."},
            {"id": "qb-h8", "text": "The most disappointing thing to get in your trick-or-treat bag."},
            {"id": "qb-h9", "text": "An overly dramatic name for an ugly holiday sweater."},
            {"id": "qb-h10", "text": "What the Elf on the Shelf does when the cameras are off."},
            {"id": "qb-h11", "text": "The secret strategy for surviving a crowded holiday airport."},
            {"id": "qb-h12", "text": "A weird tradition your family should start this winter."},
            {"id": "qb-h13", "text": "The worst song to play on repeat during a snow day."},
            {"id": "qb-h14", "text": "What the Christmas tree is thinking while getting decorated."},
            {"id": "qb-h15", "text": "A rejected flavor of hot cocoa for cozy winter nights."},
            {"id": "qb-h16", "text": "The most chaotic thing to say right before the New Year's countdown."},
            {"id": "qb-h17", "text": "A Valentine's Day card message written by a robot."},
            {"id": "qb-h18", "text": "The real reason summer barbecues always start two hours late."},
            {"id": "qb-h19", "text": "What the groundhog is actually checking for on Groundhog Day."},
            {"id": "qb-h20", "text": "The one holiday dish you would secretly replace with pizza."},
        ],
    },
    {
        "id": "kids",
        "name": "Kids Mode (6-12)",
        "icon": "🧸",
        "prompts": [
            {"id": "qb-k1", "text": "The silliest name for a pet dragon who is afraid of spiders."},
            {"id": "qb-k2", "text": "What your backpack would complain about if it could talk."},
            {"id": "qb-k3", "text": "A cafeteria lunch invention that sounds tasty but is totally weird."},
            {"id": "qb-k4", "text": "The funniest superpower a classroom hamster could have."},
            {"id": "qb-k5", "text": "If trees could text each other, what would they say in a storm?"},
            {"id": "qb-k6", "text": "The secret rule inside the ultimate backyard treehouse."},
            {"id": "qb-k7", "text": "What a T-Rex complains about most at a pizza party."},
            {"id": "qb-k8", "text": "A ridiculous excuse for why your homework disappeared."},
            {"id": "qb-k9", "text": "The coolest gadget a kid spy would hide inside a lunchbox."},
            {"id": "qb-k10", "text": "What toys really do the second you leave your bedroom."},
            {"id": "qb-k11", "text": "A brand-new subject every school should teach on Fridays."},
            {"id": "qb-k12", "text": "The worst animal to ride to soccer practice."},
            {"id": "qb-k13", "text": "What penguins do for fun when nobody is watching."},
            {"id": "qb-k14", "text": "A silly name for a band made up of three talking frogs."},
            {"id": "qb-k15", "text": "The best thing to build out of 1,000 couch cushions."},
            {"id": "qb-k16", "text": "What clouds look like when they are having a bad hair day."},
            {"id": "qb-k17", "text": "A magical flavor of toothpaste that kids would actually cheer for."},
            {"id": "qb-k18", "text": "The first law you would pass if you became Principal of the World."},
            {"id": "qb-k19", "text": "What a squirrel is really planning for next autumn."},
            {"id": "qb-k20", "text": "The funniest job a robot could accidentally do wrong."},
        ],
    },
    {
        "id": "desi",
        "name": "Desi & Bollywood",
        "icon": "🪔",
        "prompts": [
            {"id": "qb-d1", "text": "The most dramatic slow-motion Bollywood entrance for buying milk."},
            {"id": "qb-d2", "text": "What every Desi auntie secretly checks first at a wedding."},
            {"id": "qb-d3", "text": "A suspiciously polite excuse to grab the very last samosa."},
            {"id": "qb-d4", "text": "The real reason Indian Standard Time runs 45 minutes behind."},
            {"id": "qb-d5", "text": "What the pressure cooker whistle is actually yelling at the family."},
            {"id": "qb-d6", "text": "The funniest caption for a family WhatsApp good morning image."},
            {"id": "qb-d7", "text": "A rejected Diwali sweet flavor nobody asked for."},
            {"id": "qb-d8", "text": "What the neighborhood uncle says right after India loses a cricket wicket."},
            {"id": "qb-d9", "text": "The ultimate survival rule for a 6-hour Desi family road trip."},
            {"id": "qb-d10", "text": "A Sankranti/Pongal kite flying strategy that always backfires."},
            {"id": "qb-d11", "text": "What happens when someone says 'I am only putting a little spice.'"},
            {"id": "qb-d12", "text": "The most useless thing found inside the cookie tin in the kitchen."},
            {"id": "qb-d13", "text": "A Bollywood plot twist that would solve everything in five minutes."},
            {"id": "qb-d14", "text": "The exact moment a friendly Holi color fight goes too far."},
            {"id": "qb-d15", "text": "What chai is really thinking when someone forgets it and reheats it."},
            {"id": "qb-d16", "text": "The worst advice an overconfident relative gives about life."},
            {"id": "qb-d17", "text": "A guaranteed way to start a 30-minute debate about biryani."},
            {"id": "qb-d18", "text": "What the family dog gets fed secretly under the dinner table."},
            {"id": "qb-d19", "text": "The funniest thing written on the back of a highway truck."},
            {"id": "qb-d20", "text": "A totally believable reason why the group photo took 17 tries."},
            {"id": "qb-d21", "text": "What every Indian mom says when you can't find something right in front of you."},
            {"id": "qb-d22", "text": "The secret Olympic event that happens at every Desi buffet line."},
        ],
    },
]

QUICK_BLUFF_PROMPTS: List[Dict] = [
    {
        "id": prompt["id"],
        "text": prompt["text"],
        "pack": pack["id"],
    }
    for pack in QUICK_BLUFF_PACKS
    for prompt in pack["prompts"]
]


def get_quick_bluff_packs() -> List[Dict]:
    """Return summary metadata for all Quick Bluff theme packs."""
    return [
        {
            "id": pack["id"],
            "name": pack["name"],
            "icon": pack["icon"],
            "count": len(pack["prompts"]),
        }
        for pack in QUICK_BLUFF_PACKS
    ]


def get_quick_bluff_prompts(pack: Optional[str] = None) -> List[Dict]:
    """Return Quick Bluff prompts, optionally filtered by theme pack id.

    Passing ``None``, ``""``, ``"all"``, or an unknown pack id returns all prompts.
    """
    target = (pack or "").strip().lower()
    if not target or target == "all":
        return [dict(p) for p in QUICK_BLUFF_PROMPTS]
    filtered = [dict(p) for p in QUICK_BLUFF_PROMPTS if p["pack"] == target]
    return filtered if filtered else [dict(p) for p in QUICK_BLUFF_PROMPTS]
