// Hidden Artist: live phone-to-TV draw & guess with delta SSE sync.

const HA_CANVAS_W = 800;
const HA_CANVAS_H = 600;
const HA_FLUSH_MS = 90;
const HA_MIN_MOVE_PX = 3;
const HA_MAX_CHUNK_COORDS = 600; // Matches server MAX_POINTS_PER_CHUNK (300 points).
const HA_DEFAULT_MAX_STROKES = 120;
const HA_DEFAULT_MAX_POINTS = 3600;
const HA_MAX_UPLOAD_RETRIES = 5;
const HA_MAX_RETRY_DELAY_MS = 1500;

const HA_COLOR_NAMES = {
  "#111827": "Black",
  "#e11d48": "Red",
  "#2563eb": "Blue",
  "#059669": "Green",
  "#d97706": "Orange",
  "#7c3aed": "Purple",
};

let haMountKey = "";
let haCardKey = "";
let haBrushColor = "#111827";
let haBrushSize = 5;
let haStrokes = [];
let haLastSeq = 0;
let haActiveStrokeId = "";
let haActivePointerId = null;
let haPendingStroke = null; // { strokeId, color, size, pts }
let haQueuedOps = [];
let haUploadInFlight = false;
let haLastLocalPt = null;
let haFlushTimer = null;
let haStrokeCounter = 0;
let haDraftGuess = "";
let haLastFeedbackSeq = 0;
let haMaxStrokes = HA_DEFAULT_MAX_STROKES;
let haMaxPoints = HA_DEFAULT_MAX_POINTS;
let haLimitReached = false;
let haLimitReason = "";
let haLimitNotified = false;
let haNeedsCanvasResync = false;
let haBoundCanvas = null;
const haBoundCanvases = new WeakSet();
let haWindowListenersBound = false;
let haRetryCount = 0;
let haQueueEpoch = 0;

function haTotalPoints() {
  let total = 0;
  for (let i = 0; i < haStrokes.length; i += 1) {
    total += Math.floor(((haStrokes[i].pts || []).length) / 2);
  }
  return total;
}

function haLimitMessage(reason) {
  return reason === "strokes"
    ? "Stroke limit reached — tap Undo or Clear to keep drawing."
    : "Drawing limit reached — tap Undo or Clear to keep drawing.";
}

function haHasUnsentStrokeOps() {
  return (
    haUploadInFlight ||
    Boolean(haPendingStroke && haPendingStroke.pts.length >= 2) ||
    haQueuedOps.some((op) => op.type === "ha_stroke")
  );
}

function haHasStrokeOpsFor(strokeId) {
  if (!strokeId) return false;
  return (
    haActiveStrokeId === strokeId ||
    Boolean(haPendingStroke && haPendingStroke.strokeId === strokeId && haPendingStroke.pts.length >= 2) ||
    haQueuedOps.some((op) => op.type === "ha_stroke" && op.strokeId === strokeId)
  );
}

function haClearUnsentStrokes() {
  if (haFlushTimer) {
    clearTimeout(haFlushTimer);
    haFlushTimer = null;
  }
  haPendingStroke = null;
  haQueuedOps = haQueuedOps.filter((op) => op.type !== "ha_stroke");
  haRetryCount = 0;
}

function haResetActiveStroke(commitPending = false) {
  if (commitPending && haActiveStrokeId) {
    haFlushPendingPoints(true);
  }
  haActiveStrokeId = "";
  haActivePointerId = null;
  haLastLocalPt = null;
}

function haRestoreFailedOp(op) {
  if (!op) return;
  if (op.type === "ha_stroke") {
    const pts = Array.isArray(op.pts) ? op.pts.slice() : [];
    if (pts.length < 2) return;
    if (
      haQueuedOps.length === 0 &&
      (!haPendingStroke ||
        (haPendingStroke.strokeId === op.strokeId &&
          haPendingStroke.color === op.color &&
          haPendingStroke.size === op.size))
    ) {
      if (haPendingStroke) {
        haPendingStroke.pts = pts.concat(haPendingStroke.pts);
      } else {
        haPendingStroke = {
          strokeId: op.strokeId,
          color: op.color,
          size: op.size,
          pts,
        };
      }
      return;
    }
    const head = haQueuedOps[0];
    if (
      head &&
      head.type === "ha_stroke" &&
      head.strokeId === op.strokeId &&
      head.color === op.color &&
      head.size === op.size &&
      pts.length + head.pts.length <= HA_MAX_CHUNK_COORDS
    ) {
      head.pts = pts.concat(head.pts);
    } else {
      haQueuedOps.unshift({ ...op, pts });
    }
    return;
  }
  haQueuedOps.unshift({ ...op });
}

function haPushStrokeOp(strokeId, color, size, pts) {
  if (!strokeId || !Array.isArray(pts) || pts.length < 2) return;
  let offset = 0;
  while (offset < pts.length) {
    const tail = haQueuedOps.length ? haQueuedOps[haQueuedOps.length - 1] : null;
    if (
      tail &&
      tail.type === "ha_stroke" &&
      tail.strokeId === strokeId &&
      tail.color === color &&
      tail.size === size &&
      tail.pts.length < HA_MAX_CHUNK_COORDS
    ) {
      const space = HA_MAX_CHUNK_COORDS - tail.pts.length;
      const take = Math.min(space, pts.length - offset);
      for (let i = 0; i < take; i += 1) tail.pts.push(pts[offset + i]);
      offset += take;
    } else {
      const take = Math.min(HA_MAX_CHUNK_COORDS, pts.length - offset);
      haQueuedOps.push({
        type: "ha_stroke",
        strokeId,
        color,
        size,
        pts: pts.slice(offset, offset + take),
      });
      offset += take;
    }
  }
}

function haCommitPendingStroke() {
  if (!haPendingStroke) return;
  const pending = haPendingStroke;
  haPendingStroke = null;
  haPushStrokeOp(pending.strokeId, pending.color, pending.size, pending.pts);
}

