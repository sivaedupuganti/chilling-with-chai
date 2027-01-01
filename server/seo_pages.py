"""Zero-dependency server-rendered SEO landing pages for games and holiday/occasion hubs.

Serves crawlable semantic HTML (H1, meta tags, Open Graph, Twitter Cards, FAQPage +
VideoGame/CollectionPage JSON-LD, rules, FAQs, footer cross-links, and an above-the-fold
"Start Free Room Now" CTA) for `/games/<slug>` and occasion hub routes without requiring
client-side JavaScript execution.
"""

from __future__ import annotations

import html
import json
from typing import Any, Dict, List, Optional, Tuple

from server.store import CODE_RUSH_TAGLINE, SAME_ANSWER_TAGLINE, SAME_ANSWER_TITLE


DEFAULT_ORIGIN = "https://chillinwithchai.fun"
DEFAULT_OG_IMAGE_PATH = "/og-card.png?v=3"


def _safe_json_ld(payload: Dict[str, Any]) -> str:
    """Serialize JSON-LD safely for embedding inside a <script> tag."""
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def _esc(value: Any) -> str:
    return html.escape(str(value or ""), quote=True)


GAME_LANDING_PAGES: Dict[str, Dict[str, Any]] = {
    "great-minds": {
        "slug": "great-minds",
        "gameId": "great-minds",
        "icon": "🧠",
        "title": SAME_ANSWER_TITLE,
        "seoTitle": "Play Think Alike Online Free — Family Word Matching Party Game | Chilling with Chai",
        "description": (
            "Play Think Alike free in your browser on phones and TV. Fill in the blank at the same "
            "time and try to match as many friends as you can. Up to 40 players, no downloads."
        ),
        "tagline": SAME_ANSWER_TAGLINE,
        "players": "2–40 players",
        "duration": "10–15 min",
        "genre": "Word matching party game",
        "badge": "Best for Big Groups",
        "accent": "#d97706",
        "highlights": [
            "Every player answers on their own phone while a TV or host screen displays the reveal.",
            "Smart typo and spelling normalization pairs near-misses cleanly without merging distinct words.",
            "Zero accounts, zero app installs — share a 4-letter room code and start in seconds.",
        ],
        "rules": [
            "Open a free room and share the room code or QR link with your group.",
            "Each round shows a fill-in-the-blank prompt like \"___ PIE\" or \"MORNING ___.\"",
            "Players privately type one answer on their phone before the host reveals everyone's picks.",
            "Earn 1 point for each other player who matches your answer.",
            "The host can merge clever equivalents or split mistaken groups before locking round scores.",
        ],
        "faqs": [
            {
                "q": "How many people can play Think Alike online?",
                "a": "Think Alike supports up to 40 players in a single free browser room (with a hard cap of 50), making it ideal for living rooms, family reunions, and holiday parties.",
            },
            {
                "q": "Do players need to download an app or create an account?",
                "a": "No. Everyone simply opens the room link in their phone browser and enters a display name — no installs, logins, or subscriptions required.",
            },
            {
                "q": "How does scoring work in Think Alike?",
                "a": "You earn 1 point for every other player who writes the same answer. If three players match, each earns 2. A solo answer earns 0.",
            },
            {
                "q": "Can the host group answers that mean the same thing?",
                "a": "Yes. On the reveal screen the host taps two answers to merge them, for example TV and Television, or splits a player off a group. Points follow the host's groups and count only after the host taps Award Points.",
            },
        ],
        "occasions": ["holiday-party-games", "family-game-night", "indian-family-party-games"],
    },
    "code-rush": {
        "slug": "code-rush",
        "gameId": "english-codenames",
        "icon": "🕵️",
        "title": "Code Rush",
        "seoTitle": "Play Code Rush Online Free with TV & Phones | Chilling with Chai",
        "description": (
            "Play Code Rush free online with separate Spymaster and Operative views on phones "
            "plus a shared TV board. 1,000+ words, zero downloads, up to 40 players."
        ),
        "tagline": CODE_RUSH_TAGLINE,
        "players": "4–40 players",
        "duration": "15–25 min",
        "genre": "Team word association game",
        "badge": "TV + Phones Favorite",
        "accent": "#0284c7",
        "highlights": [
            "Dedicated Spymaster view shows the secret 25-card color key privately on one phone while Operatives and the TV only see unrevealed words.",
            "Includes 1,000+ curated English words with fresh non-overlapping boards every round.",
            "Built-in clue hints (up to 2 per game) never point at the assassin card.",
        ],
        "rules": [
            "Create a free room, split into Red and Blue teams, and pick one Spymaster per team.",
            "Put the host view on a shared TV or laptop so everyone can see the 5×5 word grid.",
            "The Spymaster gives a one-word clue and a number linking their team's secret cards.",
            "Operatives tap cards on their phones to guess — find all your team's words before the other team while avoiding the Assassin.",
        ],
        "faqs": [
            {
                "q": "Can we play Code Rush on a TV with phones as controllers?",
                "a": "Yes. Open the host board on your TV or laptop and let Spymasters view the secret color key privately on their phones while Operatives guess from theirs.",
            },
            {
                "q": "Are unrevealed card colors hidden from Operatives and the TV?",
                "a": "Yes. Card roles are strictly scoped on the server so only the Spymasters ever receive the secret color key.",
            },
            {
                "q": "How many players can join Code Rush?",
                "a": "You can play with 4 to 40 players split across Red and Blue teams, all for free in your browser.",
            },
        ],
        "occasions": ["holiday-party-games", "family-game-night"],
    },
    "telugu-code-rush": {
        "slug": "telugu-code-rush",
        "gameId": "telugu-codenames",
        "icon": "🪷",
        "title": "Telugu Code Rush",
        "seoTitle": "Play Telugu Code Rush Online Free — Telugu Party Game for Family | Chilling with Chai",
        "description": (
            "Play Telugu Code Rush free online with family and friends! Bilingual Telugu script + "
            "transliteration cards, private Spymaster phone views, TV board, and up to 40 players."
        ),
        "tagline": CODE_RUSH_TAGLINE,
        "players": "4–40 players",
        "duration": "15–25 min",
        "genre": "Telugu team word game",
        "badge": "Family Hit",
        "accent": "#0d9488",
        "highlights": [
            "Every card displays Telugu script so grandparents, parents, and kids can all play together comfortably.",
            "Server-enforced Spymaster privacy ensures Operatives and the TV never see secret card colors.",
            "Built-in clue helper never targets the assassin word.",
        ],
        "rules": [
            "Start a free room and divide the family into Red and Blue teams.",
            "Assign one Spymaster per team — only Spymasters see the secret color map on their phone.",
            "Give a single-word clue and a count connecting your team's Telugu word cards.",
            "Guess your team's cards carefully, avoid the Assassin card, and uncover all your words first to win.",
        ],
        "faqs": [
            {
                "q": "Do all players need to read Telugu fluently?",
                "a": "Cards feature authentic Telugu script designed for Telugu-speaking families and friends to enjoy together, and teammates can collaborate out loud during each turn.",
            },
            {
                "q": "Is Telugu Code Rush free to play online?",
                "a": "Yes, completely free in any modern mobile or desktop browser with no sign-up or app download required.",
            },
            {
                "q": "How many players can join a Telugu Code Rush room?",
                "a": "Up to 40 players can join the same room and split into two teams.",
            },
        ],
        "occasions": ["indian-family-party-games", "family-game-night", "holiday-party-games"],
    },
    "shooting-stars": {
        "slug": "shooting-stars",
        "gameId": "starshot",
        "icon": "🚀",
        "title": "Shooting Stars",
        "seoTitle": "Play Shooting Stars Online Free — Rare Answer Category Party Game | Chilling with Chai",
        "description": (
            "Play Shooting Stars (Starshot) free online! Give a real answer to the category — the "
            "rarer your answer, the higher your rocket climbs (10 to 100 pts). No downloads, up to 40 players."
        ),
        "tagline": "Name a true answer to the prompt — the rarer it is, the higher your rocket shoots.",
        "players": "2–40 players",
        "duration": "10–15 min",
        "genre": "Category rarity party game",
        "badge": "High-Energy Reveal",
        "accent": "#7c3aed",
        "highlights": [
            "6 rarity altitude tiers from 10 points (common) up to 100 points (legendary deep cut).",
            "Obvious answers score safely; rare verified answers launch past the leaderboard.",
            "Host Judge override lets the room settle debated answers in real time.",
        ],
        "rules": [
            "Create a free room and share the room code with everyone.",
            "Read the category prompt (e.g., \"Name a country that starts with M\" or \"Name a classic movie villain\").",
            "Type one valid answer on your phone — obvious answers score lower, rarer real answers score higher.",
            "Watch the animated rocket launch reveal each player's altitude tier from 10 to 100 points (or 0 if scrubbed).",
            "The host can override any answer's tier if the family wants to reward or scrub a creative pick.",
        ],
        "faqs": [
            {
                "q": "How do you score points in Shooting Stars?",
                "a": "Each valid answer lands in one of 6 altitude tiers worth 10 to 100 points based on how rare it is. Invalid answers are scrubbed for 0 points.",
            },
            {
                "q": "Can the host overrule an answer?",
                "a": "Yes. The Host Judge has a one-tap override during the reveal phase to promote or scrub any player's answer.",
            },
            {
                "q": "Is Shooting Stars suitable for kids and adults?",
                "a": "Yes. It is family-friendly, fast-paced, and rewards both quick thinkers and trivia buffs.",
            },
        ],
        "occasions": ["holiday-party-games", "family-game-night", "indian-family-party-games"],
    },
    "melody-maestro": {
        "slug": "melody-maestro",
        "gameId": "melody-movie-maestro",
        "icon": "🎵",
        "title": "Melody & Movie Maestro",
        "seoTitle": "Play Bollywood & Movie Song Quiz Online Free — Melody Maestro | Chilling with Chai",
        "description": (
            "Play Melody & Movie Maestro free online! Host-played audio clips let everyone race to "
            "guess the movie or song on their phones. Perfect for family nights & Bollywood fans."
        ),
        "tagline": "Name that tune and movie fast — audio plays from the host TV while everyone buzzes in on phones.",
        "players": "2–40 players",
        "duration": "10–20 min",
        "genre": "Music & movie quiz game",
        "badge": "Audio Party Quiz",
        "accent": "#e11d48",
        "highlights": [
            "Audio streams exclusively to the Host/TV device so there is no chaotic echo across phones.",
            "Fast multiple-choice answers keep every generation engaged — from classics to modern hits.",
            "Zero downloads or music subscriptions needed to host a full room.",
        ],
        "rules": [
            "Open the room on a TV or laptop with speakers turned up — only the host device plays the audio.",
            "Everyone joins on their phone using the room code.",
            "Listen to the clip play and tap your guess before the timer runs out.",
            "Song titles and correct answers stay hidden until the host reveals the round results and awards points.",
        ],
        "faqs": [
            {
                "q": "Why does audio only play on the host screen?",
                "a": "Keeping audio strictly host-only prevents echoing across phones in the same room and creates a true game-show experience on your living-room TV.",
            },
            {
                "q": "Can we play Melody Maestro over Zoom or in person?",
                "a": "Yes! It works great in person on a TV or virtually by sharing the host tab with audio enabled.",
            },
            {
                "q": "How many players can join the music quiz?",
                "a": "Up to 40 players can guess simultaneously on their own phones for free.",
            },
        ],
        "occasions": ["indian-family-party-games", "holiday-party-games", "family-game-night"],
    },
    "trivia-showdown": {
        "slug": "trivia-showdown",
        "gameId": "trivia-showdown",
        "icon": "⚡",
        "title": "Trivia Showdown",
        "seoTitle": "Play Trivia Showdown Online Free — Solo Sprint & Team Blitz | Chilling with Chai",
        "description": (
            "Play free multiplayer trivia on phones and TV with Solo Sprint and rapid-fire Team Blitz "
            "modes. Up to 40 players, instant room codes, zero downloads."
        ),
        "tagline": "Fast-paced trivia built for crowds — play Solo Sprint or rapid-fire Team Blitz with a team Scribe.",
        "players": "2–40 players",
        "duration": "10–15 min",
        "genre": "Multiplayer trivia game",
        "badge": "Solo & Team Modes",
        "accent": "#2563eb",
        "highlights": [
            "Switch seamlessly between Solo Sprint (everyone for themselves) and Team Blitz (rapid-fire team rounds with a designated Scribe).",
            "Correct answers stay hidden server-side until reveal so nobody can peek.",
            "Designed for living rooms, classrooms, office socials, and holiday gatherings.",
        ],
        "rules": [
            "Start a free room and choose Solo Sprint or Team Blitz in the host settings.",
            "In Team Blitz, split into teams and assign one Scribe per team to lock in answers fast.",
            "Answer each trivia question on your phone before the clock expires.",
            "Reveal the leaderboard between rounds and crown the highest-scoring player or team.",
        ],
        "faqs": [
            {
                "q": "What is Team Blitz mode in Trivia Showdown?",
                "a": "Team Blitz splits players into teams with one designated Scribe per team. Rapid-fire questions rotate quickly so teams discuss aloud and submit fast.",
            },
            {
                "q": "How many people can play Trivia Showdown at once?",
                "a": "Up to 40 players can join one free browser room without downloading anything.",
            },
            {
                "q": "Can we play with mixed ages?",
                "a": "Yes. Team Blitz lets kids, parents, and grandparents collaborate on the same team.",
            },
        ],
        "occasions": ["holiday-party-games", "family-game-night"],
    },
    "flag-quest": {
        "slug": "flag-quest",
        "gameId": "flag-quest",
        "icon": "🌍",
        "title": "Flag Quest",
        "seoTitle": "Play Flag Quest Online Free — World Flags Multiplayer Quiz | Chilling with Chai",
        "description": (
            "Test your world geography in Flag Quest! Free multiplayer flag guessing quiz for phones "
            "and TV. Up to 40 players, instant rooms, no sign-ups."
        ),
        "tagline": "Spot the country from its flag before everyone else — quick, visual, and fun for all ages.",
        "players": "2–40 players",
        "duration": "10 min",
        "genre": "Geography & flag quiz",
        "badge": "Kid-Friendly",
        "accent": "#059669",
        "highlights": [
            "Crisp world flag rounds that work equally well on a big TV or small phone screen.",
            "Accessible to kids, students, travelers, and geography buffs alike.",
            "Supports Solo Sprint and team play with live leaderboards.",
        ],
        "rules": [
            "Open a free room and share the 4-letter code with your family or class.",
            "Each round displays a world flag with multiple-choice country options.",
            "Tap the right country on your phone before time runs out.",
            "Answers stay hidden until the host reveals the flag and updates the scoreboard.",
        ],
        "faqs": [
            {
                "q": "Is Flag Quest good for kids and family game nights?",
                "a": "Yes! It is visual, fast, educational, and easy for kids and adults to play on equal footing.",
            },
            {
                "q": "Do we need accounts or an app to play?",
                "a": "No. Simply open the room link on any browser and start guessing flags immediately.",
            },
            {
                "q": "How many players can join Flag Quest?",
                "a": "Up to 40 players can compete in the same free room.",
            },
        ],
        "occasions": ["family-game-night", "holiday-party-games"],
    },
    "quick-bluff": {
        "slug": "quick-bluff",
        "gameId": "quick-bluff",
        "icon": "🎭",
        "title": "Quick Bluff",
        "seoTitle": "Play Quick Bluff Online Free — Funny Prompt & Voting Party Game | Chilling with Chai",
        "description": (
            "Play Quick Bluff free online! Answer hilarious prompts anonymously, fool your friends "
            "during blind voting, and earn +2 points for every vote you receive."
        ),
        "tagline": "Write something clever, fool the room in anonymous voting, and win the biggest laughs.",
        "players": "3–40 players",
        "duration": "10–15 min",
        "genre": "Bluffing & prompt-vote party game",
        "badge": "Guaranteed Laughs",
        "accent": "#db2777",
        "highlights": [
            "True blind voting: author names and vote counts stay hidden on the server until reveal.",
            "Self-votes are automatically rejected so every point is earned honestly.",
            "Auto-advances as soon as all voters finish submitting.",
        ],
        "rules": [
            "Launch a free room and invite at least 3 players on their phones.",
            "Everyone privately writes their funniest or most convincing answer to the prompt.",
            "All answers appear anonymously on screen — vote for your favorite (you cannot vote for yourself).",
            "Earn +2 points for every vote your answer receives when the host reveals who wrote what.",
        ],
        "faqs": [
            {
                "q": "Can players see who wrote each answer while voting?",
                "a": "No. Author identities and vote tallies are strictly stripped on the server during voting so every round is genuinely anonymous.",
            },
            {
                "q": "Does Quick Bluff have holiday or kids prompts?",
                "a": "Yes. The host can pick a Holiday, Kids 6–12 or Desi Family theme in the lobby. Without a theme you play the all-ages classics, more than 80 prompts.",
            },
            {
                "q": "Can you vote for your own answer in Quick Bluff?",
                "a": "No, self-votes are rejected automatically.",
            },
            {
                "q": "How many players do you need for Quick Bluff?",
                "a": "Quick Bluff works with 3 to 40 players — the bigger the group, the funnier the reveals.",
            },
        ],
        "occasions": ["holiday-party-games", "family-game-night", "indian-family-party-games"],
    },
    "mind-dial": {
        "slug": "mind-dial",
        "gameId": "mind-dial",
        "icon": "🎯",
        "title": "Mind Dial",
        "seoTitle": "Play Mind Dial Online Free — Spectrum Guessing Party Game | Chilling with Chai",
        "description": (
            "Play Mind Dial free online! One player gives a clue for a secret spot between two "
            "opposites, everyone turns a dial on their phone, and the TV reveals who read their mind."
        ),
        "tagline": "One clue, two opposites, and a secret spot. How well do you know how your friends think?",
        "players": "2–40 players",
        "duration": "10–20 min",
        "genre": "Spectrum guessing party game",
        "badge": "Best for Debates",
        "accent": "#4f46e5",
        "highlights": [
            "A smooth dial on every phone, and a big reveal with everyone's pins on the TV.",
            "170 original kid-safe cards: Everyday, Kids 6–12, Holiday and Pop Culture.",
            "Play free-for-all, or split the room into two teams that can steal points.",
        ],
        "rules": [
            "Launch a free room on the TV and have everyone join on their own phones.",
            "The TV shows two opposites, such as Harmless and Dangerous. Only the clue giver sees the secret spot between them.",
            "The clue giver names something that belongs right at that spot, and the others turn their dials to it.",
            "Bullseye earns +4, close +3 and near +2. The clue giver earns the average of everyone's points.",
        ],
        "faqs": [
            {
                "q": "How do you play Mind Dial?",
                "a": "One player gives a clue for a secret spot between two opposites. Everyone else turns a dial on their phone to where they think the clue belongs. The closer you are, the more points you earn.",
            },
            {
                "q": "Can we play Mind Dial in teams?",
                "a": "Yes. Two teams take turns to give the clue. The dials of a team are averaged into one needle, and the other team steals a point if its needle is closer.",
            },
            {
                "q": "Is Mind Dial good for kids?",
                "a": "Yes. All cards are kid-safe, and the host can pick the Kids 6–12 theme in the lobby.",
            },
            {
                "q": "How many players do you need for Mind Dial?",
                "a": "Mind Dial works with 2 to 40 players, each on their own phone. Team play needs at least 4.",
            },
        ],
        "occasions": ["holiday-party-games", "family-game-night"],
    },
    "hidden-artist": {
        "slug": "hidden-artist",
        "gameId": "hidden-artist",
        "icon": "🎨",
        "title": "Hidden Artist",
        "seoTitle": "Play Hidden Artist Online Free — Draw & Guess Party Game | Chilling with Chai",
        "description": (
            "Play Hidden Artist free online! One player draws a secret word live on their phone "
            "while everyone guesses on theirs — with private Almost hints and up to 40 players."
        ),
        "tagline": "Brings the artist out in everyone.",
        "players": "3–40 players",
        "duration": "10–20 min",
        "genre": "Draw and guess party game",
        "badge": "All Ages",
        "accent": "#4f46e5",
        "highlights": [
            "Live finger drawing from phone to TV and every player's phone with zero lag.",
            "620+ original kid-safe words in easy and harder groups plus 5 theme packs.",
            "Private Almost hints when a guess is close, without spoiling it for the room.",
        ],
        "rules": [
            "Launch a free room and have 3 to 40 friends join on their own phones.",
            "Each round one Artist picks 1 of 3 secret words and draws it with simple colors and brushes.",
            "Everyone else types guesses on their phone. Close guesses get a private Almost hint.",
            "Faster guesses earn more points, and the Artist earns points as players solve it.",
        ],
        "faqs": [
            {
                "q": "How do you play Hidden Artist?",
                "a": "One player picks a secret word and draws it on their phone while everyone else races to guess. Close guesses show a private Almost hint, and faster right guesses earn more points.",
            },
            {
                "q": "Do we need a TV screen for Hidden Artist?",
                "a": "No. Hidden Artist shines on a shared TV, and every player also sees the live drawing on their own phone when no TV is used.",
            },
            {
                "q": "How many players can play Hidden Artist?",
                "a": "Hidden Artist works for 3 to 40 players, each on their own phone or tablet, with zero downloads or accounts.",
            },
            {
                "q": "Is Hidden Artist kid-friendly?",
                "a": "Yes. All 620+ classic words and themed packs are family-friendly, with Easy and Harder difficulty options in the lobby.",
            },
        ],
        "occasions": ["holiday-party-games", "family-game-night"],
    },
    "imposter-word": {
        "slug": "imposter-word",
        "gameId": "imposter-word",
        "icon": "🫆",
        "title": "Imposter Word",
        "seoTitle": "Play Imposter Word Online Free — Social Deduction Party Game | Chilling with Chai",
        "description": (
            "Play Imposter Word free online! Everyone gets the secret word except the Imposter. "
            "Give clever clues, spot the faker, and vote them out on your phones."
        ),
        "tagline": "One secret word, one sly Imposter — give sharp clues and expose the bluff before they guess it.",
        "players": "3–40 players",
        "duration": "10–15 min",
        "genre": "Social deduction word game",
        "badge": "New Classic",
        "accent": "#4f46e5",
        "highlights": [
            "Everyone secretly sees the word on their phone except the Imposter, who must blend in.",
            "Includes a dramatic last-chance guess so the Imposter can steal victory if caught.",
            "Works completely in the browser with no app downloads or sign-ups.",
        ],
        "rules": [
            "Create a free room and have 3+ players join on their own phones.",
            "Each round assigns one secret word to the crew and keeps the Imposter in the dark.",
            "Take turns giving a subtle clue — clear enough for allies, vague enough to confuse the Imposter.",
            "Vote on who the Imposter is; if caught, they get one last-chance guess at the secret word.",
        ],
        "faqs": [
            {
                "q": "How is the Imposter kept secret?",
                "a": "Each player's phone receives its own server-scoped view so the secret word is never leaked to the Imposter.",
            },
            {
                "q": "How many players can play Imposter Word?",
                "a": "Play with 3 to 40 players in one browser room with zero downloads.",
            },
            {
                "q": "Is Imposter Word free?",
                "a": "Yes, completely free with no accounts required.",
            },
        ],
        "occasions": ["holiday-party-games", "family-game-night", "indian-family-party-games"],
    },
    "most-likely-to": {
        "slug": "most-likely-to",
        "gameId": "most-likely-to",
        "icon": "🏆",
        "title": "Most Likely To",
        "seoTitle": "Play Most Likely To Online Free — Kind Family Voting Game | Chilling with Chai",
        "description": (
            "Play Most Likely To free online! Everyone secretly picks a friend for kind, kid-safe "
            "questions, the TV shows who the room chose, and players go home with funny titles."
        ),
        "tagline": "Kind questions about the people in the room, secret votes, and a funny title to take home.",
        "players": "3–40 players",
        "duration": "10–15 min",
        "genre": "Family voting party game",
        "badge": "Kind & Kid-Safe",
        "accent": "#e11d48",
        "highlights": [
            "Votes stay secret for good: the screens show totals, never who voted for whom.",
            "More than 170 original questions, with Holiday, Kids 6–12 and Desi Family themes.",
            "Everyone the room picks earns a friendly title, such as Snack Hero or Fort Architect.",
        ],
        "rules": [
            "Launch a free room on the TV and have at least 3 players join on their own phones.",
            "Read the question on the TV, then secretly pick the player it fits best.",
            "The TV shows the votes. Everyone who picked the most-voted player earns +1.",
            "After the last round, see the final scores and the titles each player won.",
        ],
        "faqs": [
            {
                "q": "Can anyone see who I voted for in Most Likely To?",
                "a": "No. The screens only show how many votes each player got. Your points stay on your own phone until the end, because they could give your vote away.",
            },
            {
                "q": "What happens when two players tie?",
                "a": "They share the title, and everyone who picked any of the tied players earns the point.",
            },
            {
                "q": "Is Most Likely To safe for kids?",
                "a": "Yes. The questions are about fun habits and talents, never about looks, money or relationships. The host can skip any question.",
            },
            {
                "q": "How many players do you need for Most Likely To?",
                "a": "Most Likely To works with 3 to 40 players, each on their own phone.",
            },
        ],
        "occasions": ["holiday-party-games", "family-game-night", "indian-family-party-games"],
    },
    "keep-one": {
        "slug": "keep-one",
        "gameId": "keep-one",
        "icon": "🃏",
        "title": "Keep One",
        "seoTitle": "Play Keep One Online Free — Lowest Unique Number Party Game | Chilling with Chai",
        "description": (
            "Play Keep One free online! Show two numbers, secretly keep one, and win with the lowest "
            "number nobody else kept. For 3 to 40 players on their phones."
        ),
        "tagline": "Show two numbers, keep one in secret. The lowest number nobody else kept wins.",
        "players": "3–40 players",
        "duration": "5–8 min",
        "genre": "Number bluffing party game",
        "badge": "Quick to learn",
        "accent": "#e11d48",
        "highlights": [
            "Learn it in 20 seconds: the lowest number nobody else kept wins the round.",
            "Everyone plays at once on their own phone, so big rooms stay fast.",
            "The TV shows which numbers canceled each other out.",
        ],
        "rules": [
            "Launch a free room on the TV and have at least 3 players join on their own phones.",
            "Secretly pick two different numbers. The TV then shows everyone's two.",
            "Secretly keep one of your two numbers.",
            "The lowest number that nobody else kept earns +1. The most points after the last round wins.",
        ],
        "faqs": [
            {
                "q": "What happens when two players keep the same number?",
                "a": "That number is canceled for both. If every kept number is canceled, nobody scores that round.",
            },
            {
                "q": "How many players do you need for Keep One?",
                "a": "Keep One works with 3 to 40 players, each on their own phone.",
            },
        ],
        "occasions": ["family-game-night"],
    },
}

