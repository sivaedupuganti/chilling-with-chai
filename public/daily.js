// Today's Shooting Stars, on its own page (/daily). The browser keeps only the stars and points of the day.
(() => {
  const STORAGE_KEY = "chai_daily_v1";
  const MAX_STARS = 6;
  const root = document.getElementById("daily-game");
  const after = document.getElementById("daily-after");
  const pad = (n) => String(n).padStart(2, "0");
  const now = new Date();
  const today = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
  const dayName = now.toLocaleDateString("en-US", { month: "short", day: "numeric" });

  let prompts = [];
  let results = loadResults();

  function loadResults() {
    try {
      const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}");
      return saved.date === today && Array.isArray(saved.results) ? saved.results : [];
    } catch {
      return [];
    }
  }

  function saveResults() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify({ date: today, results }));
    } catch {}
  }

  function el(tag, attributes = {}, ...children) {
    const node = document.createElement(tag);
    Object.entries(attributes).forEach(([name, value]) => node.setAttribute(name, value));
    node.append(...children);
    return node;
  }

  const starRow = (stars) => "⭐".repeat(stars) + "☆".repeat(MAX_STARS - stars);
  const total = () => results.reduce((sum, r) => sum + r.points, 0);

  function starsOf(stars) {
    return el("span", { class: "daily-stars", role: "img", "aria-label": `${stars} of ${MAX_STARS} stars` }, starRow(stars));
  }

  function shareText() {
    return [
      `🚀 Today's Shooting Stars, ${dayName}`,
      ...results.map((r, i) => `${i + 1}. ${starRow(r.stars)}`),
      `${total()} of ${prompts.length * 100} points`,
      `Can you beat me? Play free, no app needed: ${root.dataset.shareUrl}`,
    ].join("\n");
  }

  function showPrompt() {
    const index = results.length;
    const prompt = prompts[index];
    const input = el("input", {
      id: "daily-answer", class: "daily-input", type: "text", maxlength: "48", autocomplete: "off",
      placeholder: "Your answer", "aria-label": "Your answer",
    });
    const button = el("button", { type: "submit", class: "seo-btn-primary" }, "Launch 🚀");
    const status = el("p", { class: "seo-status", role: "status" });
    const form = el("form", { class: "daily-form" }, input, button);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const answer = input.value.trim();
      if (!answer) return;
      button.disabled = true;
      status.textContent = "Checking your answer…";
      const result = await sendAnswer(index, answer);
      if (result.checked) {
        results.push({ stars: result.stars, points: result.points });
        saveResults();
        showResult(result);
        return;
      }
      button.disabled = false;
      status.textContent = result.error || "We could not check that answer just now. Try again, or give another one.";
    });
    root.replaceChildren(
      el("p", { class: "daily-step" }, `Prompt ${index + 1} of ${prompts.length} · ${prompt.category}`),
      el("h2", { class: "daily-prompt" }, prompt.text),
      el("p", { class: "daily-hint" }, prompt.hint),
      form,
      status
    );
    if (index) input.focus();
  }

  async function sendAnswer(index, answer) {
    try {
      const res = await fetch("/api/daily/answer", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ date: today, index, answer }),
      });
      return await res.json();
    } catch {
      return { error: "No connection. Please try again." };
    }
  }

  function showResult(result) {
    const last = results.length === prompts.length;
    const next = el("button", { type: "button", class: "seo-btn-primary" }, last ? "See my result" : "Next prompt →");
    next.addEventListener("click", last ? showSummary : showPrompt);
    root.replaceChildren(
      el("p", { class: "daily-step" }, `Prompt ${results.length} of ${prompts.length}`),
      el(
        "div",
        { class: "daily-result", role: "status" },
        starsOf(result.stars),
        el("strong", {}, `${result.tierLabel} +${result.points}`),
        el("span", {}, result.stars ? `Your answer: ${result.answer}` : `“${result.answer}” does not fit this prompt.`)
      ),
      ...(result.rarer ? [el("p", { class: "daily-hint" }, `A rare one: ${result.rarer}`)] : []),
      next
    );
    next.focus();
  }

  function showSummary() {
    const status = el("p", { class: "seo-status", role: "status" });
    const track = (channel) => window.ChaiTrackEvent?.("share_click", { gameId: "starshot", channel, context: "daily" });
    const whatsapp = el(
      "a",
      { class: "seo-btn-primary daily-whatsapp", href: `https://wa.me/?text=${encodeURIComponent(shareText())}`, target: "_blank", rel: "noopener noreferrer" },
      "💬 Send to family group"
    );
    whatsapp.addEventListener("click", () => track("whatsapp"));
    const copy = el("button", { type: "button", class: "seo-btn-secondary" }, "📋 Copy result");
    copy.addEventListener("click", async () => {
      track("copy");
      try {
        await navigator.clipboard.writeText(shareText());
        status.textContent = "Copied!";
      } catch {
        status.textContent = "Could not copy. Select the text above instead.";
      }
    });
    root.replaceChildren(
      el("p", { class: "daily-step" }, "Your result"),
      el("p", { class: "daily-total" }, el("strong", {}, String(total())), ` of ${prompts.length * 100} points`),
      el("pre", { class: "daily-share", id: "daily-share" }, shareText()),
      el("div", { class: "seo-cta-row" }, whatsapp, copy),
      status,
      el("p", { class: "daily-hint" }, "New prompts tomorrow.")
    );
    after.hidden = false;
  }

  async function start() {
    document.getElementById("daily-date").textContent = `Daily challenge · ${dayName}`;
    try {
      const res = await fetch(`/api/daily?date=${today}`);
      const data = await res.json();
      if (!res.ok) throw new Error(data.error);
      prompts = data.prompts;
    } catch (error) {
      root.replaceChildren(el("p", { role: "alert" }, error.message || "Could not load today's prompts. Please reload the page."));
      return;
    }
    if (results.length >= prompts.length) showSummary();
    else showPrompt();
  }

  // A page left open overnight gets the new prompts.
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && new Date().getDate() !== now.getDate()) window.location.reload();
  });

  start();
})();