function haNextUploadOp() {
  if (haQueuedOps.length) {
    const next = haQueuedOps.shift();
    if (
      next.type === "ha_stroke" &&
      haPendingStroke &&
      haPendingStroke.strokeId === next.strokeId &&
      haPendingStroke.color === next.color &&
      haPendingStroke.size === next.size &&
      next.pts.length < HA_MAX_CHUNK_COORDS
    ) {
      const space = HA_MAX_CHUNK_COORDS - next.pts.length;
      const take = Math.min(space, haPendingStroke.pts.length);
      if (take > 0) {
        next.pts.push(...haPendingStroke.pts.splice(0, take));
        if (haPendingStroke.pts.length < 2) haPendingStroke = null;
      }
    }
    return next;
  }
  if (haPendingStroke && haPendingStroke.pts.length >= 2) {
    const take = Math.min(HA_MAX_CHUNK_COORDS, haPendingStroke.pts.length);
    const pts = haPendingStroke.pts.splice(0, take);
    const op = {
      type: "ha_stroke",
      strokeId: haPendingStroke.strokeId,
      color: haPendingStroke.color,
      size: haPendingStroke.size,
      pts,
    };
    if (haPendingStroke.pts.length < 2) haPendingStroke = null;
    return op;
  }
  return null;
}

function haNotifyLimit(reason, explicitMessage) {
  const cleanReason = reason || (haStrokes.length >= haMaxStrokes ? "strokes" : "points");
  haLimitReached = true;
  haLimitReason = cleanReason;
  haUpdateToolbarState();
  if (!haLimitNotified) {
    haLimitNotified = true;
    showToast(explicitMessage || haLimitMessage(cleanReason), true);
  }
}

function haResetLimitIfBelow() {
  if (haStrokes.length < haMaxStrokes && haTotalPoints() < haMaxPoints) {
    haLimitReached = false;
    haLimitReason = "";
    haLimitNotified = false;
  }
}

function haApplyLimitStatus(res, fromStroke, op) {
  if (!res) return;
  if (Number(res.maxStrokes) > 0) haMaxStrokes = Number(res.maxStrokes);
  if (Number(res.maxPoints) > 0) haMaxPoints = Number(res.maxPoints);
  if (res.limitReached) {
    const reason = res.limitReason || "";
    const canContinueLastStroke =
      fromStroke &&
      Boolean(res.ok) &&
      reason === "strokes" &&
      op &&
      op.strokeId &&
      haHasStrokeOpsFor(op.strokeId);
    if (canContinueLastStroke) {
      // Server allows appending more points to the 120th stroke; only block starting a new stroke.
      if (haPendingStroke && haPendingStroke.strokeId !== op.strokeId) {
        haPendingStroke = null;
      }
      haQueuedOps = haQueuedOps.filter((q) => q.type !== "ha_stroke" || q.strokeId === op.strokeId);
      if (haActiveStrokeId && haActiveStrokeId !== op.strokeId) {
        haResetActiveStroke(false);
      }
      haNotifyLimit(reason, res.message || "");
      return;
    }
    const serverPts = Number(res.pointCount);
    const serverStrokes = Number(res.strokeCount);
    const localAhead =
      !res.ok ||
      (Number.isFinite(serverPts) && haTotalPoints() > serverPts) ||
      (Number.isFinite(serverStrokes) && haStrokes.length > serverStrokes);
    haClearUnsentStrokes();
    haResetActiveStroke(false);
    haNotifyLimit(reason, res.message || "");
    if (fromStroke && localAhead) {
      haNeedsCanvasResync = true;
      resyncRoom();
    }
  } else if (res.limitReached === false) {
    haLimitReached = false;
    haLimitReason = "";
    haLimitNotified = false;
    haUpdateToolbarState();
  }
}

async function haSendUploadOp(op) {
  if (typeof apiFetch === "function") {
    try {
      const { ok, status, data } = await apiFetch("/api/action", {
        method: "POST",
        body: JSON.stringify({
          ...op,
          clientId: state.clientId,
          code: state.roomCode || op.code,
        }),
      });
      if (!ok) {
        if (status >= 500 || status === 429 || status === 0) {
          return { retryable: true, res: null };
        }
        if (data && (data.message || data.error)) showToast(data.message || data.error, true);
        return { retryable: false, res: null };
      }
      if (!data || (op.type === "ha_stroke" && typeof data.ok !== "boolean")) {
        return { retryable: true, res: null };
      }
      if (data.room && typeof applyRoomState === "function") {
        applyRoomState(data.room, null);
      }
      return { retryable: false, res: data };
    } catch {
      if (typeof recordClientError === "function") {
        recordClientError(`Network error on action:${op?.type || "unknown"}`);
      }
      return { retryable: true, res: null };
    }
  }
  try {
    const res = await sendAction(op);
    if (res) return { retryable: false, res };
    return { retryable: true, res: null };
  } catch {
    return { retryable: true, res: null };
  }
}

function haPumpUploads() {
  if (haUploadInFlight) return;
  if (haFlushTimer) {
    clearTimeout(haFlushTimer);
    haFlushTimer = null;
  }
  const op = haNextUploadOp();
  if (!op) return;
  const opEpoch = haQueueEpoch;
  haUploadInFlight = true;
  Promise.resolve()
    .then(() => haSendUploadOp(op))
    .then((outcome) => {
      if (opEpoch !== haQueueEpoch) return { outcome, stale: true };
      if (outcome.res) {
        haRetryCount = 0;
        if (op.type === "ha_stroke" && outcome.res.strokeSeq && Number(outcome.res.strokeSeq) > haLastSeq) {
          haLastSeq = Number(outcome.res.strokeSeq);
        }
        haApplyLimitStatus(outcome.res, op.type === "ha_stroke", op);
      } else if (outcome.retryable) {
        if (haRetryCount < HA_MAX_UPLOAD_RETRIES) {
          haRetryCount += 1;
          haRestoreFailedOp(op);
          if (haRetryCount === 1) {
            showToast("Connection hiccup — retrying stroke…", true);
          }
        } else {
          haRetryCount = 0;
          haNeedsCanvasResync = true;
          showToast("Connection hiccup — syncing canvas.", true);
          resyncRoom();
        }
      } else {
        haRetryCount = 0;
      }
      return { outcome, stale: false };
    })
    .catch(() => ({ outcome: { retryable: true, res: null }, stale: opEpoch !== haQueueEpoch }))
    .then(({ outcome, stale }) => {
      haUploadInFlight = false;
      if (haQueuedOps.length > 0 || (haPendingStroke && haPendingStroke.pts.length >= 2)) {
        if (!stale && outcome.retryable && haRetryCount > 0) {
          const delay = Math.min(HA_MAX_RETRY_DELAY_MS, HA_FLUSH_MS * (2 ** Math.min(haRetryCount, 4)));
          haScheduleFlush(delay);
        } else if (stale || outcome.res || !outcome.retryable) {
          haPumpUploads();
        } else {
          haScheduleFlush();
        }
      }
    });
}