RENAMED_GAME_SLUGS = {
    "english-codenames": "code-rush",
    "telugu-codenames": "telugu-code-rush",
}

GAME_SLUG_ALIASES: Dict[str, str] = {
    **RENAMED_GAME_SLUGS,
    "starshot": "shooting-stars",
    "melody-movie-maestro": "melody-maestro",
}

OCCASION_PAGES: Dict[str, Dict[str, Any]] = {
    "sankranti-games": {
        "path": "/sankranti-games",
        "icon": "🪁",
        "title": "Sankranti Games for Families",
        "seoTitle": "Free Sankranti Games for Families on Phones & TV | Chilling with Chai",
        "description": (
            "Host free Sankranti party games for 10 to 40 people. Play Think Alike, Quick Bluff, "
            "and Trivia Showdown with cards about kites, muggulu, festive foods, and more."
        ),
        "intro": (
            "Bring the whole family together for Sankranti. Match words, make each other laugh, "
            "or play a team quiz with cards about kites, colorful muggulu, and harvest traditions."
        ),
        "accent": "#92400e",
        "darkAccent": "#fbbf77",
        "themePack": "sankranti",
        "gameSlugs": ["great-minds", "quick-bluff", "trivia-showdown"],
        "tipsTitle": "How to Host for 10 to 40 People",
        "tips": [
            "Start a free room on a TV browser or connect a laptop to the TV. The Sankranti cards are already selected.",
            "Ask guests to scan the QR code on the shared screen with their own phones. They can also enter the room code in a browser.",
            "Play Think Alike for a quick warm-up, vote for funny answers in Quick Bluff, or split a big group into teams in Trivia Showdown’s Team Blitz mode.",
        ],
        "faqs": [
            {
                "q": "Do guests need to know Telugu?",
                "a": "No. The cards are in English, with clues for unfamiliar festival words. Kids and grown-ups can play together.",
            },
            {
                "q": "Can I pick the Sankranti cards in a room I already opened?",
                "a": "Yes. In the host lobby for Think Alike, Quick Bluff, or Trivia Showdown, choose Sankranti under Theme.",
            },
        ],
    },
    "holiday-party-games": {
        "path": "/holiday-party-games",
        "icon": "🎉",
        "title": "Free Holiday Party Games on Phones & TV",
        "seoTitle": "Free Holiday Party Games on Phones & TV (Up to 40 Players) | Chilling with Chai",
        "description": (
            "Play free party games on New Year’s Eve and other holidays. Draw and guess in "
            "Hidden Artist, or pick Holiday cards in Quick Bluff and Trivia Showdown."
        ),
        "intro": (
            "Get the group playing at your next holiday get-together. Try Hidden Artist, our newest "
            "draw-and-guess game, or choose Holiday under Theme in Quick Bluff or Trivia Showdown."
        ),
        "accent": "#d97706",
        "gameSlugs": [
            "hidden-artist",
            "quick-bluff",
            "trivia-showdown",
            "great-minds",
            "code-rush",
            "shooting-stars",
            "melody-maestro",
            "mind-dial",
            "most-likely-to",
            "imposter-word",
            "flag-quest",
        ],
        "tips": [
            "Open the host room on a living-room TV or laptop and let guests scan the QR code to join instantly.",
            "Mix team games (Code Rush, Team Blitz Trivia) with fast solo laughs (Think Alike, Quick Bluff).",
            "Play right between dinner and dessert — most rounds wrap up in 10 to 15 minutes.",
        ],
        "faqs": [
            {
                "q": "What are the best free holiday party games for large groups on phones?",
                "a": "Think Alike, Quick Bluff, Shooting Stars, and Trivia Showdown all support up to 40 players simultaneously with zero downloads or sign-ups.",
            },
            {
                "q": "Do guests need to install an app?",
                "a": "No. Guests simply visit the room link or scan the TV QR code in their phone browser.",
            },
            {
                "q": "Can kids and grandparents play together?",
                "a": "Yes. Flag Quest, Think Alike, Shooting Stars, and Team Blitz Trivia are designed for mixed-age family rooms.",
            },
        ],
    },
    "family-game-night": {
        "path": "/family-game-night",
        "icon": "☕",
        "title": "Free Family Game Night Games (No Downloads)",
        "seoTitle": "Free Family Game Night Games Online — Phones + TV | Chilling with Chai",
        "description": (
            "Instant family game night in your browser! Play Think Alike, Code Rush, Telugu Code Rush, "
            "Shooting Stars, Flag Quest, Trivia Showdown & Quick Bluff free with up to 40 players."
        ),
        "intro": (
            "Skip the missing board-game pieces and app store downloads. Open Chilling with Chai on a TV "
            "or laptop, share one room code, and play cozy, competitive multiplayer games everyone from "
            "kids to grandparents can enjoy."
        ),
        "accent": "#0d9488",
        "gameSlugs": [
            "great-minds",
            "shooting-stars",
            "code-rush",
            "telugu-code-rush",
            "flag-quest",
            "trivia-showdown",
            "melody-maestro",
            "mind-dial",
            "hidden-artist",
            "quick-bluff",
            "most-likely-to",
            "keep-one",
        ],
        "tips": [
            "Start with Think Alike or Flag Quest as an easy 5-minute warm-up everyone grasps immediately.",
            "Switch games inside the same room without asking players to re-enter a new code.",
            "Use dark mode on evening TV sessions for comfortable living-room contrast.",
        ],
        "faqs": [
            {
                "q": "How do you host a free family game night online?",
                "a": "Pick any game, tap Start Free Room Now, display the host view on your TV or laptop, and share the 4-letter code so everyone joins from their phones.",
            },
            {
                "q": "Are all Chilling with Chai games really free?",
                "a": "Yes. Every game on Chilling with Chai is free to play with no accounts, subscriptions, or paywalls.",
            },
            {
                "q": "Do all games work in person and remotely?",
                "a": "Yes. Share your room code across the couch or screen-share the host tab over a video call.",
            },
        ],
    },
    "indian-family-party-games": {
        "path": "/indian-family-party-games",
        "icon": "🪔",
        "title": "Free Indian Family Party Games — Telugu & Bollywood",
        "seoTitle": "Free Indian Family Party Games — Telugu Code Rush & Bollywood Quiz | Chilling with Chai",
        "description": (
            "Play free Indian family party games online with phones and TV! Telugu Code Rush, "
            "Bollywood song & movie quiz (Melody Maestro), Think Alike, Shooting Stars & Quick Bluff."
        ),
        "intro": (
            "Made for chai-time hangouts, Diwali nights, Sankranti gatherings, and family reunions. "
            "Play Telugu Code Rush, Bollywood music & movie trivia, and crowd-pleasing word games "
            "together on phones and TV — free, no downloads."
        ),
        "accent": "#e11d48",
        "gameSlugs": [
            "telugu-code-rush",
            "melody-maestro",
            "great-minds",
            "shooting-stars",
            "quick-bluff",
            "most-likely-to",
            "imposter-word",
        ],
        "tips": [
            "Play Melody & Movie Maestro on the living-room TV so the whole room hears the clips together.",
            "Team up elders and younger players in Telugu Code Rush for unforgettable clue debates.",
            "Rooms support up to 40 cousins, friends, and relatives all playing at once.",
        ],
        "relatedOccasion": "sankranti-games",
        "faqs": [
            {
                "q": "What are the best Telugu party games to play online with family?",
                "a": "Telugu Code Rush features real Telugu script cards with separate private Spymaster phone views and a shared TV board for up to 40 players.",
            },
            {
                "q": "Is there a free Bollywood song quiz for groups?",
                "a": "Yes! Melody & Movie Maestro streams audio strictly from the host TV while everyone buzzes in on their phones.",
            },
            {
                "q": "How many cousins or guests can join a single room?",
                "a": "Every room supports up to 40 players (hard cap 50) directly in the browser with no app installs.",
            },
        ],
    },
}


