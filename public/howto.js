// How to play in three pictures. The pictures are small drawings of the real
// screens in our own SVG, coloured by howto.css so they follow light and dark.

const howtoArt = {
  // The shared screen (with a stand) and a player's phone.
  tv: (inner) => `<rect class="hp-screen" x="10" y="6" width="180" height="96" rx="8"/><rect class="hp-stand" x="82" y="102" width="36" height="6" rx="2"/>${inner}`,
  phone: (inner) => `<rect class="hp-screen" x="46" y="3" width="108" height="114" rx="14"/>${inner}`,
  box: (x, y, w, h, tone = "card") => `<rect class="hp-${tone}" x="${x}" y="${y}" width="${w}" height="${h}" rx="6"/>`,
  text: (x, y, value, kind = "ink", size = 10) => `<text class="hp-text-${kind}" x="${x}" y="${y}" font-size="${size}" text-anchor="middle">${value}</text>`,
  chip(x, y, w, value, tone = "card", h = 18, size = 9) {
    const kind = tone === "card" ? "ink" : "on";
    return howtoArt.box(x, y, w, h, tone) + howtoArt.text(x + w / 2, y + h / 2 + size * 0.36, value, kind, size);
  },
  tap: (x, y) => `<circle class="hp-tap" cx="${x}" cy="${y}" r="7"/>`,
  dial(needle, target) {
    const at = (deg, r) => `${100 - r * Math.cos((deg * Math.PI) / 180)} ${82 - r * Math.sin((deg * Math.PI) / 180)}`;
    const wedge = target === null ? "" : `<path class="hp-teal" d="M100 82 L${at(target - 14, 52)} A52 52 0 0 1 ${at(target + 14, 52)} Z"/>`;
    const hand = needle === null ? "" : `<line class="hp-needle" x1="100" y1="82" x2="${at(needle, 48).split(" ")[0]}" y2="${at(needle, 48).split(" ")[1]}"/>`;
    return `<path class="hp-card" d="M42 82 A58 58 0 0 1 158 82 Z"/>${wedge}${hand}<circle class="hp-primary" cx="100" cy="82" r="5"/>`;
  },
};

function howtoChoices(labels, picked) {
  const { chip, tap } = howtoArt;
  return labels.map((label, i) => chip(58, 30 + i * 21, 84, label, i === picked ? "primary" : "card")).join("") +
    tap(136, 39 + picked * 21);
}

function howtoBoard(words, tones) {
  const { chip } = howtoArt;
  return words.map((word, i) => {
    const x = 20 + (i % 3) * 54;
    const y = 22 + Math.floor(i / 3) * 24;
    // The skull is its own text, so that it does not depend on the font of the word.
    const skull = tones[i] === "dark" ? howtoArt.text(x + 8, y + 14, "☠", "on", 10) : "";
    return chip(x, y, 52, word, tones[i] || "card", 20, 8) + skull;
  }).join("");
}