function haRole(room) {
  const me = getMe();
  const ha = room.hiddenArtist || {};
  if (!me) return "tv";
  return ha.artistId === me.id ? "artist" : "guesser";
}

function haCloneStrokes(list) {
  return (Array.isArray(list) ? list : []).map((s) => ({
    id: String(s.id || ""),
    color: String(s.color || "#111827"),
    size: Number(s.size || 5),
    pts: Array.isArray(s.pts) ? s.pts.slice() : [],
  }));
}

function haDrawSegment(ctx, stroke, fromIndex = 0) {
  const pts = stroke.pts || [];
  if (pts.length < 2) return;
  ctx.save();
  ctx.strokeStyle = stroke.color || "#111827";
  ctx.fillStyle = stroke.color || "#111827";
  ctx.lineWidth = stroke.size || 5;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  if (pts.length === 2) {
    ctx.beginPath();
    ctx.arc(pts[0], pts[1], (stroke.size || 5) / 2, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
    return;
  }
  const start = Math.max(0, fromIndex - (fromIndex % 2));
  ctx.beginPath();
  ctx.moveTo(pts[start], pts[start + 1]);
  for (let i = start + 2; i < pts.length; i += 2) {
    ctx.lineTo(pts[i], pts[i + 1]);
  }
  ctx.stroke();
  ctx.restore();
}

function haRepaintCanvas() {
  const canvas = document.getElementById("ha-canvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  ctx.clearRect(0, 0, HA_CANVAS_W, HA_CANVAS_H);
  for (let i = 0; i < haStrokes.length; i += 1) {
    haDrawSegment(ctx, haStrokes[i], 0);
  }
}

function haAppendDeltaSegment(stroke, newPts) {
  if (!Array.isArray(newPts) || newPts.length < 2) return;
  const canvas = document.getElementById("ha-canvas");
  const ctx = canvas ? canvas.getContext("2d") : null;
  const last = haStrokes.length ? haStrokes[haStrokes.length - 1] : null;
  if (last && last.id === stroke.id) {
    const prevLen = last.pts.length;
    for (let i = 0; i < newPts.length; i += 1) last.pts.push(newPts[i]);
    if (ctx) {
      haDrawSegment(ctx, last, Math.max(0, prevLen - 2));
    }
  } else {
    const added = {
      id: String(stroke.id || ""),
      color: String(stroke.color || "#111827"),
      size: Number(stroke.size || 5),
      pts: newPts.slice(),
    };
    haStrokes.push(added);
    if (ctx) haDrawSegment(ctx, added, 0);
  }
}

function haUpdateToolbarState() {
  document.querySelectorAll("[data-ha-color]").forEach((btn) => {
    const active = btn.dataset.haColor === haBrushColor;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", active ? "true" : "false");
  });
  document.querySelectorAll("[data-ha-size]").forEach((btn) => {
    const active = Number(btn.dataset.haSize) === haBrushSize;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", active ? "true" : "false");
  });
  const undoBtn = document.getElementById("btn-ha-undo");
  if (undoBtn) undoBtn.disabled = haStrokes.length === 0;
  const notice = document.getElementById("ha-limit-notice");
  if (notice) {
    if (haLimitReached) {
      notice.textContent = haLimitMessage(haLimitReason);
      notice.classList.remove("hidden");
    } else {
      notice.textContent = "";
      notice.classList.add("hidden");
    }
  }
}

// Called directly from connection.js on lightweight `ha_draw` SSE messages.
function handleHiddenArtistDrawEvent(msg) {
  if (!state.room || state.room.template !== "hidden-artist") return;
  if (Number(msg.round) !== Number(state.room.round)) return;
  const seq = Number(msg.seq || 0);
  if (haLastSeq > 0 && seq > haLastSeq + 1) {
    // A delta was dropped on a slow connection; resync full room state to replay cleanly.
    resyncRoom();
    return;
  }
  if (seq <= haLastSeq) return;
  haLastSeq = seq;

  if (msg.op === "clear") {
    haStrokes = [];
    haResetLimitIfBelow();
    haRepaintCanvas();
    haUpdateToolbarState();
    return;
  }
  if (msg.op === "undo") {
    const targetId = msg.strokeId;
    if (targetId && haStrokes.length && haStrokes[haStrokes.length - 1].id === targetId) {
      haStrokes.pop();
    } else if (targetId) {
      haStrokes = haStrokes.filter((s) => s.id !== targetId);
    } else {
      haStrokes.pop();
    }
    haResetLimitIfBelow();
    haRepaintCanvas();
    haUpdateToolbarState();
    return;
  }
  if (msg.op === "stroke" && msg.stroke) {
    // Skip re-drawing strokes the artist is already painting locally at 60fps.
    if (haActiveStrokeId && msg.stroke.id === haActiveStrokeId) return;
    const isMeArtist = haRole(state.room) === "artist";
    if (isMeArtist && haStrokes.some((s) => s.id === msg.stroke.id)) return;
    haAppendDeltaSegment(msg.stroke, msg.stroke.pts);
    haUpdateToolbarState();
  }
}

// --- Lobby ---
function renderHiddenArtistSettings(room) {
  const s = room.settings || {};
  const turns = Number(s.turnsPerPlayer || 1);
  const fixed = Number(s.roundCount || 0);
  const diff = s.difficulty || "all";
  const acceptClose = s.acceptCloseAnswers !== false;
  return `
    <div class="seg-group">
      <span class="field-label">Rounds</span>
      <div class="seg-buttons seg-buttons-wrap">
        <button class="seg-btn ${fixed === 0 && turns === 1 ? "active" : ""}" data-ha-turns="1">1× each</button>
        <button class="seg-btn ${fixed === 0 && turns === 2 ? "active" : ""}" data-ha-turns="2">2× each</button>
        ${[6, 10, 14]
          .map((val) => `<button class="seg-btn ${fixed === val ? "active" : ""}" data-round-count="${val}">${val}</button>`)
          .join("")}
      </div>
    </div>
    <div class="seg-group">
      <span class="field-label">Words</span>
      <div class="seg-buttons seg-buttons-wrap">
        <button class="seg-btn ${diff === "all" ? "active" : ""}" data-ha-difficulty="all">Easy + Harder</button>
        <button class="seg-btn ${diff === "easy" ? "active" : ""}" data-ha-difficulty="easy">Easy</button>
        <button class="seg-btn ${diff === "hard" ? "active" : ""}" data-ha-difficulty="hard">Harder</button>
      </div>
    </div>
    <label class="ha-close-setting" for="ha-accept-close">
      <input type="checkbox" id="ha-accept-close" ${acceptClose ? "checked" : ""}>
      Accept close answers
    </label>`;
}

function hiddenArtistSettingsLabel(room) {
  const s = room.settings || {};
  const timer = s.timerSeconds ? `${s.timerSeconds}s` : "timer off";
  const rounds = Number(s.roundCount || 0) > 0 ? `${s.roundCount} rounds` : `${s.turnsPerPlayer === 2 ? "2×" : "1×"} each`;
  const diff = s.difficulty === "easy" ? "Easy" : s.difficulty === "hard" ? "Harder" : "Mixed";
  const theme = room.themePacks?.find((pack) => pack.id === (s.themePack || "classic"))?.label;
  return [rounds, timer, diff, theme].filter(Boolean).join(" · ");
}

function bindHiddenArtistLobbyEvents() {
  document.getElementById("ha-accept-close")?.addEventListener("change", (event) => {
    sendAction({ type: "update_settings", acceptCloseAnswers: event.target.checked });
  });
  document.querySelectorAll("[data-ha-turns]").forEach((btn) => {
    btn.addEventListener("click", () =>
      sendAction({ type: "update_settings", turnsPerPlayer: Number(btn.dataset.haTurns) })
    );
  });
  document.querySelectorAll("[data-ha-difficulty]").forEach((btn) => {
    btn.addEventListener("click", () =>
      sendAction({ type: "update_settings", difficulty: btn.dataset.haDifficulty })
    );
  });
}

// --- Play Views ---
function renderHiddenArtistTopRow(room, role) {
  const ha = room.hiddenArtist || {};
  const isDraw = ha.step === "draw" && room.phase === "writing";
  const total = Math.max(room.round, ha.totalRounds || room.round || 1);
  let clueHtml = `<span class="ha-clue-wait">Picking a word…</span>`;
  if (isDraw) {
    if (role === "artist") {
      clueHtml = `<span class="ha-clue-word" aria-label="Draw ${esc(ha.secretWord)}">Draw: <strong>${esc(ha.secretWord)}</strong></span>`;
    } else {
      const pattern = ha.wordPattern ? `<span class="ha-pattern">(${esc(ha.wordPattern)})</span>` : "";
      clueHtml = `<span class="ha-clue-mask" aria-label="Hidden word">${esc(ha.maskedWord || "")} ${pattern}</span>`;
    }
  } else if (room.phase !== "writing") {
    clueHtml = `<span class="ha-clue-word">The word was <strong>${esc(ha.result?.word || ha.secretWord || "")}</strong></span>`;
  }
  const timerHtml =
    room.roundEndsAt && isDraw
      ? `<span id="timer-num" class="ha-timer-num">${room.settings.timerSeconds}s</span>`
      : "";
  return `
    <div class="ha-top-row">
      <span class="ha-round-tag">R${room.round}/${total}</span>
      <div class="ha-clue-slot">${clueHtml}</div>
      ${timerHtml}
    </div>
    ${
      room.roundEndsAt && isDraw
        ? `<div class="timer-bar ha-timer-bar"><div id="timer-fill" class="timer-fill" style="width:100%"></div></div>`
        : ""
    }`;
}

function renderHiddenArtistCanvas(interactive) {
  return `
    <div class="ha-canvas-frame">
      <canvas
        id="ha-canvas"
        class="ha-canvas ${interactive ? "ha-canvas-artist" : ""}"
        width="${HA_CANVAS_W}"
        height="${HA_CANVAS_H}"
        aria-label="${interactive ? "Drawing canvas. Use your finger or mouse to draw." : "Live drawing canvas"}"
      ></canvas>
    </div>`;
}

function renderHiddenArtistToolbar(room) {
  const ha = room.hiddenArtist || {};
  const colors = Array.isArray(ha.colors) && ha.colors.length ? ha.colors : Object.keys(HA_COLOR_NAMES);
  const sizes = Array.isArray(ha.brushSizes) && ha.brushSizes.length ? ha.brushSizes : [5, 14];
  return `
    <div class="ha-toolbar" role="toolbar" aria-label="Drawing tools">
      <div class="ha-palette">
        ${colors
          .map((hex) => {
            const active = hex === haBrushColor;
            const label = HA_COLOR_NAMES[hex] || hex;
            return `<button type="button" class="ha-swatch ${active ? "active" : ""}" data-ha-color="${esc(hex)}" aria-label="${esc(label)} brush" aria-pressed="${active ? "true" : "false"}" style="background:${esc(hex)}"><span class="ha-swatch-check" aria-hidden="true">✓</span></button>`;
          })
          .join("")}
      </div>
      <div class="ha-tools-row">
        <div class="ha-size-group">
          <button type="button" class="btn btn-ghost ha-tool-btn ha-size-btn ${haBrushSize === sizes[0] ? "active" : ""}" data-ha-size="${sizes[0]}" aria-label="Thin brush" aria-pressed="${haBrushSize === sizes[0] ? "true" : "false"}">
            <span class="ha-dot ha-dot-sm" aria-hidden="true"></span> Thin
          </button>
          <button type="button" class="btn btn-ghost ha-tool-btn ha-size-btn ${haBrushSize === sizes[1] ? "active" : ""}" data-ha-size="${sizes[1]}" aria-label="Thick brush" aria-pressed="${haBrushSize === sizes[1] ? "true" : "false"}">
            <span class="ha-dot ha-dot-lg" aria-hidden="true"></span> Thick
          </button>
        </div>
        <div class="ha-action-group">
          <button type="button" id="btn-ha-undo" class="btn btn-ghost ha-tool-btn" ${haStrokes.length ? "" : "disabled"}>Undo</button>
          <button type="button" id="btn-ha-clear" class="btn btn-coral ha-tool-btn">Clear</button>
        </div>
      </div>
      <div id="ha-limit-notice" class="ha-limit-notice ${haLimitReached ? "" : "hidden"}" role="status" aria-live="polite">${haLimitReached ? esc(haLimitMessage(haLimitReason)) : ""}</div>
    </div>`;
}

function renderHiddenArtistPick(room, role) {
  const ha = room.hiddenArtist || {};
  if (role === "artist") {
    const choices = ha.wordChoices || [];
    return `
      ${renderHiddenArtistTopRow(room, role)}
      <div class="cue-card ha-pick-card">
        <div class="cue-card-eyebrow">Your turn to draw</div>
        <h2>Pick Word</h2>
        <p class="ha-note">Choose one secret word. Only you will see it.</p>
        <div class="ha-choice-grid">
          ${choices
            .map(
              (c, idx) => `
            <button type="button" class="btn ${idx === 0 ? "btn-gold" : "btn-ghost"} ha-choice-btn" data-ha-pick="${idx}">
              <span>${esc(c.word)}</span>
              <span class="ha-diff-tag">${c.difficulty === "hard" ? "Harder" : "Easy"}</span>
            </button>`
            )
            .join("")}
        </div>
      </div>`;
  }
  return `
    ${renderHiddenArtistTopRow(room, role)}
    <div class="cue-card ha-wait-card">
      <div class="cue-card-eyebrow">Round ${room.round}</div>
      <h2>Waiting for ${esc(ha.artistName || "the artist")} to pick a word…</h2>
      <p class="ha-note">Get ready to shout out your guesses!</p>
    </div>`;
}

function renderHiddenArtistFeedbackHtml(ha) {
  const fb = ha.myFeedback;
  if (!fb) return "";
  if (fb.status === "correct") {
    return `<div class="ha-feedback ha-feedback-win" role="status">🎉 You got it! +${fb.points} pts</div>`;
  }
  if (fb.status === "almost") {
    return `<div class="ha-feedback ha-feedback-almost" role="status">🔥 Almost! “${esc(fb.guess)}” is super close.</div>`;
  }
  if (fb.status === "wrong" && fb.guess) {
    return `<div class="ha-feedback ha-feedback-wrong" role="status">Not “${esc(fb.guess)}” — keep trying!</div>`;
  }
  return "";
}

function renderHiddenArtistFeedHtml(ha) {
  const feed = Array.isArray(ha.guessFeed) ? ha.guessFeed : [];
  if (!feed.length) {
    return `<p class="ha-feed-empty">Guesses will appear here.</p>`;
  }
  return feed
    .slice()
    .reverse()
    .map((entry) =>
      entry.kind === "solved"
        ? `<div class="ha-feed-item ha-feed-solved"><span>✓ <strong>${esc(entry.name)}</strong> got it!</span><span class="delta-pill plus3">+${entry.points}</span></div>`
        : `<div class="ha-feed-item"><span class="ha-feed-guess"><span class="ha-feed-dot" style="background:${esc(entry.color)}" aria-hidden="true"></span><span class="ha-feed-name">${esc(entry.name)}:</span> <span>${esc(entry.text)}</span></span></div>`
    )
    .join("");
}

function renderHiddenArtistDrawMain(room, role) {
  const ha = room.hiddenArtist || {};
  if (role === "artist") {
    return `
      ${renderHiddenArtistTopRow(room, role)}
      <div class="ha-stage-draw ha-stage-artist">
        <aside class="ha-feed-panel ha-artist-feed">
          <div class="status-header"><span>LIVE GUESSES</span><span id="ha-feed-count">${(ha.solvedIds || []).length} solved</span></div>
          <div id="ha-feed" class="ha-feed">${renderHiddenArtistFeedHtml(ha)}</div>
        </aside>
        <div class="ha-canvas-col">
          ${renderHiddenArtistCanvas(true)}
          ${renderHiddenArtistToolbar(room)}
        </div>
      </div>`;
  }
  if (role === "guesser") {
    const solvedHtml = ha.mySolved
      ? `<div id="ha-feedback" class="ha-feedback ha-feedback-win" role="status">🎉 You got it! Waiting for the round to finish…</div>`
      : `
        <div id="ha-feedback">${renderHiddenArtistFeedbackHtml(ha)}</div>
        <form id="ha-guess-form" class="ha-guess-form">
          <input id="ha-guess-input" class="text-input ha-guess-input" type="text" maxlength="36" placeholder="Type your guess…" aria-label="Type your guess" autocomplete="off" autocapitalize="none" enterkeyhint="send" />
          <button type="submit" class="btn btn-gold ha-send-btn">Send Guess</button>
        </form>`;
    return `
      ${renderHiddenArtistTopRow(room, role)}
      <div class="ha-stage-draw">
        <div class="ha-canvas-col">
          ${renderHiddenArtistCanvas(false)}
          ${solvedHtml}
        </div>
        <aside class="ha-feed-panel ha-desktop-only">
          <div class="status-header"><span>LIVE GUESSES</span><span id="ha-feed-count">${(ha.solvedIds || []).length} solved</span></div>
          <div id="ha-feed" class="ha-feed">${renderHiddenArtistFeedHtml(ha)}</div>
        </aside>
      </div>`;
  }
  // TV / Host display
  return `
    ${renderHiddenArtistTopRow(room, role)}
    <div class="ha-stage-draw ha-stage-tv">
      <div class="ha-canvas-col">
        ${renderHiddenArtistCanvas(false)}
      </div>
      <aside class="ha-feed-panel">
        <div class="status-header"><span>LIVE GUESSES</span><span id="ha-feed-count">${(ha.solvedIds || []).length} / ${Math.max(1, room.players.length - 1)} solved</span></div>
        <div id="ha-feed" class="ha-feed">${renderHiddenArtistFeedHtml(ha)}</div>
      </aside>
    </div>`;
}

function renderHiddenArtistGuessHistory(room) {
  const ha = room.hiddenArtist || {};
  const history = ha.guessHistory || [];
  if (!history.length) return '<p class="ha-feed-empty">No guesses to show.</p>';
  const eligible = new Set(room.players.map((player) => player.id));
  const solved = new Set(ha.solvedIds || []);
  const renderGuess = (group, guess) => {
    const countButton = guess.status === "missed" && room.isHost &&
      eligible.has(group.playerId) && !solved.has(group.playerId)
      ? `<button class="btn btn-ghost ha-count-guess" data-ha-count-guess="${guess.seq}" data-ha-guesser="${esc(group.playerId)}" aria-label="Count ${esc(group.name)}’s guess: ${esc(guess.text)}">Count it</button>`
      : "";
    const status = guess.status === "correct" ? "✓ Correct" : guess.status === "counted" ? "✓ Counted" : "";
    return `<div class="ha-feed-item ${status ? "ha-feed-solved" : ""}">
      <span>${esc(guess.text)}</span>
      ${status ? `<strong>${status}</strong>` : countButton}
    </div>`;
  };
  return `<div class="ha-feed ha-guess-history" role="region" tabindex="0" aria-label="Guess history">
    ${history.map((group) => {
      const older = group.guesses.slice(0, -3);
      const recent = group.guesses.slice(-3);
      return `<section class="ha-guess-group">
        <h3>${esc(group.name)}</h3>
        ${older.length ? `<details id="ha-older-${esc(group.playerId)}">
          <summary>Show ${older.length} earlier ${older.length === 1 ? "guess" : "guesses"}</summary>
          ${older.map((guess) => renderGuess(group, guess)).join("")}
        </details>` : ""}
        ${recent.map((guess) => renderGuess(group, guess)).join("")}
      </section>`;
    }).join("")}
  </div>`;
}

function renderHiddenArtistRevealMain(room) {
  const ha = room.hiddenArtist || {};
  const res = ha.result || {};
  const solved = Array.isArray(res.solved) ? res.solved : [];
  const summary = solved.length
    ? `${solved.length} player${solved.length === 1 ? "" : "s"} guessed it! ${esc(res.artistName || "The artist")} earned <strong>+${res.artistPoints || 0}</strong>.`
    : `Nobody guessed it this time. Nice try, ${esc(res.artistName || "artist")}!`;
  return `
    ${renderHiddenArtistTopRow(room, haRole(room))}
    <div class="ha-reveal-grid">
      <div class="ha-canvas-col">
        ${renderHiddenArtistCanvas(false)}
      </div>
      <div class="ha-reveal-card">
        <h2 class="ha-reveal-word">Guesses</h2>
        <p class="ha-summary">${summary}</p>
        ${renderHiddenArtistGuessHistory(room)}
        ${
          !ha.guessHistory?.length && solved.length
            ? `<div class="ha-solved-list">${solved
                .map(
                  (s) =>
                    `<div class="ha-feed-item ha-feed-solved"><span>✓ <strong>${esc(s.name)}</strong></span><span class="delta-pill plus3">+${s.points}</span></div>`
                )
                .join("")}</div>`
            : ""
        }
      </div>
    </div>`;
}

function renderHiddenArtistSide(room) {
  const ha = room.hiddenArtist || {};
  const writing = room.phase === "writing";
  const isDraw = writing && ha.step === "draw";
  if (!writing) {
    const isLast = room.phase === "reveal";
    return `
      <div class="ha-round-scores" role="region" tabindex="0" aria-label="Scores">${renderLeaderboard(room)}</div>
      <div class="host-controls ${room.isHost ? "ha-reveal-actions" : ""}">
        ${
          room.isHost
            ? `<button id="btn-ha-next" class="btn btn-gold btn-lg">${isLast ? "Show Final Scores" : "Next Artist"}</button>`
            : `<span class="pill pill-round">Waiting for host…</span>`
        }
      </div>`;
  }
  const guessers = room.players.filter((p) => p.id !== ha.artistId);
  const solvedCount = (ha.solvedIds || []).length;
  const hostBar = room.isHost
    ? `<div class="host-controls">
        <button type="button" id="btn-ha-skip" class="btn btn-ghost">Skip Word</button>
        ${isDraw ? `<button type="button" id="btn-ha-host-clear" class="btn btn-ghost">Clear Drawing</button>` : ""}
        ${
          ha.step === "pick"
            ? `<button type="button" id="btn-ha-pass" class="btn btn-ghost">Next Artist</button>`
            : `<button type="button" id="btn-ha-reveal" class="btn btn-gold">Reveal Word</button>`
        }
      </div>`
    : "";
  const statusHtml = isDraw
    ? `<div class="status-strip">
        <div class="status-header"><span>GUESSING</span><span>${solvedCount} / ${guessers.length} solved</span></div>
        <div class="player-grid">
          ${room.players
            .map((p) => {
              const isArt = p.id === ha.artistId;
              const solved = (ha.solvedIds || []).includes(p.id);
              return `
                <div class="player-chip ${solved ? "locked" : ""} ${p.connected ? "" : "disconnected"}">
                  <div class="avatar-dot" style="background:${esc(p.color)}">${esc(initials(p.name))}</div>
                  <div class="player-meta">
                    <div class="player-name">${esc(p.name)}</div>
                    <div class="player-sub">${isArt ? "Drawing 🎨" : solved ? "Got it! ✓" : "Guessing…"}</div>
                  </div>
                </div>`;
            })
            .join("")}
        </div>
      </div>`
    : "";
  return `${hostBar}${statusHtml}`;
}

// --- Stroke upload batching (single request in flight, coalesces pending points) ---
function haFlushPendingPoints(forceCommit) {
  if (forceCommit) {
    haCommitPendingStroke();
  }
  if (haUploadInFlight) return;
  haPumpUploads();
}

function haScheduleFlush(delayMs = HA_FLUSH_MS) {
  if (haUploadInFlight || haFlushTimer) return;
  haFlushTimer = setTimeout(() => {
    haFlushTimer = null;
    haPumpUploads();
  }, delayMs);
}

function haPointerToCanvas(canvas, evt) {
  const rect = canvas.getBoundingClientRect();
  const clientX = evt.touches ? evt.touches[0].clientX : evt.clientX;
  const clientY = evt.touches ? evt.touches[0].clientY : evt.clientY;
  // Account for object-fit: contain letterboxing if the element box deviates from 4:3.
  const targetRatio = HA_CANVAS_W / HA_CANVAS_H;
  const rectRatio = rect.width / Math.max(1, rect.height);
  let drawW = rect.width;
  let drawH = rect.height;
  let offsetX = 0;
  let offsetY = 0;
  if (rectRatio > targetRatio) {
    drawW = rect.height * targetRatio;
    offsetX = (rect.width - drawW) / 2;
  } else if (rectRatio < targetRatio) {
    drawH = rect.width / targetRatio;
    offsetY = (rect.height - drawH) / 2;
  }
  const x = Math.round(((clientX - rect.left - offsetX) / Math.max(1, drawW)) * HA_CANVAS_W);
  const y = Math.round(((clientY - rect.top - offsetY) / Math.max(1, drawH)) * HA_CANVAS_H);
  return [Math.max(0, Math.min(HA_CANVAS_W, x)), Math.max(0, Math.min(HA_CANVAS_H, y))];
}

function haEnsureWindowListeners() {
  if (haWindowListenersBound) return;
  haWindowListenersBound = true;
  if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
    const globalEndStroke = (e) => {
      if (haActivePointerId === null && !haActiveStrokeId) return;
      const disconnected = Boolean(haBoundCanvas && haBoundCanvas.isConnected === false);
      const hasPid = e && e.pointerId !== undefined && e.pointerId !== null;
      if (!disconnected && hasPid && e.pointerId !== haActivePointerId) return;
      haResetActiveStroke(true);
    };
    window.addEventListener("pointerup", globalEndStroke);
    window.addEventListener("pointercancel", globalEndStroke);
    window.addEventListener("blur", () => {
      if (haActivePointerId !== null || haActiveStrokeId) {
        haResetActiveStroke(true);
      }
    });
  }
  if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
    document.addEventListener("visibilitychange", () => {
      if (document.hidden && (haActivePointerId !== null || haActiveStrokeId)) {
        haResetActiveStroke(true);
      }
    });
  }
}