def resolve_seo_game_slug(raw_slug: str) -> Optional[str]:
    """Return canonical game SEO slug for a raw `/games/<slug>` segment, or None."""
    clean = str(raw_slug or "").strip().lower()
    if clean in GAME_LANDING_PAGES:
        return clean
    alias = GAME_SLUG_ALIASES.get(clean)
    if alias and alias in GAME_LANDING_PAGES:
        return alias
    return None


def get_seo_landing_route(pathname: str) -> Optional[Tuple[str, str]]:
    """Classify an SEO landing path as a game, game redirect, unknown game, or occasion."""
    clean = (pathname or "").rstrip("/") or "/"
    if clean.startswith("/games/"):
        rest = clean[len("/games/"):]
        if "/" in rest:
            return None
        if renamed_slug := RENAMED_GAME_SLUGS.get(rest.lower()):
            return ("game_redirect", renamed_slug)
        slug = resolve_seo_game_slug(rest)
        if slug:
            return ("game", slug)
        return ("game_not_found", rest)
    key = clean.lstrip("/")
    if key in OCCASION_PAGES:
        return ("occasion", key)
    return None


def list_seo_sitemap_paths() -> List[Tuple[str, str, str]]:
    """Return `(path, changefreq, priority)` entries for all SEO landing pages."""
    entries: List[Tuple[str, str, str]] = []
    for slug in GAME_LANDING_PAGES:
        entries.append((f"/games/{slug}", "weekly", "0.9"))
    for key in OCCASION_PAGES:
        entries.append((f"/{key}", "weekly", "0.85"))
    entries.append(("/daily", "daily", "0.9"))
    return entries