function howtoSteps(key, gameId = "") {
  const { tv, phone, box, text, chip, tap, dial } = howtoArt;
  const words = gameId === "telugu-codenames"
    ? ["నది", "చెట్టు", "పులి", "ఇల్లు", "పాలు", "కొండ"]
    : ["RIVER", "TREE", "TIGER", "HOUSE", "MILK", "HILL"];
  const steps = {
    "great-minds": () => [
      [tv(box(40, 28, 120, 50) + text(100, 58, "____ PIZZA", "ink", 15)), "Everyone gets the same blank to fill."],
      [phone(text(100, 24, "____ PIZZA", "soft") + chip(58, 36, 84, "CHEESE", "card", 24, 11) + chip(58, 70, 84, "Lock In", "teal", 22) + tap(130, 84)), "Type one word in secret."],
      [tv(chip(22, 26, 74, "CHEESE", "primary") + chip(104, 26, 74, "CHEESE", "primary") + text(59, 62, "+1") + text(141, 62, "+1") + chip(63, 72, 74, "CRUST")), "Match other players to score points."],
    ],
    starshot: () => [
      [tv(text(100, 40, "Name a fruit", "ink", 14) + chip(62, 54, 76, "0:30", "gold")), "Everyone gets the same prompt."],
      [phone(text(100, 24, "Name a fruit", "soft") + chip(58, 36, 84, "Jamun", "card", 24, 11) + chip(58, 70, 84, "Lock In", "teal", 22) + tap(130, 84)), "Type a rare answer before time runs out."],
      [tv(text(55, 34, "🚀", "ink", 18) + text(55, 92, "Jamun +85", "ink", 9) + text(145, 68, "🚀", "ink", 18) + text(145, 92, "Apple +10", "ink", 9)), "Rarer answers fly higher and score more."],
    ],
    "melody-movie-maestro": () => [
      [tv(text(100, 50, "🎵 🎶 🎵", "ink", 24) + chip(52, 68, 96, "Playing a song", "primary")), "A movie song plays on the shared screen."],
      [phone(text(100, 22, "Which film?", "soft") + howtoChoices(["Film A", "Film B", "Film C", "Film D"], 1)), "Tap the film on your phone."],
      [tv(chip(30, 24, 140, "Maya  quick  +3", "teal", 22) + chip(30, 52, 140, "Ravi  late  +2", "card", 22) + text(100, 92, "Quick earns a bonus", "soft", 9)), "Right answers score. A quick one earns a bonus point."],
    ],
    "trivia-showdown": () => [
      [tv(box(30, 24, 140, 36) + text(100, 46, "Which planet is red?", "ink", 11) + chip(34, 68, 62, "Mars") + chip(104, 68, 62, "Venus")), "A question shows on every screen."],
      [phone(text(100, 22, "Which planet is red?", "soft", 9) + howtoChoices(["Mars", "Venus", "Jupiter", "Saturn"], 0)), "Tap your answer on your phone."],
      [tv(text(100, 32, "Scores", "soft") + chip(40, 40, 120, "Maya  32", "gold", 22) + chip(40, 68, 120, "Ravi  24", "card", 22)), "Right answers score. Most points wins."],
    ],
    "flag-quest": () => [
      [tv('<rect class="hp-flag-a" x="62" y="22" width="76" height="17"/><rect class="hp-flag-b" x="62" y="39" width="76" height="17"/><rect class="hp-flag-c" x="62" y="56" width="76" height="17"/>' + text(100, 90, "Which country?", "soft")), "A flag appears on every screen."],
      [phone(text(100, 22, "Which country?", "soft") + howtoChoices(["India", "Italy", "Ireland", "Niger"], 0)), "Tap the matching country."],
      [tv(chip(40, 30, 120, "✓ Right  +3", "teal", 24) + chip(40, 62, 120, "✗ Wrong  0", "card", 24)), "Right scores 3. Wrong costs nothing."],
    ],
    "quick-bluff": () => [
      [phone(text(100, 24, "Worst gift ever?", "soft") + box(58, 34, 84, 30) + text(100, 53, "One sock", "ink", 11) + chip(58, 72, 84, "Submit", "teal", 22) + tap(130, 86)), "Write a funny answer in secret."],
      [phone(text(100, 22, "Vote for a favorite", "soft", 9) + howtoChoices(["A brick", "Old soap", "Homework"], 1)), "Vote for the best one. Not your own."],
      [tv(chip(30, 28, 140, "Old soap  3 votes  +6", "gold", 24) + chip(30, 60, 140, "One sock  1 vote  +2", "card", 24)), "Each vote for your answer scores 2."],
    ],
    codenames: () => [
      [phone(text(100, 16, "Spymaster's key", "soft", 9) + [0, 1, 2, 3, 4, 5, 6, 7, 8].map((i) => box(58 + (i % 3) * 29, 26 + Math.floor(i / 3) * 27, 26, 24, ["coral", "primary", "card", "primary", "coral", "card", "dark", "coral", "primary"][i])).join("") + text(71, 97, "☠", "on", 13)), "Two teams. Each Spymaster sees the colors."],
      [tv(howtoBoard(words, []) + chip(58, 76, 84, "Clue: WATER 2", "primary", 20)), "The Spymaster says one word and a number."],
      [tv(howtoBoard(words, ["primary", "", "", "", "", "dark"]) + tap(70, 40) + text(100, 90, "☠ card: you lose", "soft", 9)), "Tap your team's words. Avoid the assassin."],
    ],
    "imposter-word": () => [
      [tv(chip(20, 40, 50, "MANGO", "card", 34) + chip(75, 40, 50, "MANGO", "card", 34) + chip(130, 40, 50, "???", "coral", 34) + text(155, 90, "Imposter", "soft", 9)), "Everyone sees the secret word except the Imposter."],
      [tv(chip(20, 30, 74, "“Summer”") + chip(106, 30, 74, "“Sweet”") + chip(63, 60, 74, "“Yellow”", "primary")), "Take turns giving a one-word clue."],
      [phone(text(100, 22, "Who is faking?", "soft") + howtoChoices(["Maya", "Ravi", "Asha"], 2)), "Vote. A caught Imposter gets one guess."],
    ],
    "keep-one": () => [
      [phone(text(100, 22, "Pick two cards", "soft", 9) + howtoChoices(["2", "5"], 0)), "Secretly pick two numbers."],
      [tv(chip(30, 26, 140, "Maya  2 and 5", "card", 24) + chip(30, 56, 140, "Ravi  1 and 2", "card", 24)), "The TV shows everyone's two cards."],
      [tv(chip(40, 26, 120, "2 canceled", "coral", 24) + chip(40, 56, 120, "5 wins +1", "gold", 24)), "Keep one. The lowest number nobody else kept wins."],
    ],
    "most-likely-to": () => [
      [tv(text(100, 44, "Most likely to", "soft", 12) + text(100, 66, "sleep through a party?", "ink", 13)), "Read the question together."],
      [phone(text(100, 22, "Pick one", "soft") + howtoChoices(["Maya", "Ravi", "Asha"], 0)), "Secretly pick who fits best, even yourself."],
      [tv(chip(40, 26, 120, "Maya  4 votes", "gold", 24) + chip(40, 56, 120, "Ravi  1 vote", "card", 24) + text(100, 94, "Voted Maya: +1", "soft", 9)), "Picking the room's favorite scores 1."],
    ],
    "mind-dial": () => [
      [phone(text(100, 24, "Secret spot", "soft") + `<g transform="translate(30 16) scale(0.7)">${dial(null, 120)}</g>` + text(70, 90, "Cold", "ink", 9) + text(130, 90, "Hot", "ink", 9)), "One player sees a secret spot between opposites."],
      [tv(text(100, 40, "Cold  ↔  Hot", "soft", 12) + chip(52, 52, 96, "Clue: “Soup”", "primary", 28, 12)), "They give a clue for that spot."],
      [tv(dial(112, 120) + text(26, 94, "Cold", "ink", 9) + text(175, 94, "Hot", "ink", 9)), "Turn your dial. Closer scores more."],
    ],
    "hidden-artist": () => [
      [phone(text(100, 22, "Pick a secret word", "soft", 9) + howtoChoices(["Cat", "Rocket", "Teapot"], 1)), "One player picks a word in secret."],
      [phone(text(100, 20, "Draw it live", "soft", 9) + box(58, 28, 84, 58, "card") + `<path class="hp-needle" fill="none" stroke-linecap="round" stroke-linejoin="round" d="M76 70 Q94 38 118 66 T130 44"/>` + chip(60, 92, 34, "Undo", "card", 16, 8) + chip(106, 92, 34, "Clear", "coral", 16, 8)), "Draw on your phone for everyone to see."],
      [tv(chip(28, 24, 144, "Maya  fast  +10", "teal", 22) + chip(28, 52, 144, "Ravi  +7", "card", 22) + text(100, 92, "Artist earns points too", "soft", 9)), "Guess fast to score more points."],
    ],
  };
  return (steps[key]?.() || []).map(([art, line]) => ({ art, line }));
}