function bindHiddenArtistCanvas(canvas) {
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  haEnsureWindowListeners();
  if (haBoundCanvas && haBoundCanvas !== canvas) {
    haResetActiveStroke(true);
  }
  haBoundCanvas = canvas;
  if (haBoundCanvases.has(canvas)) return;
  haBoundCanvases.add(canvas);

  const stopTouchScroll = (e) => e.preventDefault();
  canvas.addEventListener("touchstart", stopTouchScroll, { passive: false });
  canvas.addEventListener("touchmove", stopTouchScroll, { passive: false });

  canvas.addEventListener("pointerdown", (e) => {
    if (haBoundCanvas && haBoundCanvas !== canvas) return;
    if (haBoundCanvas && haBoundCanvas.isConnected === false) {
      haResetActiveStroke(true);
      haBoundCanvas = canvas;
    }
    if (e.button !== undefined && e.button !== 0 && e.pointerType === "mouse") return;
    if (haActivePointerId !== null || e.isPrimary === false) return;
    e.preventDefault();
    if (haStrokes.length >= haMaxStrokes) {
      haNotifyLimit("strokes");
      return;
    }
    if (haTotalPoints() >= haMaxPoints) {
      haNotifyLimit("points");
      return;
    }
    haActivePointerId = e.pointerId !== undefined ? e.pointerId : 0;
    try {
      canvas.setPointerCapture(e.pointerId);
    } catch {}
    const [x, y] = haPointerToCanvas(canvas, e);
    haCommitPendingStroke();
    haStrokeCounter += 1;
    haActiveStrokeId = `s-${Date.now().toString(36)}-${haStrokeCounter}`;
    haLastLocalPt = [x, y];
    const stroke = { id: haActiveStrokeId, color: haBrushColor, size: haBrushSize, pts: [x, y] };
    haStrokes.push(stroke);
    haPendingStroke = { strokeId: haActiveStrokeId, color: haBrushColor, size: haBrushSize, pts: [x, y] };
    haDrawSegment(ctx, stroke, 0);
    haUpdateToolbarState();
    haScheduleFlush();
  });

  canvas.addEventListener("pointermove", (e) => {
    if (haBoundCanvas !== canvas) return;
    const pid = e.pointerId !== undefined ? e.pointerId : 0;
    if (!haActiveStrokeId || pid !== haActivePointerId) return;
    e.preventDefault();
    if (haTotalPoints() >= haMaxPoints) {
      haNotifyLimit("points");
      haResetActiveStroke(true);
      return;
    }
    const [x, y] = haPointerToCanvas(canvas, e);
    if (haLastLocalPt) {
      const dx = x - haLastLocalPt[0];
      const dy = y - haLastLocalPt[1];
      if (dx * dx + dy * dy < HA_MIN_MOVE_PX * HA_MIN_MOVE_PX) return;
    }
    haLastLocalPt = [x, y];
    const stroke = haStrokes[haStrokes.length - 1];
    if (!stroke || stroke.id !== haActiveStrokeId) return;
    const prevLen = stroke.pts.length;
    stroke.pts.push(x, y);
    if (haPendingStroke && haPendingStroke.strokeId === haActiveStrokeId) {
      haPendingStroke.pts.push(x, y);
    } else {
      haPushStrokeOp(haActiveStrokeId, stroke.color, stroke.size, [x, y]);
    }
    haDrawSegment(ctx, stroke, Math.max(0, prevLen - 2));
    if (haTotalPoints() >= haMaxPoints) {
      haNotifyLimit("points");
      haResetActiveStroke(true);
      return;
    }
    haScheduleFlush();
  });

  const endStroke = (e) => {
    if (haBoundCanvas !== canvas) return;
    if (haActivePointerId === null && !haActiveStrokeId) return;
    const hasPid = e && e.pointerId !== undefined && e.pointerId !== null;
    if (hasPid && e.pointerId !== haActivePointerId) return;
    haResetActiveStroke(true);
  };
  canvas.addEventListener("pointerup", endStroke);
  canvas.addEventListener("pointercancel", endStroke);
  canvas.addEventListener("lostpointercapture", endStroke);
}