_BASE_CSS = """
:root {
  --bg: #f7f7f5;
  --surface: #ffffff;
  --surface-alt: #f0f0ec;
  --text: #16181d;
  --muted: #4b5563;
  --border: #e2e4e8;
  --accent: #d97706;
  --accent-text: #ffffff;
  --shadow: 0 10px 30px rgba(15, 23, 42, 0.07);
}
html[data-theme="dark"] {
  --bg: #0b1120;
  --surface: #131c31;
  --surface-alt: #1b2742;
  --text: #f3f6fc;
  --muted: #b8c4d9;
  --border: #2a3a5c;
  --shadow: 0 12px 34px rgba(0, 0, 0, 0.35);
}
* { box-sizing: border-box; }
html, body {
  margin: 0;
  padding: 0;
  background: var(--bg);
  color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, Roboto, Helvetica, Arial, sans-serif;
  line-height: 1.6;
}
a { color: var(--accent); text-decoration: none; }
a:hover { text-decoration: underline; }
.seo-wrap { max-width: 960px; margin: 0 auto; padding: 0 20px 56px; }
/* Same top bar as the app (.topbar in public/styles.css). */
.topbar {
  position: sticky; top: 0; z-index: 30; display: flex; align-items: center;
  justify-content: space-between; gap: 12px; line-height: normal;
  padding: max(10px, env(safe-area-inset-top)) clamp(16px, 3vw, 32px) 10px;
  border-bottom: 1px solid var(--border); background: rgba(255, 255, 255, 0.84);
  backdrop-filter: blur(16px); -webkit-backdrop-filter: blur(16px);
}
html[data-theme="dark"] .topbar { background: rgba(15, 23, 42, 0.84); }
.brand-btn { display: inline-flex; align-items: center; gap: 8px; padding: 4px 2px; color: var(--text); }
.brand-btn:hover { text-decoration: none; opacity: 0.78; }
.brand-mark {
  width: 30px; height: 30px; border-radius: 9px; background: #111827; color: #fff;
  display: inline-flex; align-items: center; justify-content: center; font-size: 0.95rem;
}
html[data-theme="dark"] .brand-mark { background: #1e293b; border: 1px solid #3b4c68; }
.brand-mini {
  font-family: "Plus Jakarta Sans", "Inter", system-ui, -apple-system, sans-serif;
  font-weight: 800; letter-spacing: -0.02em; font-size: clamp(0.98rem, 1.8vw, 1.12rem);
}
.topbar-right { display: flex; align-items: center; gap: 8px; flex: none; }
.nav-pill {
  display: inline-flex; align-items: center; min-height: 38px; padding: 6px 12px;
  border-radius: 999px; font-size: 0.82rem; font-weight: 700; border: 1px solid #c7d2fe;
  background: #eef2ff; color: #4338ca;
}
.nav-pill:hover { text-decoration: none; }
html[data-theme="dark"] .nav-pill { background: #1e2250; border-color: #4a50a0; color: #c7d2fe; }
.icon-btn {
  width: 38px; height: 38px; border-radius: 10px; border: 1px solid var(--border);
  background: var(--surface); color: var(--text); font-size: 0.95rem; cursor: pointer;
  display: inline-flex; align-items: center; justify-content: center; flex: none;
}
@media (max-width: 360px) {
  .topbar { gap: 8px; padding-left: 12px; padding-right: 12px; }
}
.seo-hero {
  background: var(--surface); border: 1px solid var(--border); border-radius: 20px;
  padding: 32px 28px; margin-top: 24px; box-shadow: var(--shadow);
}
.seo-badge {
  display: inline-block; background: var(--surface-alt); color: var(--text);
  border: 1px solid var(--border); border-radius: 999px; padding: 4px 12px;
  font-size: 0.8rem; font-weight: 700; margin-bottom: 12px;
}
.seo-hero h1 {
  margin: 0 0 12px; font-size: clamp(1.85rem, 4vw, 2.6rem); line-height: 1.15; letter-spacing: -0.02em;
}
.seo-tagline { margin: 0 0 18px; font-size: 1.1rem; color: var(--muted); max-width: 68ch; }
.seo-meta-row { display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 22px; }
.seo-pill {
  background: var(--surface-alt); color: var(--text); border: 1px solid var(--border);
  border-radius: 999px; padding: 5px 12px; font-size: 0.88rem; font-weight: 600;
}
.seo-cta-row { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; }
.seo-btn-primary {
  display: inline-flex; align-items: center; justify-content: center; gap: 8px;
  background: var(--accent); color: var(--accent-text); border: none; border-radius: 12px;
  padding: 14px 24px; font-size: 1.02rem; font-weight: 800; cursor: pointer;
  text-decoration: none;
}
.seo-btn-primary:hover { filter: brightness(0.94); text-decoration: none; }
.seo-btn-primary:disabled { opacity: 0.7; cursor: wait; }
.seo-btn-secondary {
  display: inline-flex; align-items: center; justify-content: center;
  background: var(--surface-alt); color: var(--text); border: 1px solid var(--border);
  border-radius: 12px; padding: 13px 20px; font-size: 0.96rem; font-weight: 700; text-decoration: none;
}
.seo-btn-secondary:hover { text-decoration: none; border-color: var(--accent); }
.seo-status { margin-top: 10px; font-size: 0.9rem; color: var(--muted); min-height: 1.2em; }
.seo-section {
  background: var(--surface); border: 1px solid var(--border); border-radius: 18px;
  padding: 24px 26px; margin-top: 20px;
}
.seo-section h2 { margin: 0 0 14px; font-size: 1.35rem; }
.seo-list, .seo-steps { margin: 0; padding-left: 20px; }
.seo-list li, .seo-steps li { margin-bottom: 10px; color: var(--text); }
.seo-faq { border-top: 1px solid var(--border); padding: 14px 0; }
.seo-faq:first-of-type { border-top: none; padding-top: 0; }
.seo-faq h3 { margin: 0 0 6px; font-size: 1.04rem; }
.seo-faq p { margin: 0; color: var(--muted); }
.seo-grid {
  display: grid; grid-template-columns: repeat(auto-fill, minmax(min(250px, 100%), 1fr));
  gap: 14px; margin-top: 14px;
}
.seo-card {
  background: var(--surface-alt); border: 1px solid var(--border); border-radius: 14px;
  padding: 16px; display: flex; flex-direction: column; gap: 8px;
}
.seo-card h3 { margin: 0; font-size: 1.08rem; color: var(--text); }
.seo-card p { margin: 0; font-size: 0.92rem; color: var(--muted); flex: 1; }
.seo-card-actions { display: flex; gap: 10px; align-items: center; margin-top: 6px; flex-wrap: wrap; }
.seo-card-link { font-size: 0.88rem; font-weight: 700; }
.seo-footer {
  margin-top: 32px; padding-top: 20px; border-top: 1px solid var(--border);
  font-size: 0.88rem; color: var(--muted);
}
.seo-footer-grid {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
  gap: 16px; margin-bottom: 16px;
}
.seo-footer h4 { margin: 0 0 8px; font-size: 0.92rem; color: var(--text); }
.seo-footer ul { list-style: none; margin: 0; padding: 0; }
.seo-footer li { margin-bottom: 6px; }
.seo-footer a { color: var(--muted); }
.seo-footer a:hover { color: var(--text); }
@media (max-width: 600px) {
  .seo-hero { padding: 22px 18px; }
  .seo-section { padding: 20px 18px; }
}
"""