// Which step each drawing is on, kept here so that live room updates do not reset it.
const howtoShown = {};

// `where` is "lobby" or "rules"; it keeps the button ids apart.
function renderHowto(key, where, gameId = "") {
  const steps = howtoSteps(key, gameId);
  if (!steps.length) return "";
  const at = Math.min(howtoShown[key] || 0, steps.length - 1);
  return `
    <div class="howto" data-howto="${key}">
      <ol class="howto-steps">
        ${steps.map((step, i) => `
          <li class="howto-step${i === at ? " is-shown" : ""}">
            <svg class="howto-art" viewBox="0 0 200 120" aria-hidden="true" focusable="false">${step.art}</svg>
            <p><span class="howto-number">${i + 1}.</span> ${step.line}</p>
          </li>`).join("")}
      </ol>
      <div class="howto-nav">
        <button type="button" id="howto-${where}-back" class="btn btn-ghost" data-howto-move="-1"${at === 0 ? " disabled" : ""}>Back</button>
        <span class="howto-count" aria-live="polite">${at + 1} of ${steps.length}</span>
        <button type="button" id="howto-${where}-next" class="btn btn-ghost" data-howto-move="1"${at === steps.length - 1 ? " disabled" : ""}>Next</button>
      </div>
    </div>`;
}

document.addEventListener("click", (event) => {
  const button = event.target.closest?.("[data-howto-move]");
  const howto = button?.closest(".howto");
  if (!howto) return;
  const steps = howto.querySelectorAll(".howto-step");
  const key = howto.dataset.howto;
  const at = Math.max(0, Math.min(steps.length - 1, (howtoShown[key] || 0) + Number(button.dataset.howtoMove)));
  howtoShown[key] = at;
  steps.forEach((step, i) => step.classList.toggle("is-shown", i === at));
  howto.querySelector(".howto-count").textContent = `${at + 1} of ${steps.length}`;
  howto.querySelector('[data-howto-move="-1"]').disabled = at === 0;
  howto.querySelector('[data-howto-move="1"]').disabled = at === steps.length - 1;
});