function bindHiddenArtistMain(room) {
  const on = (id, fn) => document.getElementById(id)?.addEventListener("click", fn);
  document.querySelectorAll("[data-ha-pick]").forEach((btn) => {
    btn.addEventListener("click", () => {
      sendAction({ type: "ha_pick_word", index: Number(btn.dataset.haPick) });
    });
  });

  document.querySelectorAll("[data-ha-count-guess]").forEach((button) => {
    button.addEventListener("click", () => sendAction({
      type: "ha_count_guess",
      playerId: button.dataset.haGuesser,
      guessSeq: Number(button.dataset.haCountGuess),
      round: room.round,
    }));
  });

  const role = haRole(room);
  const canvas = document.getElementById("ha-canvas");
  if (canvas && room.phase === "writing" && room.hiddenArtist?.step === "draw" && role === "artist") {
    bindHiddenArtistCanvas(canvas);
  }

  document.querySelectorAll("[data-ha-color]").forEach((btn) => {
    btn.addEventListener("click", () => {
      haBrushColor = btn.dataset.haColor;
      haUpdateToolbarState();
    });
  });
  document.querySelectorAll("[data-ha-size]").forEach((btn) => {
    btn.addEventListener("click", () => {
      haBrushSize = Number(btn.dataset.haSize);
      haUpdateToolbarState();
    });
  });
  on("btn-ha-undo", () => {
    if (haActiveStrokeId) haCommitPendingStroke();
    haResetActiveStroke(false);
    haQueuedOps.push({ type: "ha_undo" });
    haPumpUploads();
  });
  on("btn-ha-clear", () => {
    haQueueEpoch += 1;
    haRetryCount = 0;
    if (haFlushTimer) {
      clearTimeout(haFlushTimer);
      haFlushTimer = null;
    }
    haPendingStroke = null;
    haResetActiveStroke(false);
    haQueuedOps = [{ type: "ha_clear" }];
    haPumpUploads();
  });

  const input = document.getElementById("ha-guess-input");
  if (input) {
    input.addEventListener("input", () => {
      haDraftGuess = input.value;
    });
  }
  document.getElementById("ha-guess-form")?.addEventListener("submit", (e) => {
    e.preventDefault();
    const field = document.getElementById("ha-guess-input");
    const val = (field?.value || "").trim();
    if (!val) return showToast("Type a guess first.", true);
    haDraftGuess = "";
    if (field) field.value = "";
    sendAction({ type: "submit_answer", answer: val });
  });
}