_THEME_BOOT_JS = """(function(){try{var s=localStorage.getItem("cwc_theme");var t=(s==="dark"||s==="light")?s:(window.matchMedia&&window.matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light");document.documentElement.dataset.theme=t;var m=document.querySelector('meta[name="theme-color"]');if(m)m.setAttribute("content",t==="dark"?"#0b1120":"#F7F7F5");}catch(e){}})();"""

_INTERACTION_JS = """(function(){
  window.trackSessionVisit?.(document.body.dataset.landingGameId);
  var btn=document.getElementById("seo-theme-toggle");
  if(btn){
    function sync(){
      var dark=document.documentElement.dataset.theme==="dark";
      var label=dark?"Switch to light mode":"Switch to dark mode";
      btn.textContent=dark?"☀️":"🌙";
      btn.title=label;
      btn.setAttribute("aria-label",label);
      btn.setAttribute("aria-pressed",dark?"true":"false");
    }
    sync();
    btn.addEventListener("click",function(){
      var next=document.documentElement.dataset.theme==="dark"?"light":"dark";
      document.documentElement.dataset.theme=next;
      try{localStorage.setItem("cwc_theme",next);}catch(e){}
      var m=document.querySelector('meta[name="theme-color"]');
      if(m)m.setAttribute("content",next==="dark"?"#0b1120":"#F7F7F5");
      sync();
    });
  }
  function getClientId(){
    var key="great_minds_session_v1";
    try{
      var raw=localStorage.getItem(key);
      var parsed=raw?JSON.parse(raw):{};
      if(parsed&&parsed.clientId)return{key:key,session:parsed,clientId:parsed.clientId};
    }catch(e){}
    var cid=(window.crypto&&crypto.randomUUID)?crypto.randomUUID():("id-"+Math.random().toString(36).slice(2)+"-"+Date.now().toString(36));
    return{key:key,session:{clientId:cid},clientId:cid};
  }
  document.querySelectorAll("[data-start-game]").forEach(function(el){
    el.addEventListener("click",function(ev){
      ev.preventDefault();
      var gameId=el.getAttribute("data-start-game");
      var status=document.getElementById("seo-cta-status");
      if(!gameId)return;
      var themePack=document.body.dataset.themePack;
      el.setAttribute("disabled","disabled");
      if(status)status.textContent="Creating your free room...";
      var info=getClientId();
      fetch("/api/action",{
        method:"POST",
        headers:{"Content-Type":"application/json", ...window.analyticsRequestHeaders?.()},
        body:JSON.stringify({
          type:"create_room",
          gameId:gameId,
          themePack:themePack||undefined,
          clientId:info.clientId,
          attribution:window.getAttribution?.(),
          fromDaily:Boolean(window.ChaiConsumeDailyOrigin?.()),
          ...(window.ChaiClientContext?window.ChaiClientContext():{})
        })
      }).then(function(r){
        return r.json().then(function(d){return{ok:r.ok,data:d};});
      }).then(function(res){
        if(!res.ok||!res.data||!res.data.code){
          throw new Error((res.data&&res.data.message)||"Could not start room.");
        }
        try{
          var next=Object.assign({},info.session,{roomCode:res.data.code,role:"host",clientId:info.clientId});
          localStorage.setItem(info.key,JSON.stringify(next));
        }catch(e){}
        window.location.href="/room/"+encodeURIComponent(res.data.code);
      }).catch(function(err){
        el.removeAttribute("disabled");
        if(status)status.textContent=(err&&err.message)||(themePack?"Could not start room. Try again.":"Redirecting to Arcade...");
        if(!themePack)window.location.href="/game/"+encodeURIComponent(gameId);
      });
    });
  });
})();"""


def _render_footer() -> str:
    game_links = "\n".join(
        f'<li><a href="/games/{_esc(slug)}">{_esc(g["icon"])} {_esc(g["title"])}</a></li>'
        for slug, g in GAME_LANDING_PAGES.items()
    )
    occasion_links = "\n".join(
        f'<li><a href="{_esc(o["path"])}">{_esc(o["icon"])} {_esc(o["title"])}</a></li>'
        for o in OCCASION_PAGES.values()
    )
    return (
        '<footer class="seo-footer">'
        '<div class="seo-footer-grid">'
        f"<div><h4>Party Games</h4><ul>{game_links}</ul></div>"
        f"<div><h4>By Occasion</h4><ul>{occasion_links}</ul></div>"
        '<div><h4>Arcade</h4><ul>'
        '<li><a href="/">☕ All Games Arcade Hub</a></li>'
        '<li><a href="/daily">🚀 Today\'s Shooting Stars</a></li>'
        '<li><a href="/feedback">💬 Send Feedback</a></li>'
        '<li><a href="/privacy">Privacy</a></li>'
        "</ul></div>"
        "</div>"
        '<p>Chilling with Chai — free multiplayer party games for phones &amp; TV. No downloads, no accounts.</p>'
        "</footer>"
    )


def _render_shell(
    *,
    seo_title: str,
    description: str,
    canonical_url: str,
    og_image_url: str,
    json_ld_graph: List[Dict[str, Any]],
    accent: str,
    body_html: str,
    game_id: str = "",
    theme_pack: str = "",
    dark_accent: str = "",
    head_links: str = "",
) -> str:
    json_ld = _safe_json_ld({"@context": "https://schema.org", "@graph": json_ld_graph})
    dark_accent_css = (
        f'html[data-theme="dark"] {{ --accent: {_esc(dark_accent)}; --accent-text: #0b1120; }}'
        if dark_accent else ""
    )
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "  <head>\n"
        '    <meta charset="UTF-8" />\n'
        '    <meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover" />\n'
        '    <meta name="theme-color" content="#F7F7F5" />\n'
        f"    <title>{_esc(seo_title)}</title>\n"
        f'    <meta name="description" content="{_esc(description)}" />\n'
        f'    <link rel="canonical" href="{_esc(canonical_url)}" />\n'
        '    <link rel="icon" type="image/svg+xml" href="/favicon.svg" />\n'
        '    <link rel="manifest" href="/manifest.json" />\n'
        '    <meta property="og:type" content="website" />\n'
        '    <meta property="og:site_name" content="Chilling with Chai" />\n'
        f'    <meta property="og:title" content="{_esc(seo_title)}" />\n'
        f'    <meta property="og:description" content="{_esc(description)}" />\n'
        f'    <meta property="og:url" content="{_esc(canonical_url)}" />\n'
        f'    <meta property="og:image" content="{_esc(og_image_url)}" />\n'
        '    <meta property="og:image:width" content="1200" />\n'
        '    <meta property="og:image:height" content="630" />\n'
        '    <meta name="twitter:card" content="summary_large_image" />\n'
        f'    <meta name="twitter:title" content="{_esc(seo_title)}" />\n'
        f'    <meta name="twitter:description" content="{_esc(description)}" />\n'
        f'    <meta name="twitter:image" content="{_esc(og_image_url)}" />\n'
        f'    <script type="application/ld+json">{json_ld}</script>\n'
        f"    <script>{_THEME_BOOT_JS}</script>\n"
        f"    <style>{_BASE_CSS}\n:root {{ --accent: {_esc(accent)}; }}{dark_accent_css}</style>\n"
        f"{head_links}"
        "  </head>\n"
        f'  <body data-landing-game-id="{_esc(game_id)}" data-theme-pack="{_esc(theme_pack)}">\n'
        '    <header class="topbar">\n'
        '      <a class="brand-btn" href="/" title="Back to Chilling with Chai"><span class="brand-mark" aria-hidden="true">☕</span><span class="brand-mini">Chilling with Chai</span></a>\n'
        '      <div class="topbar-right">\n'
        '        <a class="nav-pill" href="/feedback">💬 Help Me Improve</a>\n'
        '        <button type="button" id="seo-theme-toggle" class="icon-btn" title="Switch to dark mode" aria-label="Switch to dark mode" aria-pressed="false">🌙</button>\n'
        '      </div>\n'
        '    </header>\n'
        '    <div class="seo-wrap">\n'
        f"      <main>{body_html}</main>\n"
        f"      {_render_footer()}\n"
        "    </div>\n"
        '    <script src="/growth.js"></script>\n'
        f"    <script>{_INTERACTION_JS}</script>\n"
        "  </body>\n"
        "</html>\n"
    )