function bindHiddenArtistSide(room) {
  const on = (id, action) => document.getElementById(id)?.addEventListener("click", () => sendAction(action));
  on("btn-ha-skip", { type: "skip_prompt" });
  on("btn-ha-host-clear", { type: "ha_clear" });
  on("btn-ha-pass", { type: "ha_pass_artist" });
  on("btn-ha-reveal", { type: "reveal_now" });
  on("btn-ha-next", { type: room.phase === "reveal" ? "lock_scores" : "next_round" });
}

// Mounts once per structural view change so live SSE updates never interrupt typing or drawing.
function mountHiddenArtist(root, room) {
  const ha = room.hiddenArtist || {};
  const role = haRole(room);
  const writing = room.phase === "writing";
  const cardKey = [room.code, room.round, ha.artistId, ha.step].join(":");
  const choicesKey = ha.step === "pick" ? (ha.wordChoices || []).map((c) => c.word).join("|") : "";
  const resultsKey = writing ? "" : JSON.stringify([ha.result, ha.guessHistory, room.players.map((p) => p.id)]);
  const mountKey = [cardKey, room.phase, role, Boolean(ha.mySolved), room.isHost, ha.artistName, choicesKey, resultsKey].join(":");

  if (Number(ha.maxStrokes) > 0) haMaxStrokes = Number(ha.maxStrokes);
  if (Number(ha.maxPoints) > 0) haMaxPoints = Number(ha.maxPoints);

  const isNewRound = haCardKey !== cardKey;
  if (isNewRound) {
    haCardKey = cardKey;
    haQueueEpoch += 1;
    haRetryCount = 0;
    haDraftGuess = "";
    haLastFeedbackSeq = 0;
    haResetActiveStroke(false);
    haBoundCanvas = null;
    haPendingStroke = null;
    haQueuedOps = [];
    haNeedsCanvasResync = false;
    haLimitReached = Boolean(ha.limitReached);
    haLimitReason = ha.limitReason || "";
    haLimitNotified = false;
    if (haFlushTimer) {
      clearTimeout(haFlushTimer);
      haFlushTimer = null;
    }
    haStrokes = haCloneStrokes(ha.strokes);
    haLastSeq = Number(ha.strokeSeq || 0);
  } else if (
    haNeedsCanvasResync ||
    (!haActiveStrokeId && !haHasUnsentStrokeOps() && Number(ha.strokeSeq || 0) !== haLastSeq)
  ) {
    haNeedsCanvasResync = false;
    haStrokes = haCloneStrokes(ha.strokes);
    haLastSeq = Number(ha.strokeSeq || 0);
    if (ha.limitReached) {
      haLimitReached = true;
      haLimitReason = ha.limitReason || "";
    } else {
      haResetLimitIfBelow();
    }
  }

  if (haMountKey !== mountKey || !document.getElementById("ha-main")) {
    const canKeepDrawing = writing && ha.step === "draw" && role === "artist";
    if (!isNewRound && (haActiveStrokeId || haActivePointerId !== null)) {
      if (canKeepDrawing) {
        haResetActiveStroke(true);
      } else {
        haClearUnsentStrokes();
        haResetActiveStroke(false);
      }
    }
    haBoundCanvas = null;
    const savedGuess = document.getElementById("ha-guess-input")?.value ?? haDraftGuess;
    const sameRound = haMountKey.startsWith(`${cardKey}:`);
    haMountKey = mountKey;
    const mainHtml = writing
      ? ha.step === "pick"
        ? renderHiddenArtistPick(room, role)
        : renderHiddenArtistDrawMain(room, role)
      : renderHiddenArtistRevealMain(room);
    root.innerHTML = `
      <section class="stage-stack ha-stage ${!writing && room.isHost ? "ha-reveal-host" : ""}">
        <div id="ha-main" class="stage-stack">${mainHtml}</div>
        <div id="ha-side" class="stage-stack"></div>
      </section>`;
    const input = document.getElementById("ha-guess-input");
    if (input && sameRound) input.value = savedGuess;
    bindHiddenArtistMain(room);
    haRepaintCanvas();
    haUpdateToolbarState();
  } else {
    // Update live feed, counter, feedback, and canvas cleanly without disturbing input or active strokes.
    const liveCanvas = document.getElementById("ha-canvas");
    if (haBoundCanvas && liveCanvas && liveCanvas !== haBoundCanvas) {
      haResetActiveStroke(true);
      if (writing && ha.step === "draw" && role === "artist") {
        bindHiddenArtistCanvas(liveCanvas);
      } else {
        haBoundCanvas = null;
      }
    }
    const feedEl = document.getElementById("ha-feed");
    if (feedEl) feedEl.innerHTML = renderHiddenArtistFeedHtml(ha);
    const feedCountEl = document.getElementById("ha-feed-count");
    if (feedCountEl) {
      const solvedCount = (ha.solvedIds || []).length;
      feedCountEl.textContent =
        role === "tv" ? `${solvedCount} / ${Math.max(1, room.players.length - 1)} solved` : `${solvedCount} solved`;
    }
    const fbEl = document.getElementById("ha-feedback");
    if (fbEl && !ha.mySolved) {
      const fbSeq = Number(ha.myFeedback?.seq || 0);
      if (fbSeq !== haLastFeedbackSeq) {
        haLastFeedbackSeq = fbSeq;
        fbEl.innerHTML = renderHiddenArtistFeedbackHtml(ha);
      }
    }
    if (!haActiveStrokeId && liveCanvas) {
      haRepaintCanvas();
      haUpdateToolbarState();
    }
  }

  document.getElementById("ha-side").innerHTML = renderHiddenArtistSide(room);
  bindHiddenArtistSide(room);
}