def render_game_landing_page(slug: str, base_url: Optional[str] = None) -> Optional[str]:
    """Render a full server-side SEO landing page for `/games/<slug>`."""
    canonical_slug = resolve_seo_game_slug(slug)
    if not canonical_slug:
        return None
    game = GAME_LANDING_PAGES[canonical_slug]
    origin = (base_url or DEFAULT_ORIGIN).strip().rstrip("/")
    canonical_url = f"{origin}/games/{canonical_slug}"
    og_image_url = f"{origin}{DEFAULT_OG_IMAGE_PATH}"

    faq_ld = {
        "@type": "FAQPage",
        "mainEntity": [
            {
                "@type": "Question",
                "name": faq["q"],
                "acceptedAnswer": {"@type": "Answer", "text": faq["a"]},
            }
            for faq in game["faqs"]
        ],
    }
    video_game_ld = {
        "@type": "VideoGame",
        "name": game["title"],
        "url": canonical_url,
        "description": game["description"],
        "genre": game["genre"],
        "playMode": "MultiPlayer",
        "gamePlatform": "Web browser",
        "image": og_image_url,
        "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
    }

    highlights_html = "".join(f"<li>{_esc(h)}</li>" for h in game["highlights"])
    rules_html = "".join(f"<li>{_esc(r)}</li>" for r in game["rules"])
    faqs_html = "".join(
        f'<div class="seo-faq"><h3>{_esc(f["q"])}</h3><p>{_esc(f["a"])}</p></div>'
        for f in game["faqs"]
    )
    related_cards = []
    for other_slug, other in GAME_LANDING_PAGES.items():
        if other_slug == canonical_slug:
            continue
        if len(related_cards) >= 3:
            break
        related_cards.append(
            '<article class="seo-card">'
            f'<h3>{_esc(other["icon"])} {_esc(other["title"])}</h3>'
            f'<p>{_esc(other["tagline"])}</p>'
            '<div class="seo-card-actions">'
            f'<a class="seo-card-link" href="/games/{_esc(other_slug)}">Learn more &amp; play &rarr;</a>'
            "</div>"
            "</article>"
        )
    occasion_pills = " ".join(
        f'<a class="seo-pill" href="{_esc(OCCASION_PAGES[k]["path"])}">'
        f'{_esc(OCCASION_PAGES[k]["icon"])} {_esc(OCCASION_PAGES[k]["title"])}</a>'
        for k in game["occasions"]
        if k in OCCASION_PAGES
    )

    body_html = (
        '<section class="seo-hero">'
        f'<span class="seo-badge">{_esc(game["badge"])}</span>'
        f'<h1>{_esc(game["icon"])} {_esc(game["title"])}</h1>'
        f'<p class="seo-tagline">{_esc(game["tagline"])}</p>'
        '<div class="seo-meta-row">'
        f'<span class="seo-pill">👥 {_esc(game["players"])}</span>'
        f'<span class="seo-pill">⏱️ {_esc(game["duration"])}</span>'
        f'<span class="seo-pill">🎮 {_esc(game["genre"])}</span>'
        '<span class="seo-pill">💸 Free &bull; No Downloads</span>'
        "</div>"
        '<div class="seo-cta-row">'
        f'<button type="button" class="seo-btn-primary" data-start-game="{_esc(game["gameId"])}">Start Free Room Now</button>'
        f'<a class="seo-btn-secondary" href="/game/{_esc(game["gameId"])}">Open in Arcade</a>'
        "</div>"
        '<div id="seo-cta-status" class="seo-status" role="status" aria-live="polite"></div>'
        "</section>"
        '<section class="seo-section">'
        f'<h2>Why Players Love {_esc(game["title"])}</h2>'
        f'<ul class="seo-list">{highlights_html}</ul>'
        "</section>"
        '<section class="seo-section">'
        "<h2>How to Play &amp; Rules</h2>"
        f'<ol class="seo-steps">{rules_html}</ol>'
        "</section>"
        '<section class="seo-section">'
        "<h2>Frequently Asked Questions</h2>"
        f"{faqs_html}"
        "</section>"
        '<section class="seo-section">'
        "<h2>Great For</h2>"
        f'<div class="seo-meta-row">{occasion_pills}</div>'
        "<h2>More Free Party Games</h2>"
        f'<div class="seo-grid">{"".join(related_cards)}</div>'
        "</section>"
    )

    return _render_shell(
        seo_title=game["seoTitle"],
        description=game["description"],
        canonical_url=canonical_url,
        og_image_url=og_image_url,
        json_ld_graph=[video_game_ld, faq_ld],
        accent=game["accent"],
        body_html=body_html,
        game_id=game["gameId"],
    )


def render_occasion_landing_page(key: str, base_url: Optional[str] = None) -> Optional[str]:
    """Render a full server-side SEO landing page for an occasion hub."""
    page = OCCASION_PAGES.get(key)
    if not page:
        return None
    origin = (base_url or DEFAULT_ORIGIN).strip().rstrip("/")
    canonical_url = f"{origin}{page['path']}"
    og_image_url = f"{origin}{DEFAULT_OG_IMAGE_PATH}"

    faq_ld = {
        "@type": "FAQPage",
        "mainEntity": [
            {
                "@type": "Question",
                "name": faq["q"],
                "acceptedAnswer": {"@type": "Answer", "text": faq["a"]},
            }
            for faq in page["faqs"]
        ],
    }
    collection_ld = {
        "@type": "CollectionPage",
        "name": page["title"],
        "url": canonical_url,
        "description": page["description"],
        "image": og_image_url,
    }

    cards_html = []
    for gslug in page["gameSlugs"]:
        g = GAME_LANDING_PAGES.get(gslug)
        if not g:
            continue
        cards_html.append(
            '<article class="seo-card">'
            f'<h3>{_esc(g["icon"])} {_esc(g["title"])}</h3>'
            f'<p>{_esc(g["tagline"])}</p>'
            f'<div class="seo-pill" style="align-self:flex-start;">{_esc(g["players"])} &bull; {_esc(g["duration"])}</div>'
            '<div class="seo-card-actions">'
            f'<button type="button" class="seo-btn-primary" style="padding:9px 14px;font-size:0.88rem;" data-start-game="{_esc(g["gameId"])}">Start Free Room</button>'
            f'<a class="seo-card-link" href="/games/{_esc(gslug)}">Rules &amp; FAQ &rarr;</a>'
            "</div>"
            "</article>"
        )

    tips_html = "".join(f"<li>{_esc(t)}</li>" for t in page["tips"])
    tips_title = page.get("tipsTitle", "Hosting Tips")
    related_page = OCCASION_PAGES.get(page.get("relatedOccasion"))
    related_html = (
        f'<p><a href="{_esc(related_page["path"])}">{_esc(related_page["title"])}</a></p>'
        if related_page else ""
    )
    faqs_html = "".join(
        f'<div class="seo-faq"><h3>{_esc(f["q"])}</h3><p>{_esc(f["a"])}</p></div>'
        for f in page["faqs"]
    )
    first_game_id = GAME_LANDING_PAGES[page["gameSlugs"][0]]["gameId"]

    body_html = (
        '<section class="seo-hero">'
        f'<span class="seo-badge">Free Multiplayer Arcade &bull; Up to 40 Players</span>'
        f'<h1>{_esc(page["icon"])} {_esc(page["title"])}</h1>'
        f'<p class="seo-tagline">{_esc(page["intro"])}</p>'
        '<div class="seo-cta-row">'
        f'<button type="button" class="seo-btn-primary" data-start-game="{_esc(first_game_id)}">Start Free Room Now</button>'
        '<a class="seo-btn-secondary" href="/">Browse All Games</a>'
        "</div>"
        '<div id="seo-cta-status" class="seo-status" role="status" aria-live="polite"></div>'
        "</section>"
        '<section class="seo-section">'
        "<h2>Pick a Game &amp; Start Playing</h2>"
        f'<div class="seo-grid">{"".join(cards_html)}</div>'
        "</section>"
        '<section class="seo-section">'
        f"<h2>{_esc(tips_title)}</h2>"
        f'<ul class="seo-list">{tips_html}</ul>'
        f"{related_html}"
        "</section>"
        '<section class="seo-section">'
        "<h2>Frequently Asked Questions</h2>"
        f"{faqs_html}"
        "</section>"
    )

    return _render_shell(
        seo_title=page["seoTitle"],
        description=page["description"],
        canonical_url=canonical_url,
        og_image_url=og_image_url,
        json_ld_graph=[collection_ld, faq_ld],
        accent=page["accent"],
        theme_pack=page.get("themePack", ""),
        dark_accent=page.get("darkAccent", ""),
        body_html=body_html,
    )


def render_privacy_page(base_url: Optional[str] = None) -> str:
    """What the app counts about players, in plain words. It has to stay true to the code and the hosting logs."""
    base = (base_url or DEFAULT_ORIGIN).strip().rstrip("/")
    body = (
        "<h1>What we count</h1>"
        "<p>No account is needed, and we do not use analytics cookies or third-party tracking scripts. "
        "To see how far the games reach and keep rooms reliable, we keep daily totals for 30 days:</p>"
        "<ul>"
        "<li>visits, rooms, games played, and Daily Challenge starts, completions, and rooms started after playing it;</li>"
        "<li>which general landing page a visit opened (such as the home page, a game page, /daily, or /play), "
        "without room codes or query strings;</li>"
        "<li>the UTC day of the week and hour when rooms start;</li>"
        "<li>coarse device type (iOS, Android, Desktop, or TV / Host Display), read in memory from your browser's "
        "User-Agent and display mode without saving the raw User-Agent;</li>"
        "<li>coarse browser language and broad time-zone region, counted as daily totals once per browser per UTC day "
        "(never stored per browser); any language or region below 5 browsers on a day is rolled into Other before days are combined;</li>"
        "<li>aggregate live-connection reconnect counts per active room, excluding planned server handoffs;</li>"
        "<li>how many browsers and hosts came back across days, using a random ID stored in your browser;</li>"
        "<li>the approximate country, region and city, as totals. It is often not exact, "
        "for example on mobile data or a VPN. We do not ask your browser for your location.</li>"
        "</ul>"
        "<p>Those counts keep only a scrambled copy of the ID, for 30 days. To count returning hosts we keep "
        "a scrambled copy of a host's ID for 90 days. The ID itself is also kept with your room while it lasts "
        "and for a few hours after, and with any vote you cast on feedback.</p>"
        "<p>To find that place, the app looks up your IP address on our own server and then drops it. "
        "The app does not save your IP address in its statistics or its logs. It holds it in memory, "
        "not on disk, to stop abuse.</p>"
        "<p>Our hosting provider, Google Cloud, keeps its own request logs, which include IP addresses, "
        "for 30 days.</p>"
        "<p><a href='https://db-ip.com/'>IP Geolocation by DB-IP</a></p>"
    )
    return _render_shell(
        seo_title="What we count | Chilling with Chai",
        description="What Chilling with Chai counts about visits, and what it does not keep.",
        canonical_url=f"{base}/privacy",
        og_image_url=f"{base}/og-card.png",
        json_ld_graph=[],
        accent="#0F766E",
        dark_accent="#2dd4bf",
        body_html=body,
    )


def render_seo_landing_page(pathname: str, base_url: Optional[str] = None) -> Optional[str]:
    """Render HTML for a matched SEO landing page path, or None if not found."""
    route = get_seo_landing_route(pathname)
    if not route:
        return None
    kind, key = route
    if kind == "game":
        return render_game_landing_page(key, base_url=base_url)
    if kind == "occasion":
        return render_occasion_landing_page(key, base_url=base_url)
    return None
