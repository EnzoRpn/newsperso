/* newsperso — logique de l'interface */
"use strict";

const TOPIC_COLORS = {
  "Économie": "var(--topic-economie)",
  "Géopolitique & diplomatie": "var(--topic-geopolitique)",
  "Conflits & sécurité": "var(--topic-conflits)",
  "Société": "var(--topic-societe)",
  "Science, tech & climat": "var(--topic-science)",
  "Politique": "var(--topic-politique)",
  "Culture & médias": "var(--topic-culture)",
  "Santé": "var(--topic-sante)",
  "Sport": "var(--topic-sport)",
};

const TOPIC_PALETTE = [
  "#e8b04b", "#5ba8f5", "#6ee7b7", "#f472b6",
  "#a78bfa", "#f87171", "#34d399", "#fbbf24",
];

const TOPIC_ALIASES = {
  "economie": "Économie",
  "géopolitique": "Géopolitique & diplomatie",
  "conflits": "Conflits & sécurité",
  "societe": "Société",
  "science": "Science, tech & climat",
};

function esc(value) {
  const div = document.createElement("div");
  div.textContent = value == null ? "" : String(value);
  // textContent→innerHTML n'échappe ni " ni ' : or esc sert aussi dans des
  // attributs (href, title…) alimentés par des flux externes. Sans cela, un
  // titre contenant " onmouseover=… permettrait de sortir de l'attribut.
  return div.innerHTML.replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

function normalizeTopic(topic) {
  const raw = (topic || "Autre").trim();
  const lower = raw.toLowerCase();
  for (const [needle, canonical] of Object.entries(TOPIC_ALIASES)) {
    if (lower.includes(needle)) return canonical;
  }
  for (const known of Object.keys(TOPIC_COLORS)) {
    if (lower.includes(known.toLowerCase())) return known;
  }
  return raw;
}

function topicColor(topic) {
  if (TOPIC_COLORS[topic]) return TOPIC_COLORS[topic];
  let hash = 0;
  for (const ch of String(topic)) {
    hash = (hash * 31 + ch.codePointAt(0)) >>> 0;
  }
  return TOPIC_PALETTE[hash % TOPIC_PALETTE.length];
}

function frenchDate(isoDate) {
  const months = ["janvier", "février", "mars", "avril", "mai", "juin",
    "juillet", "août", "septembre", "octobre", "novembre", "décembre"];
  const [y, m, d] = isoDate.split("-").map(Number);
  if (!y || !m || !d) return isoDate;
  return `${d} ${months[m - 1]} ${y}`;
}

async function api(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const body = await response.json();
      if (body && body.detail) detail = body.detail;
    } catch (e) { /* corps non JSON */ }
    throw new Error(detail);
  }
  return response.json();
}

/* ---------- Bandeau ---------- */

function showBanner(message, kind) {
  const banner = document.getElementById("banner");
  banner.className = kind === "info" ? "banner info" : "banner";
  banner.textContent = message;
}

function hideBanner() {
  const banner = document.getElementById("banner");
  banner.className = "banner hidden";
  banner.textContent = "";
}

/* ---------- Statut ---------- */

let pollTimer = null;

function setStatusPill(kind, label) {
  const pill = document.getElementById("status-pill");
  pill.className = `status-pill ${kind}`;
  document.getElementById("status-text").textContent = label;
}
async function refreshStatus() {
  let status;
  try {
    status = await api("/api/status");
  } catch (e) {
    setStatusPill("error", "API injoignable");
    return;
  }
  hideBanner();

  if (status.version) {
    const vEl = document.getElementById("app-version");
    if (vEl) vEl.textContent = ` · v${status.version}`;
    if (status.tts) {
      pill.dataset.tts = status.tts.configured ? "on" : "off";
      const ttsLabel = status.tts.configured
        ? `Briefing vocal : actif (${status.tts.voice || "voix configurée"})`
        : "Briefing vocal : inactif (voir TUTORIEL — INSTALL_PIPER=true + --build)";
      pill.title = `newsperso v${status.version} — ${ttsLabel}`;
    }
  }

  if (status.generating) {
    setStatusPill("busy", "Génération en cours…");
  } else if (status.llm && (!status.llm.reachable || !status.llm.model_ready)) {
    setStatusPill("error", "LLM indisponible");
    showBanner(`Synthèse impossible : ${status.llm.detail}`);
  } else if (status.last_error) {
    setStatusPill("error", "Erreur de génération");
    showBanner(`Dernière génération en échec : ${status.last_error}`);
  } else if (status.next_run) {
    const when = new Date(status.next_run);
    const label = isNaN(when)
      ? status.schedule
      : when.toLocaleString("fr-FR", { weekday: "long", hour: "2-digit", minute: "2-digit" });
    setStatusPill("ok", `Prochaine édition : ${label}`);
  } else {
    setStatusPill("ok", `Programmée à ${status.schedule}`);
  }

  const btn = document.getElementById("btn-generate");
  btn.disabled = Boolean(status.generating);
  btn.innerHTML = status.generating
    ? '<span class="spinner"></span><span class="btn-label">Génération…</span>'
    : '<span class="btn-label">Générer maintenant</span>';

  if (status.generating) {
    if (!pollTimer) pollTimer = setInterval(refreshStatus, 2500);
  } else if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
    await refreshEditions();
    await refreshErrors();
  }
}

/* ---------- Journal des erreurs ---------- */

let lastErrors = [];

async function refreshErrors() {
  let errors = [];
  try {
    errors = await api("/api/errors");
  } catch (e) {
    return;
  }
  const panel = document.getElementById("errors-panel");
  const list = document.getElementById("errors-list");
  panel.classList.toggle("hidden", errors.length === 0);
  lastErrors = errors;
  list.innerHTML = errors
    .map(
      (entry, index) => `
      <li>
        <span class="error-date">${esc(entry.created_at.replace("T", " "))}</span>
        ${entry.code ? `<button class="error-code" type="button" data-code="${esc(entry.code)}" title="Cliquez pour copier le code d'erreur">${esc(entry.code)}</button>` : ""}
        <span class="error-message" title="${esc(entry.message || "(message vide — utilisez le rapport)")}">${esc(entry.message || "(message vide — ouvrez le rapport…)")}</span>
        <button class="error-report-btn" type="button" data-error-index="${index}" title="Ouvre le rapport complet, prêt à copier">📄 Rapport…</button>
      </li>`
    )
    .join("");
  list.querySelectorAll(".error-report-btn").forEach((button) => {
    button.addEventListener("click", () => {
      openErrorReport(lastErrors[Number(button.dataset.errorIndex)]);
    });
  });
  list.querySelectorAll(".error-code").forEach((button) => {
    button.addEventListener("click", () => {
      const code = button.dataset.code || "";
      const done = () => {
        button.textContent = "copié ✓";
        setTimeout(() => {
          button.textContent = code;
        }, 1500);
      };
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(code).then(done).catch(() => {});
      } else {
        done();
      }
    });
  });
}

/* ---------- Éditions ---------- */

let editions = [];
let currentEditionId = null;

async function refreshEditions() {
  editions = await api("/api/editions");
  const list = document.getElementById("editions-list");
  list.innerHTML = "";
  document.getElementById("empty-state").classList.toggle("hidden", editions.length > 0);

  for (const edition of editions) {
    const entry = document.createElement("button");
    entry.className = "edition-entry" + (edition.id === currentEditionId ? " active" : "");
    entry.innerHTML = `
      <div class="entry-date">${esc(frenchDate(edition.edition_date))}</div>
      <div class="entry-headline">${esc(edition.headline)}</div>`;
    entry.addEventListener("click", () => selectEdition(edition.id));
    list.appendChild(entry);
  }

  if (editions.length && !editions.some((e) => e.id === currentEditionId)) {
    await selectEdition(editions[0].id);
  } else if (!editions.length) {
    document.getElementById("edition").classList.add("hidden");
  }
}

async function selectEdition(id) {
  currentEditionId = id;
  regionFilter = "Toutes";
  topicFilter = "Tous";
  document.querySelectorAll(".edition-entry").forEach((el) => el.classList.remove("active"));
  const active = [...document.querySelectorAll(".edition-entry")].find(
    (_, index) => editions[index] && editions[index].id === id
  );
  if (active) active.classList.add("active");

  const edition = await api(`/api/editions/${id}`);
  renderEdition(edition);
}

const REGION_ORDER = [
  "France",
  "Europe",
  "Afrique",
  "Asie",
  "Océanie",
  "Amériques",
  "Monde",
];
let regionFilter = "Toutes";
let topicFilter = "Tous";
let lastEdition = null;

function regionCounts(items) {
  const counts = new Map();
  for (const item of items) {
    const region = item.region || "Monde";
    counts.set(region, (counts.get(region) || 0) + 1);
  }
  const known = REGION_ORDER.filter((region) => counts.has(region)).map(
    (region) => ({ region, count: counts.get(region) })
  );
  const extra = [...counts.keys()]
    .filter((region) => !REGION_ORDER.includes(region))
    .map((region) => ({ region, count: counts.get(region) }));
  return known.concat(extra);
}

function topicCounts(items) {
  const counts = new Map();
  for (const item of items) {
    const topic = normalizeTopic(item.topic);
    counts.set(topic, (counts.get(topic) || 0) + 1);
  }
  return [...counts.entries()]
    .sort((a, b) => b[1] - a[1])
    .map(([topic, count]) => ({ topic, count }));
}

const priceFormat = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 2 });
const fxFormat = new Intl.NumberFormat("fr-FR", {
  minimumFractionDigits: 4,
  maximumFractionDigits: 4,
});

function formatIndicatorValue(indicator) {
  if (indicator.kind === "change") return fxFormat.format(indicator.value);
  return priceFormat.format(indicator.value);
}

function sparkline(history) {
  if (!history || history.length < 2) return "";
  const min = Math.min(...history);
  const max = Math.max(...history);
  const range = max - min || 1;
  const points = history
    .map((value, index) => {
      const x = (index / (history.length - 1)) * 100;
      const y = 28 - ((value - min) / range) * 24 + 1;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  const up = history[history.length - 1] >= history[0];
  return `<svg class="sparkline" viewBox="0 0 100 30" preserveAspectRatio="none" aria-hidden="true"><polyline points="${points}" fill="none" stroke="${up ? "var(--ok)" : "var(--danger)"}" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>`;
}

function indicatorCard(indicator) {
  const change =
    indicator.change_pct == null
      ? '<span class="indicator-change">n/d</span>'
      : `<span class="indicator-change ${indicator.change_pct >= 0 ? "up" : "down"}">${
          indicator.change_pct >= 0 ? "▲" : "▼"
        } ${priceFormat.format(Math.abs(indicator.change_pct))} %</span>`;
  return `<div class="indicator-card${chartSymbol === indicator.symbol ? " selected" : ""}" data-symbol="${esc(indicator.symbol)}" title="Cliquer pour afficher le graphique détaillé">
    <span class="indicator-kind">${esc(indicator.kind)}</span>
    <span class="indicator-label" title="${esc(indicator.label)} · source : ${esc(indicator.source || "")}">${esc(indicator.label)}</span>
    <span class="indicator-value" data-count="${indicator.value ?? ""}" data-kind="${esc(indicator.kind || "")}">${formatIndicatorValue(indicator)}</span>
    ${change}
    ${sparkline(indicator.history)}
  </div>`;
}

function indicatorsGrid(indicators) {
  return `<div class="indicators-grid">${indicators.map(indicatorCard).join("")}</div>`;
}

function bigChartSvg(history) {
  const min = Math.min(...history);
  const max = Math.max(...history);
  const range = max - min || 1;
  const width = 560;
  const height = 200;
  const pad = 10;
  const points = history.map((value, index) => {
    const x = pad + (index / (history.length - 1)) * (width - 2 * pad);
    const y = height - pad - ((value - min) / range) * (height - 2 * pad);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  const line = points.join(" ");
  const up = history[history.length - 1] >= history[0];
  const color = up ? "var(--ok)" : "var(--danger)";
  const area = `10,${height - pad} ${line} ${width - pad},${height - pad}`;
  const fill = up ? "rgba(87,196,143,0.10)" : "rgba(232,104,75,0.10)";
  return `<svg class="bigchart" viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" role="img" aria-label="Graphique détaillé"><polygon points="${area}" fill="${fill}" stroke="none"/><polyline points="${line}" fill="none" stroke="${color}" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>`;
}

function variationPercent(history, windowSize) {
  if (!history || history.length < 2) return null;
  const start = history[Math.max(0, history.length - windowSize)];
  const last = history[history.length - 1];
  if (!isFinite(start) || start === 0) return null;
  return ((last - start) / Math.abs(start)) * 100;
}

function chartStatsHtml(history) {
  const week = variationPercent(history, 6);
  const period = variationPercent(history, history.length);
  if (week === null && period === null) return "";
  const fmt = (value) =>
    `${value > 0 ? "+" : ""}${value.toLocaleString("fr-FR", {
      maximumFractionDigits: 2,
    })} %`;
  const parts = [];
  if (week !== null) parts.push(`1 semaine ${fmt(week)}`);
  if (period !== null) parts.push(`sur la période ${fmt(period)}`);
  return `<p class="chart-stats">${esc(parts.join(" · "))}</p>`;
}

function chartDetailHtml(indicator) {
  const history = indicator.history || [];
  if (!history || history.length < 2) {
    return '<div class="chart-detail"><p class="search-empty">Historique insuffisant pour tracer un graphique.</p></div>';
  }
  const dates = indicator.history_dates || [];
  const min = Math.min(...history);
  const max = Math.max(...history);
  const axis = dates.length
    ? `<div class="chart-axis"><span>${esc(dates[0])}</span><span>min ${priceFormat.format(min)} · max ${priceFormat.format(max)}</span><span>${esc(dates[dates.length - 1])}</span></div>`
    : `<div class="chart-axis"><span>min ${priceFormat.format(min)} · max ${priceFormat.format(max)}</span></div>`;
  return `<div class="chart-detail">
    <div class="chart-head">
      <span class="chart-title">${esc(indicator.label)} <span class="chart-kind">${esc(indicator.kind)}</span></span>
      <span class="chart-meta">${esc(indicator.source || "")} · ${history.length} séances</span>
      <button class="chart-close" type="button" title="Fermer le graphique">✕</button>
    </div>
    ${bigChartSvg(history)}
    ${chartStatsHtml(history)}
    ${axis}
  </div>`;
}

function indicatorsHtml(indicators) {
  if (!indicators || !indicators.length) return "";
  return `<section class="indicators">
    <div class="indicators-head">
      <h3>Marchés &amp; indicateurs</h3>
      <p>Données publiques relevées à la génération de l'édition — Banque centrale européenne pour les changes, Stooq pour les indices et matières premières.</p>
    </div>
    ${indicatorsGrid(indicators)}
  </section>`;
}

/* ---------- Terminal : ruban + indicateurs en direct ---------- */

const TAPE_TABS = ["Tous", "Éco", "Marchés", "Géopolitique", "Monde"];
let tapeFilter = "Tous";
let tapeQuery = "";
let lastTape = [];
let lastCalendarEvents = [];
let chartSymbol = null;
let lastLiveIndicators = [];

function relativeTime(iso) {
  if (!iso) return "";
  const then = new Date(iso);
  if (isNaN(then)) return "";
  const minutes = Math.round((Date.now() - then.getTime()) / 60000);
  if (minutes < 1) return "à l'instant";
  if (minutes < 60) return `il y a ${minutes} min`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `il y a ${hours} h`;
  return `il y a ${Math.round(hours / 24)} j`;
}

function renderTape(items) {
  const tape = document.getElementById("tape");
  if (!items || !items.length) {
    tape.classList.add("hidden");
    tape.innerHTML = "";
    return;
  }
  tape.classList.remove("hidden");
  const links = items
    .map(
      (item) =>
        `<a class="tape-item" href="${esc(item.url)}" target="_blank" rel="noopener noreferrer"><span class="tape-source">${esc(item.source)}</span>${esc(item.title)}</a>`
    )
    .join("");
  tape.innerHTML = `<div class="tape-track">${links}${links}</div>`;
}

function renderLiveIndicators(indicators) {
  const zone = document.getElementById("indicators-live");
  if (!indicators || !indicators.length) {
    zone.classList.add("hidden");
    zone.innerHTML = "";
    return;
  }
  indicators = applyWallOrder(indicators);
  lastLiveIndicators = indicators;
  zone.classList.remove("hidden");
  const selected = chartSymbol
    ? indicators.find((candidate) => candidate.symbol === chartSymbol)
    : null;
  zone.innerHTML = `<div class="indicators-head">
      <h3>Marchés en direct</h3>
      <p>Changes (Banque centrale européenne), indices et matières premières — actualisation automatique chaque minute. Cliquez sur une carte pour le graphique sur un mois.</p>
    </div>
    ${selected ? chartDetailHtml(selected) : ""}
    ${indicatorsGrid(indicators)}
    <div id="watchlist-box" class="watchlist-box"></div>`;
  animateIndicatorValues(zone);
  renderWatchlistForm(zone.querySelector("#watchlist-box"));
  zone.querySelectorAll(".indicator-card").forEach((el) => {
    el.addEventListener("click", () => {
      chartSymbol = chartSymbol === el.dataset.symbol ? null : el.dataset.symbol;
      renderLiveIndicators(lastLiveIndicators);
    });
  });
  attachWallDrag(zone);
  const close = zone.querySelector(".chart-close");
  if (close) {
    close.addEventListener("click", () => {
      chartSymbol = null;
      renderLiveIndicators(lastLiveIndicators);
    });
  }
}

function renderTapeList(items) {
  const zone = document.getElementById("tape-list");
  const searchWrap = document.getElementById("tape-search-wrap");
  if (!items || !items.length) {
    zone.classList.add("hidden");
    zone.innerHTML = "";
    searchWrap.classList.add("hidden");
    return;
  }
  lastTape = items;
  zone.classList.remove("hidden");
  searchWrap.classList.remove("hidden");
  const counts = new Map();
  for (const item of items) {
    const category = item.category || "Monde";
    counts.set(category, (counts.get(category) || 0) + 1);
  }
  const tabs = TAPE_TABS.map((label) => {
    const count = label === "Tous" ? items.length : counts.get(label) || 0;
    return `<button class="region-tab tape-tab${tapeFilter === label ? " active" : ""}" data-cat="${esc(label)}">${esc(label)} <span class="tab-count">${count}</span></button>`;
  }).join("");
  const needle = tapeQuery.trim().toLowerCase();
  const visible = items.filter(
    (item) => tapeFilter === "Tous" || (item.category || "Monde") === tapeFilter
  ).filter(
    (item) =>
      !needle ||
      String(item.title || "").toLowerCase().includes(needle) ||
      String(item.source || "").toLowerCase().includes(needle)
  );
  // Les titres repris par plusieurs rédactions remontent en tête du fil.
  const ranked = [...visible].sort(
    (a, b) =>
      ((b.sources_count || 1) >= 2 ? 1 : 0) - ((a.sources_count || 1) >= 2 ? 1 : 0)
  );
  const entries = ranked
    .slice(0, 30)
    .map(
      (item) => `<li class="tape-entry${isFavorite(item.url) ? " fav-on" : ""}"><a href="${esc(item.url)}" target="_blank" rel="noopener noreferrer">
          <span class="tape-source">${esc(item.source)}</span>
          <span class="tape-title">${esc(item.title)}</span>
          ${(item.sources_count || 1) > 1 ? `<span class="tape-x" title="Repris par ${esc(String(item.sources_count))} rédactions">×${esc(String(item.sources_count))}</span>` : ""}
          <span class="tape-cat">${esc(item.category || "Monde")}</span>
          <span class="tape-time">${esc(relativeTime(item.published_at))}</span>
        </a><button class="fav-btn" type="button" data-fav="${esc(item.url)}" title="${isFavorite(item.url) ? "Retirer des favoris" : "À lire plus tard (favoris)"}">★</button></li>`
    )
    .join("");
  zone.innerHTML = `<div class="indicators-head">
      <h3>Fil marchés &amp; monde</h3>
      <p>Derniers titres des rédactions suivies, rafraîchis automatiquement — sans synthèse, source cliquable.</p>
    </div>
    <nav class="region-tabs tape-tabs" aria-label="Filtrer le fil">${tabs}</nav>
    ${entries
      ? `<ul class="tape-entries">${entries}</ul>`
      : '<p class="search-empty">Aucun titre dans cette catégorie pour le moment.</p>'}`;
  zone.querySelectorAll(".tape-tab").forEach((el) => {
    el.addEventListener("click", () => {
      tapeFilter = el.dataset.cat;
      renderTapeList(lastTape);
    });
  });
  zone.querySelectorAll(".fav-btn").forEach((btn) => {
    btn.addEventListener("click", (event) => {
      event.preventDefault();
      const item = (lastTape || []).find((row) => row.url === btn.dataset.fav);
      toggleFavorite(btn.dataset.fav, item ? item.title : btn.dataset.fav, item ? item.source : "");
    });
  });
}

function eventTime(event) {
  if (event.datetime_iso) {
    const when = new Date(event.datetime_iso);
    if (!isNaN(when)) {
      return when.toLocaleString("fr-FR", {
        weekday: "short",
        day: "numeric",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
      });
    }
  }
  return event.time_label || "horaire à confirmer";
}

function impactClass(impact) {
  const known = ["high", "medium", "low", "holiday"];
  const lower = String(impact || "").toLowerCase();
  return known.includes(lower) ? lower : "low";
}

function renderCalendar(events) {
  const zone = document.getElementById("calendar-panel");
  if (!events || !events.length) {
    zone.classList.add("hidden");
    zone.innerHTML = "";
    return;
  }
  zone.classList.remove("hidden");
  const rows = events
    .map((event) => {
      const data = [
        event.forecast ? `Prévision : ${event.forecast}` : "",
        event.previous ? `Précédent : ${event.previous}` : "",
      ]
        .filter(Boolean)
        .join(" · ");
      return `<li title="${esc(data || "Pas de consensus disponible")}">
          <span class="impact impact-${impactClass(event.impact)}">${esc(event.impact || "n/d")}</span>
          <span class="event-when">${esc(eventTime(event))}</span>
          <span class="event-country">${esc(event.country)}</span>
          ${
            event.url
              ? `<a href="${esc(event.url)}" target="_blank" rel="noopener noreferrer">${esc(event.title)}</a>`
              : `<span class="event-title">${esc(event.title)}</span>`
          }
        </li>`;
    })
    .join("");
  zone.innerHTML = `<div class="indicators-head">
      <h3>Échéances économiques de la semaine</h3>
      <p>Décisions de banques centrales, inflation, emploi… — heure de Paris, survolez une ligne pour le consensus. Actualisé avec le fil.</p>
    </div>
    <ul class="calendar-entries">${rows}</ul>`;
}

function parisDayKey(iso) {
  const when = new Date(iso);
  if (isNaN(when)) return "";
  return when.toLocaleDateString("fr-FR", { timeZone: "Europe/Paris" });
}

function countdownLabel(targetMs, nowMs) {
  const minutes = Math.max(0, Math.round((targetMs - nowMs) / 60000));
  const hours = Math.floor(minutes / 60);
  if (hours >= 24) {
    const days = Math.floor(hours / 24);
    return `dans ${days} j ${hours % 24} h`;
  }
  if (hours > 0) return `dans ${hours} h ${String(minutes % 60).padStart(2, "0")}`;
  return `dans ${minutes} min`;
}

let agendaInterval = null;

function renderAgendaToday(events) {
  const zone = document.getElementById("agenda-today");
  if (agendaInterval) {
    clearInterval(agendaInterval);
    agendaInterval = null;
  }
  const today = new Date().toLocaleDateString("fr-FR", { timeZone: "Europe/Paris" });
  // Fenêtre glissante : les échéances du jour restent affichées même passées,
  // et une échéance imminente après minuit (ex. 00 h 30 alors qu'il est 22 h 30)
  // ne doit jamais disparaître du bandeau ni du compte à rebours.
  const nowMs = Date.now();
  const horizonMs = nowMs + 24 * 3600 * 1000;
  const todayEvents = (events || []).filter((event) => {
    if (!event.datetime_iso) return false;
    const when = new Date(event.datetime_iso);
    if (isNaN(when) || when.getTime() > horizonMs) return false;
    return when.getTime() >= nowMs || parisDayKey(event.datetime_iso) === today;
  });
  if (!todayEvents.length) {
    zone.classList.add("hidden");
    zone.innerHTML = "";
    return;
  }
  zone.classList.remove("hidden");
  const chips = todayEvents
    .map((event) => {
      const when = new Date(event.datetime_iso);
      const hour = isNaN(when)
        ? "—"
        : when.toLocaleTimeString("fr-FR", {
            timeZone: "Europe/Paris",
            hour: "2-digit",
            minute: "2-digit",
          });
      return `<span class="agenda-chip"><span class="impact impact-${impactClass(event.impact)}">${esc(event.impact || "n/d")}</span><strong>${esc(hour)}</strong> ${esc(event.title)} <em>(${esc(event.country)})</em></span>`;
    })
    .join("");
  const nextHigh = todayEvents
    .map((event) => ({ event, when: new Date(event.datetime_iso).getTime() }))
    .filter(
      (row) =>
        !isNaN(row.when) &&
        impactClass(row.event.impact) === "high" &&
        row.when > Date.now()
    )
    .sort((a, b) => a.when - b.when)[0];
  const countdownText = nextHigh
    ? `Prochain événement majeur ${countdownLabel(nextHigh.when, Date.now())} : ${esc(nextHigh.event.title)}`
    : "Événements majeurs du jour : à suivre ci-dessous.";
  zone.innerHTML = `<div class="indicators-head">
      <h3>Échéances du jour</h3>
      <p id="agenda-countdown">${countdownText}</p>
    </div>
    <div class="agenda-chips">${chips}</div>`;
  if (nextHigh) {
    agendaInterval = setInterval(() => {
      const label = document.getElementById("agenda-countdown");
      if (!label) return;
      label.textContent = `Prochain événement majeur ${countdownLabel(nextHigh.when, Date.now())} : ${nextHigh.event.title}`;
    }, 60000);
  }
}

function agendaHtml(events) {
  if (!events || !events.length) return "";
  const rows = events
    .map((event) => {
      const when = new Date(event.when || event.datetime_iso || "");
      const hour = isNaN(when)
        ? "horaire à confirmer"
        : when.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
      const day = event.day_offset === 1 ? "demain" : "aujourd'hui";
      const data = [
        event.forecast ? `Prévision : ${event.forecast}` : "",
        event.previous ? `Précédent : ${event.previous}` : "",
      ]
        .filter(Boolean)
        .join(" · ");
      return `<li title="${esc(data || "Pas de consensus disponible")}">
          <span class="impact impact-${impactClass(event.impact)}">${esc(event.impact || "n/d")}</span>
          <span class="event-when">${esc(hour)} · ${esc(day)}</span>
          <span class="event-country">${esc(event.country)}</span>
          ${
            event.url
              ? `<a href="${esc(event.url)}" target="_blank" rel="noopener noreferrer">${esc(event.title)}</a>`
              : `<span class="event-title">${esc(event.title)}</span>`
          }
        </li>`;
    })
    .join("");
  return `<section class="agenda panel-block">
      <div class="indicators-head">
        <h3>Ce que le marché attend aujourd'hui</h3>
        <p>Décisions de banques centrales, inflation, emploi… — heure de Paris, consensus au survol.</p>
      </div>
      <ul class="calendar-entries agenda-entries">${rows}</ul>
    </section>`;
}

async function refreshTerminal() {
  let tape = [];
  let indicators = [];
  let events = [];
  try {
    tape = await api("/api/tape?limit=60");
  } catch (e) { /* ruban indisponible */ }
  try {
    indicators = await api("/api/indicators");
  } catch (e) { /* indicateurs indisponibles */ }
  try {
    events = await api("/api/calendar?limit=40");
  } catch (e) { /* calendrier indisponible */ }
  renderTape(tape);
  renderTapeList(tape);
  renderLiveIndicators(indicators);
  renderCalendar(events);
  renderAgendaToday(events);
  renderDayTimeline(events, tape);
  lastCalendarEvents = events;
  renderMoodBand();
  renderGlobe();
  checkWatchlist(indicators);
  checkHighEventNotifications(events);
  void checkEditionNotification();
}

function barsHtml(rows, colorOf) {
  if (!rows.length) return "";
  const total = rows.reduce((sum, row) => sum + row.count, 0);
  return `<div class="bars">${rows
    .map((row) => {
      const percent = Math.round((row.count / total) * 100);
      return `<div class="bar-row">
        <span class="bar-label">${esc(row.region || row.topic)}</span>
        <span class="bar-track"><span class="bar-fill" style="width:${percent}%;background:${colorOf(row.region || row.topic)}"></span></span>
        <span class="bar-value">${row.count}</span>
      </div>`;
    })
    .join("")}</div>`;
}

const MAP_SHAPES = [
  {
    key: "Amériques",
    polys: [
      "18,38 40,26 78,20 108,30 118,44 100,52 108,64 92,78 74,86 60,74 40,66 26,52",
      "92,96 112,90 126,102 128,124 118,150 106,176 98,188 92,170 88,140 86,112",
    ],
  },
  {
    key: "Europe",
    polys: ["186,34 210,26 232,30 240,42 232,54 216,62 200,66 188,56 182,44"],
  },
  {
    key: "Afrique",
    polys: [
      "186,74 214,68 236,76 244,92 240,112 228,134 214,158 204,168 196,152 188,124 180,96",
    ],
  },
  {
    key: "Asie",
    polys: [
      "240,26 280,18 330,22 368,34 376,52 360,66 340,64 330,80 312,92 294,86 276,70 258,58 244,44",
    ],
  },
  {
    key: "Océanie",
    polys: ["322,132 350,124 372,134 376,152 362,168 338,172 322,160"],
  },
];
const MAP_REGIONS = ["Amériques", "Europe", "France", "Afrique", "Asie", "Océanie"];

function worldMapHtml(items) {
  const counts = new Map();
  for (const item of items) {
    const region = item.region || "Monde";
    if (region === "Monde") continue;
    counts.set(region, (counts.get(region) || 0) + 1);
  }
  if (!counts.size) return "";
  const max = Math.max(1, ...counts.values());
  const shapes = MAP_SHAPES.map((shape) => {
    const count = counts.get(shape.key) || 0;
    const alpha = count === 0 ? 0 : 0.18 + 0.62 * (count / max);
    return shape.polys
      .map(
        (points) =>
          `<polygon points="${points}" fill="rgba(232,176,75,${alpha.toFixed(2)})" stroke="var(--border)" stroke-width="1"><title>${esc(shape.key)} : ${count} information(s)</title></polygon>`
      )
      .join("");
  }).join("");
  const legend = MAP_REGIONS.map((region) => {
    const count = counts.get(region) || 0;
    return `<li><span class="map-dot${count ? " on" : ""}"></span>${esc(region)} <span class="map-count">${count}</span></li>`;
  }).join("");
  return `<section class="worldmap">
    <div class="indicators-head">
      <h3>Carte de l'actualité</h3>
      <p>Intensité de la couverture par zone dans cette édition — le disque marque la France.</p>
    </div>
    <div class="map-wrap">
      <svg class="worldmap-svg" viewBox="0 0 400 210" role="img" aria-label="Carte du monde stylisée de l'actualité">
        ${shapes}
        <circle cx="196" cy="52" r="4" fill="var(--accent)" stroke="var(--bg)" stroke-width="1"><title>France : ${counts.get("France") || 0} information(s)</title></circle>
      </svg>
      <ul class="map-legend">${legend}</ul>
    </div>
  </section>`;
}

function renderEdition(edition) {
  const container = document.getElementById("edition");
  container.classList.remove("hidden");
  lastEdition = edition;

  const regions = regionCounts(edition.items);
  const topics = topicCounts(edition.items);
  const visibleItems = edition.items.filter((item) => {
    const region = item.region || "Monde";
    const topic = normalizeTopic(item.topic);
    return (
      (regionFilter === "Toutes" || region === regionFilter) &&
      (topicFilter === "Tous" || topic === topicFilter)
    );
  });

  const byTopic = new Map();
  for (const item of visibleItems) {
    const topic = normalizeTopic(item.topic);
    if (!byTopic.has(topic)) byTopic.set(topic, []);
    byTopic.get(topic).push(item);
  }

  const essentialItems = edition.essential
    .map((point) => `<li>${esc(point)}</li>`)
    .join("");

  let sections = "";
  for (const [topic, items] of byTopic) {
    const cards = items
      .map(
        (item) => `
        <div class="article-card">
          <div class="card-meta">
            <span class="region-badge" style="border-color:${topicColor(topic)};color:${topicColor(topic)}">${esc(item.region || "Monde")}</span>
          </div>
          <h3 class="article-title" data-item-id="${item.id}" title="Cliquez pour lire l'article détaillé">${esc(item.title)}<span class="expand-mark" aria-hidden="true">＋</span></h3>
          <p>${esc(item.summary)}</p>
          <div class="article-detail hidden" id="detail-${item.id}"></div>
          <p class="source-line">Source : ${
            item.source_url
              ? `<a href="${esc(item.source_url)}" target="_blank" rel="noopener noreferrer">${esc(item.source_name || item.source_url)}</a>`
              : esc(item.source_name || "source inconnue")
          }</p>
        </div>`
      )
      .join("");
    sections += `
      <section class="topic-section">
        <div class="topic-header">
          <span class="topic-chip" style="background:${topicColor(topic)}"></span>
          <h2>${esc(topic)}</h2>
        </div>
        ${cards}
      </section>`;
  }

  const regionTabs = [`<button class="region-tab${regionFilter === "Toutes" ? " active" : ""}" data-region="Toutes">Toutes <span class="tab-count">${edition.items.length}</span></button>`]
    .concat(
      regions.map(
        (entry) =>
          `<button class="region-tab${regionFilter === entry.region ? " active" : ""}" data-region="${esc(entry.region)}">${esc(entry.region)} <span class="tab-count">${entry.count}</span></button>`
      )
    )
    .join("");

  const topicTabs = [`<button class="region-tab topic-tab${topicFilter === "Tous" ? " active" : ""}" data-topic="Tous">Tous <span class="tab-count">${edition.items.length}</span></button>`]
    .concat(
      topics.map(
        (entry) =>
          `<button class="region-tab topic-tab${topicFilter === entry.topic ? " active" : ""}" data-topic="${esc(entry.topic)}">${esc(entry.topic)} <span class="tab-count">${entry.count}</span></button>`
      )
    )
    .join("");

  const filtered = regionFilter !== "Toutes" || topicFilter !== "Tous";
  const emptyFilter =
    filtered && visibleItems.length === 0
      ? '<p class="search-empty">Aucune information pour cette combinaison de filtres dans cette édition.</p>'
      : "";

  container.innerHTML = `
    <header class="edition-header">
      <p class="edition-date">${esc(frenchDate(edition.edition_date))}</p>
      <h1 class="edition-headline">${esc(edition.headline)}</h1>
      <button class="btn-ghost btn-listen" type="button" title="Écouter le briefing (synthèse vocale locale du navigateur)">▶ Écouter le briefing</button>
      <p class="expand-hint">Cliquez sur un titre pour afficher l’article détaillé.</p>
    </header>
    <nav class="region-tabs" aria-label="Filtrer par zone">${regionTabs}</nav>
    <nav class="region-tabs topic-tabs" aria-label="Filtrer par thème">${topicTabs}</nav>
    <div class="stats-panel">
      <div class="stats-group">
        <h4>Répartition par zone</h4>
        ${barsHtml(regionCounts(edition.items), topicColor)}
      </div>
      <div class="stats-group">
        <h4>Répartition par thème</h4>
        ${barsHtml(topicCounts(edition.items), topicColor)}
      </div>
    </div>
    ${agendaHtml(edition.economic_agenda)}
    ${worldMapHtml(edition.items)}
    ${worldRadarHtml(edition.items)}
    ${indicatorsHtml(edition.indicators)}
    <div id="edition-diff" class="edition-diff"></div>
    <div class="essential">
      <h3>L'essentiel</h3>
      <ol>${essentialItems}</ol>
    </div>
    ${emptyFilter}
    ${sections}
    <div class="explain">
      <span class="explain-label">💡 Pour comprendre</span>
      <h2>${esc(edition.explain_title)}</h2>
      <p>${esc(edition.explain_body)}</p>
    </div>
    <footer class="edition-footer">
      <span>Généré via ${esc(edition.provider)} · ${esc(edition.model)}</span>
      <span class="footer-actions">
        <!-- vrai lien target=_blank : les navigateurs ne bloquent jamais une
             navigation déclenchée par un clic utilisateur (un window.open avec
             chaîne de features peut être traité en pop-up et bloqué) -->
        <a class="btn-ghost" href="/api/editions/${edition.id}/print" target="_blank" rel="noopener" title="Ouvre la version imprimable dans un nouvel onglet (PDF via Ctrl+P → « Enregistrer au format PDF »)">🖨 Ouvrir en PDF</a>
        <button class="btn-ghost btn-story" type="button" title="Feuilleter l'édition un sujet à la fois (flèches ← →, Échap pour quitter)">🎞 Mode récit</button>
        <a href="/api/editions/${edition.id}/export.md" download>
          <button class="btn-ghost">Exporter en Markdown</button>
        </a>
      </span>
    </footer>`;

  container.querySelectorAll(".article-title").forEach((el) => {
    el.addEventListener("click", () => toggleArticle(Number(el.dataset.itemId), edition));
  });
  container.querySelectorAll(".region-tab:not(.topic-tab)").forEach((el) => {
    el.addEventListener("click", () => {
      regionFilter = el.dataset.region;
      renderEdition(lastEdition);
    });
  });
  container.querySelectorAll(".topic-tab").forEach((el) => {
    el.addEventListener("click", () => {
      topicFilter = el.dataset.topic;
      renderEdition(lastEdition);
    });
  });
  container.querySelectorAll(".btn-listen").forEach((el) => {
    el.addEventListener("click", () => toggleBriefing(edition));
  });
  container.querySelectorAll(".btn-story").forEach((el) => {
    el.addEventListener("click", () => openStoryMode(0));
  });
  loadEditionDiff(edition);
  renderGlobe();
}

async function toggleArticle(itemId, edition) {
  const item = edition.items.find((candidate) => candidate.id === itemId);
  const detail = document.getElementById(`detail-${itemId}`);
  if (!item || !detail) return;
  if (!detail.classList.contains("hidden")) {
    detail.classList.add("hidden");
    return;
  }
  detail.classList.remove("hidden");
  if (item.article) {
    renderArticle(detail, item.article);
    attachFocusButton(detail, item);
    return;
  }
  detail.innerHTML =
    '<p class="article-loading"><span class="spinner"></span> Rédaction de l’article détaillé…</p>';
  try {
    const result = await api(`/api/items/${itemId}/article`, { method: "POST" });
    item.article = result.article;
    renderArticle(detail, result.article);
    attachFocusButton(detail, item);
  } catch (e) {
    detail.innerHTML = `<p class="article-error">Impossible de rédiger l’article : ${esc(e.message)}</p>`;
  }
}

function renderArticle(detail, article) {
  detail.innerHTML = article
    .split(/\n{2,}/)
    .filter((paragraph) => paragraph.trim())
    .map((paragraph) => `<p>${esc(paragraph.trim())}</p>`)
    .join("");
}

/* ---------- Lecture immersive plein écran + QR vers le téléphone ---------- */

function openFocus(item) {
  const overlay = document.getElementById("focus-overlay");
  if (!overlay) return;
  const paragraphs = String(item.article || "")
    .split(/\n{2,}/)
    .filter((paragraph) => paragraph.trim())
    .map((paragraph) => `<p>${esc(paragraph.trim())}</p>`)
    .join("");
  const qr =
    item.source_url && item.source_url.startsWith("http")
      ? `<div class="focus-qr">
          <img src="/api/qr?data=${encodeURIComponent(item.source_url)}" alt="QR code vers la source" width="120" height="120" />
          <span>Scannez pour lire la source sur votre téléphone</span>
        </div>`
      : "";
  overlay.innerHTML = `<article class="focus-article">
      <button class="focus-close" type="button" title="Fermer (Échap)">✕</button>
      <span class="region-badge">${esc(item.region || "Monde")}</span>
      <h1>${esc(item.title)}</h1>
      <p class="focus-meta">${esc(item.source_name || "")}${
        lastEdition ? ` · ${esc(frenchDate(lastEdition.edition_date))}` : ""
      }</p>
      <div class="focus-body">${paragraphs}</div>
      ${qr}
      <p class="source-line">Source : ${
        item.source_url
          ? `<a href="${esc(item.source_url)}" target="_blank" rel="noopener noreferrer">${esc(item.source_name || item.source_url)}</a>`
          : esc(item.source_name || "source inconnue")
      }</p>
    </article>`;
  overlay.classList.remove("hidden");
  document.body.classList.add("focus-open");
  const closeBtn = overlay.querySelector(".focus-close");
  if (closeBtn) closeBtn.addEventListener("click", closeFocus);
}

function closeFocus() {
  const overlay = document.getElementById("focus-overlay");
  if (!overlay) return;
  overlay.classList.add("hidden");
  overlay.innerHTML = "";
  document.body.classList.remove("focus-open");
}

function attachFocusButton(detail, item) {
  if (!item.article) return;
  const button = document.createElement("button");
  button.className = "btn-ghost btn-focus";
  button.type = "button";
  button.textContent = "📖 Lecture plein écran";
  button.addEventListener("click", () => openFocus(item));
  detail.appendChild(button);
}

function openEditionPrint(editionId) {
  const opened = window.open(`/api/editions/${editionId}/print`, "_blank", "noopener");
  if (!opened) {
    showBanner(
      "Le navigateur a bloqué l’ouverture de l’onglet PDF. Autorisez les pop-ups pour ce site, ou ouvrez " +
        `/api/editions/${editionId}/print` +
        " directement (Ctrl+L puis collez l’adresse).",
      "error"
    );
  }
}

/* ---------- Pop-up de rapport d'erreur copiable ---------- */

function errorReportText(entry) {
  return [
    "newsperso — rapport d'erreur",
    `Code    : ${entry.code || "(non codée)"}`,
    `Date    : ${(entry.created_at || "").replace("T", " ")}`,
    `Message : ${entry.message || "(vide — erreur enregistrée par une version antérieure ; le code et le détail seront présents sur les prochaines)"}`,
  ].join("\n");
}

function openErrorReport(entry) {
  const overlay = document.getElementById("error-overlay");
  if (!overlay) return;
  const report = errorReportText(entry);
  overlay.innerHTML = `<div class="error-modal" role="dialog" aria-modal="true" aria-label="Rapport d'erreur">
      <button class="error-modal-close" type="button" title="Fermer (Échap)">✕</button>
      <h3>Rapport d'erreur</h3>
      <p class="error-modal-hint">
        Cliquez sur <b>« Copier le rapport »</b> puis collez-le tel quel dans la
        conversation pour un diagnostic rapide.
      </p>
      <textarea id="error-report-text" readonly rows="6">${esc(report)}</textarea>
      <div class="error-modal-actions">
        <button class="btn-primary" type="button" id="error-report-copy">📋 Copier le rapport</button>
        <button class="btn-ghost" type="button" id="error-report-select">Sélectionner manuellement</button>
      </div>
      <p class="error-modal-status" id="error-report-status"></p>
    </div>`;
  overlay.classList.remove("hidden");
  document.body.classList.add("error-modal-open");
  const modalClose = overlay.querySelector(".error-modal-close");
  if (modalClose) modalClose.addEventListener("click", closeErrorReport);
  const textarea = overlay.querySelector("#error-report-text");
  const status = overlay.querySelector("#error-report-status");
  const markCopied = () => {
    if (status) status.textContent = "✓ Rapport copié — collez-le dans la conversation";
  };
  const copyBtn = overlay.querySelector("#error-report-copy");
  if (copyBtn) copyBtn.addEventListener("click", () => {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(report).then(markCopied).catch(() => {
        if (textarea) textarea.select();
      });
    } else if (textarea) {
      textarea.select();
      markCopied();
    }
  });
  const selectBtn = overlay.querySelector("#error-report-select");
  if (selectBtn) selectBtn.addEventListener("click", () => {
    if (textarea) {
      textarea.focus();
      textarea.select();
      if (status) status.textContent = "Texte sélectionné — Ctrl+C pour copier";
    }
  });
  if (textarea) textarea.focus();
}

function closeErrorReport() {
  const overlay = document.getElementById("error-overlay");
  if (!overlay) return;
  overlay.classList.add("hidden");
  overlay.innerHTML = "";
  document.body.classList.remove("error-modal-open");
}

/* ---------- Briefing audio (Piper en priorité, voix navigateur en repli) ---------- */

function briefingText(edition) {
  const parts = [edition.headline];
  for (const point of (edition.essential || []).slice(0, 4)) parts.push(point);
  return parts.join(". ");
}

let briefingAudio = null;

async function toggleBriefing(edition) {
  // Repli en cours : second clic = arrêt
  if (briefingAudio) {
    briefingAudio.pause();
    briefingAudio = null;
    return;
  }
  if (
    typeof speechSynthesis !== "undefined" &&
    (speechSynthesis.speaking || speechSynthesis.pending)
  ) {
    speechSynthesis.cancel();
    return;
  }
  // 1) Piper (voix neuronale locale) si configuré côté serveur.
  //    On passe par fetch pour pouvoir dire POURQUOI ça a échoué (503, 500…)
  //    au lieu de retomber silencieusement sur la voix robotique du navigateur.
  if (typeof fetch === "function" && typeof Audio !== "undefined") {
    let response;
    try {
      response = await fetch(`/api/editions/${edition.id}/tts`);
    } catch (e) {
      speakWithBrowser(edition);
      return;
    }
    if (!response.ok) {
      let detail = "";
      try {
        const body = await response.json();
        detail = body && body.detail ? String(body.detail) : "";
      } catch (e) { /* corps non JSON */ }
      showBanner(
        `🎙 Lecture avec la voix du navigateur (qualité réduite) — Piper est inactif : ${
          detail || `erreur HTTP ${response.status}`
        }. Voir TUTORIEL.md, section « Briefing vocal de qualité ».`,
        "info"
      );
      speakWithBrowser(edition);
      return;
    }
    try {
      const blob = await response.blob();
      const audio = new Audio(URL.createObjectURL(blob));
      briefingAudio = audio;
      const release = () => {
        if (briefingAudio === audio) briefingAudio = null;
        if (typeof URL !== "undefined" && URL.revokeObjectURL) URL.revokeObjectURL(audio.src);
      };
      audio.onended = release;
      audio.onerror = () => {
        release();
        speakWithBrowser(edition);
      };
      audio.play().catch(() => {
        release();
        speakWithBrowser(edition);
      });
      return;
    } catch (e) {
      speakWithBrowser(edition);
      return;
    }
  }
  speakWithBrowser(edition);
}

function speakWithBrowser(edition) {
  if (!("speechSynthesis" in window)) {
    showBanner("La synthèse vocale n'est pas disponible dans ce navigateur.", "error");
    return;
  }
  const utterance = new SpeechSynthesisUtterance(briefingText(edition));
  utterance.lang = "fr-FR";
  utterance.rate = 1.02;
  // Choix de la meilleure voix française disponible : on évite les voix
  // « espeak » (robotiques) et on préfère une voix humaine installée.
  const voices = window.speechSynthesis.getVoices ? window.speechSynthesis.getVoices() : [];
  const french = voices.filter((voice) => String(voice.lang || "").toLowerCase().startsWith("fr"));
  const pool = french.length ? french : voices;
  const human = pool.filter((voice) => !/espeak|pico|fleet/i.test(voice.name || ""));
  const chosen = (human.length ? human : pool)[0];
  if (chosen) utterance.voice = chosen;
  window.speechSynthesis.cancel();
  window.speechSynthesis.speak(utterance);
}

/* ---------- Radar de l'actualité mondiale ---------- */

function worldRadarHtml(items) {
  if (!items || !items.length) return "";
  const counts = new Map();
  for (const item of items) {
    const region = item.region || "Monde";
    counts.set(region, (counts.get(region) || 0) + 1);
  }
  const regions = REGION_ORDER.filter((region) => counts.has(region));
  if (regions.length < 3) return "";
  const max = Math.max(...regions.map((region) => counts.get(region)));
  const cx = 160;
  const cy = 160;
  const radiusMax = 104;
  const radiusMin = 28;
  const angleOf = (index) => (Math.PI * 2 * index) / regions.length - Math.PI / 2;
  const pointAt = (index, radius) => [
    cx + radius * Math.cos(angleOf(index)),
    cy + radius * Math.sin(angleOf(index)),
  ];
  const axes = regions
    .map((region, index) => {
      const [x, y] = pointAt(index, radiusMax);
      return `<line x1="${cx}" y1="${cy}" x2="${x.toFixed(1)}" y2="${y.toFixed(1)}" class="radar-axis" />`;
    })
    .join("");
  const vertices = regions
    .map((region, index) => {
      const intensity = (counts.get(region) || 0) / max;
      const [x, y] = pointAt(index, radiusMin + intensity * (radiusMax - radiusMin));
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  const labels = regions
    .map((region, index) => {
      const [x, y] = pointAt(index, radiusMax + 24);
      return `<text x="${x.toFixed(1)}" y="${y.toFixed(1)}" class="radar-label" text-anchor="middle" dominant-baseline="middle">${esc(region)} · ${counts.get(region)}</text>`;
    })
    .join("");
  return `<section class="radar panel-block">
      <div class="indicators-head">
        <h3>Radar de l'actualité mondiale</h3>
        <p>Intensité de la couverture par zone — plus le rayon est grand, plus la zone est présente aujourd'hui.</p>
      </div>
      <svg class="radar-svg" viewBox="0 0 320 320" role="img" aria-label="Radar de couverture par zone">
        ${axes}
        <polygon points="${vertices}" class="radar-area" />
        ${labels}
      </svg>
    </section>`;
}

/* ---------- Comparateur d'éditions : ce qui a changé depuis hier ---------- */

function foldText(text) {
  return String(text || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase();
}

function titleSimilarity(a, b) {
  const wordsA = new Set(foldText(a).split(/[^a-z0-9]+/).filter(Boolean));
  const wordsB = new Set(foldText(b).split(/[^a-z0-9]+/).filter(Boolean));
  if (!wordsA.size || !wordsB.size) return 0;
  let shared = 0;
  for (const word of wordsA) if (wordsB.has(word)) shared += 1;
  return shared / Math.min(wordsA.size, wordsB.size);
}

let diffLoadedFor = null;

async function loadEditionDiff(edition) {
  const zone = document.getElementById("edition-diff");
  if (!zone || !edition || !edition.items || !edition.items.length) return;
  if (diffLoadedFor === edition.id) return;
  diffLoadedFor = edition.id;
  try {
    const all = await api("/api/editions");
    const previous = (all || []).find(
      (entry) => entry.edition_date < edition.edition_date
    );
    if (!previous) return;
    const prev = await api(`/api/editions/${previous.id}`);
    const prevTitles = (prev.items || []).map((item) => item.title);
    const fresh = [];
    const ongoing = [];
    for (const item of edition.items) {
      const known = prevTitles.some(
        (title) => titleSimilarity(item.title, title) >= 0.6
      );
      (known ? ongoing : fresh).push(item);
    }
    const chip = (item) =>
      `<span class="diff-chip" title="${esc(item.title)}"><b>${esc(item.region || "Monde")}</b> ${esc(
        item.title.length > 64 ? `${item.title.slice(0, 64)}…` : item.title
      )}</span>`;
    const group = (title, list, extraClass) =>
      list.length
        ? `<div class="diff-group ${extraClass}"><h4>${title} <span class="tab-count">${list.length}</span></h4><div class="diff-chips">${list
            .slice(0, 6)
            .map(chip)
            .join("")}${
            list.length > 6 ? `<span class="diff-more">+${list.length - 6} autres</span>` : ""
          }</div></div>`
        : "";
    zone.innerHTML = `<section class="edition-diff panel-block">
        <div class="indicators-head">
          <h3>Ce qui a changé depuis hier</h3>
          <p>Comparaison automatique avec l'édition du ${esc(frenchDate(previous.edition_date))} — titres proches (mêmes mots-clés) considérés comme la suite d'une histoire.</p>
        </div>
        ${group("Nouveaux aujourd'hui", fresh, "diff-fresh")}
        ${group("Suite de l'actualité d'hier", ongoing, "diff-ongoing")}
      </section>`;
  } catch (e) {
    zone.innerHTML = "";
  }
}

/* ---------- Frise du jour (échéances + gros titres à leur heure) ---------- */

function parisHourFraction(iso) {
  const when = new Date(iso);
  if (isNaN(when)) return null;
  const parts = new Intl.DateTimeFormat("fr-FR", {
    timeZone: "Europe/Paris",
    hour: "numeric",
    minute: "numeric",
    hourCycle: "h23",
  }).formatToParts(when);
  const hour = Number(parts.find((part) => part.type === "hour")?.value);
  const minute = Number(parts.find((part) => part.type === "minute")?.value);
  if (!isFinite(hour) || !isFinite(minute)) return null;
  return (hour + minute / 60) / 24;
}

function renderDayTimeline(events, tape) {
  const zone = document.getElementById("day-timeline");
  if (!zone) return;
  const today = new Date().toLocaleDateString("fr-FR", { timeZone: "Europe/Paris" });
  const dayEvents = (events || []).filter(
    (event) => event.datetime_iso && parisDayKey(event.datetime_iso) === today
  );
  const bigNews = (tape || []).filter(
    (item) =>
      (item.sources_count || 1) >= 2 &&
      item.published_at &&
      parisDayKey(item.published_at) === today
  );
  if (!dayEvents.length && !bigNews.length) {
    zone.classList.add("hidden");
    zone.innerHTML = "";
    return;
  }
  const marks = [];
  for (let hour = 0; hour <= 24; hour += 3) {
    marks.push(
      `<span class="tl-mark" style="left:${((hour / 24) * 100).toFixed(2)}%">${String(hour % 24).padStart(2, "0")}h</span>`
    );
  }
  const nowFraction = parisHourFraction(new Date().toISOString());
  const eventDots = dayEvents
    .map((event) => {
      const fraction = parisHourFraction(event.datetime_iso);
      if (fraction === null) return "";
      return `<span class="tl-dot tl-event impact-${impactClass(event.impact)}" style="left:${(fraction * 100).toFixed(2)}%" title="${esc(eventTime(event))} · ${esc(event.title)} (${esc(event.country)})"></span>`;
    })
    .join("");
  const newsDots = bigNews
    .slice(0, 40)
    .map((item) => {
      const fraction = parisHourFraction(item.published_at);
      if (fraction === null) return "";
      return `<span class="tl-dot tl-news" style="left:${(fraction * 100).toFixed(2)}%" title="${esc(item.title)} — ${esc(item.source)} (×${esc(String(item.sources_count || 1))})"></span>`;
    })
    .join("");
  zone.classList.remove("hidden");
  zone.innerHTML = `<div class="indicators-head">
      <h3>Frise du jour</h3>
      <p>Échéances économiques et gros titres repris par plusieurs rédactions, positionnés à leur heure — heure de Paris.</p>
    </div>
    <div class="tl-track">
      ${marks.join("")}
      <span class="tl-now" style="left:${(((nowFraction ?? 0.5) * 100)).toFixed(2)}%" title="Maintenant"></span>
      <span class="tl-lane">${eventDots}</span>
      <span class="tl-lane tl-lane-news">${newsDots}</span>
    </div>
    <p class="tl-legend"><span class="tl-dot tl-event impact-high"></span> échéance éco &nbsp;·&nbsp; <span class="tl-dot tl-news"></span> titre corroboré</p>`;
}

/* ---------- Mur de tuiles : réarrangement drag & drop persisté ---------- */

const WALL_ORDER_KEY = "newsperso-wall-order";
let draggedCard = null;

function wallOrder() {
  try {
    return JSON.parse(localStorage.getItem(WALL_ORDER_KEY) || "[]");
  } catch (e) {
    return [];
  }
}

function saveWallOrder(symbols) {
  try {
    localStorage.setItem(WALL_ORDER_KEY, JSON.stringify(symbols));
  } catch (e) {
    /* stockage indisponible */
  }
}

function applyWallOrder(indicators) {
  const order = wallOrder();
  if (!order || !order.length) return indicators;
  const rank = new Map(order.map((symbol, index) => [symbol, index]));
  return [...indicators].sort(
    (a, b) =>
      (rank.has(a.symbol) ? rank.get(a.symbol) : Number.MAX_SAFE_INTEGER) -
      (rank.has(b.symbol) ? rank.get(b.symbol) : Number.MAX_SAFE_INTEGER)
  );
}

function attachWallDrag(zone) {
  zone.querySelectorAll(".indicator-card").forEach((card) => {
    card.draggable = true;
    card.addEventListener("dragstart", (event) => {
      draggedCard = card.dataset.symbol;
      card.classList.add("dragging");
      if (event.dataTransfer) event.dataTransfer.setData("text/plain", draggedCard);
    });
    card.addEventListener("dragend", () => card.classList.remove("dragging"));
    card.addEventListener("dragover", (event) => {
      event.preventDefault();
      card.classList.add("drag-over");
    });
    card.addEventListener("dragleave", () => card.classList.remove("drag-over"));
    card.addEventListener("drop", (event) => {
      event.preventDefault();
      card.classList.remove("drag-over");
      const from = draggedCard;
      const to = card.dataset.symbol;
      if (!from || !to || from === to) return;
      const symbols = lastLiveIndicators.map((indicator) => indicator.symbol);
      const fromIndex = symbols.indexOf(from);
      const toIndex = symbols.indexOf(to);
      if (fromIndex < 0 || toIndex < 0) return;
      symbols.splice(toIndex, 0, symbols.splice(fromIndex, 1)[0]);
      saveWallOrder(symbols);
      renderLiveIndicators(lastLiveIndicators);
    });
  });
}

/* ---------- Recherche ---------- */

const searchInput = document.getElementById("search-input");
const searchResults = document.getElementById("search-results");
const editionsList = document.getElementById("editions-list");
let searchTimer = null;

function renderSearchResults(results, query) {
  if (!query) {
    searchResults.classList.add("hidden");
    searchResults.innerHTML = "";
    editionsList.classList.remove("hidden");
    return;
  }
  editionsList.classList.add("hidden");
  searchResults.classList.remove("hidden");
  if (!results.length) {
    searchResults.innerHTML = '<p class="search-empty">Aucun résultat dans les archives.</p>';
    return;
  }
  searchResults.innerHTML = results
    .map(
      (result) => `
      <button class="edition-entry search-hit" data-edition="${result.id}">
        <div class="entry-date">${esc(frenchDate(result.edition_date))}</div>
        <div class="search-excerpt">${esc(result.excerpt)
          .replaceAll("⟦", "<mark>")
          .replaceAll("⟧", "</mark>")}</div>
      </button>`
    )
    .join("");
  searchResults.querySelectorAll(".search-hit").forEach((el) => {
    el.addEventListener("click", async () => {
      await selectEdition(Number(el.dataset.edition));
      searchInput.value = "";
      renderSearchResults([], "");
      window.scrollTo({ top: 0, behavior: "smooth" });
    });
  });
}

async function runSearch(query) {
  try {
    const results = await api(`/api/search?q=${encodeURIComponent(query)}`);
    renderSearchResults(results, query);
  } catch (e) {
    searchResults.classList.remove("hidden");
    searchResults.innerHTML = '<p class="search-empty">Recherche indisponible.</p>';
  }
}

searchInput.addEventListener("input", () => {
  const query = searchInput.value.trim();
  clearTimeout(searchTimer);
  if (!query) {
    renderSearchResults([], "");
    return;
  }
  searchTimer = setTimeout(() => runSearch(query), 300);
});

/* ---------- Génération ---------- */

async function generate() {
  try {
    await api("/api/generate", { method: "POST" });
  } catch (e) {
    showBanner(`Impossible de lancer la génération : ${e.message}`);
    return;
  }
  showBanner(
    "Génération lancée : la collecte des flux et la synthèse prennent une à trois minutes (plus si le modèle local démarre à froid).",
    "info"
  );
  await refreshStatus();
}

document.getElementById("btn-generate").addEventListener("click", generate);

/* ---------- Mode terminal plein écran ---------- */

const terminalBtn = document.getElementById("btn-terminal");

function setTerminalMode(on) {
  document.body.classList.toggle("terminal-mode", on);
  terminalBtn.textContent = on ? "✕ Quitter le terminal" : "🖥 Vue terminal";
  try {
    localStorage.setItem("newsperso-terminal", on ? "1" : "0");
  } catch (e) { /* stockage indisponible */ }
}

terminalBtn.addEventListener("click", () => {
  setTerminalMode(!document.body.classList.contains("terminal-mode"));
});
try {
  if (localStorage.getItem("newsperso-terminal") === "1") setTerminalMode(true);
} catch (e) { /* stockage indisponible */ }

const tapeSearchInput = document.getElementById("tape-search");
if (tapeSearchInput) {
  tapeSearchInput.addEventListener("input", () => {
    tapeQuery = tapeSearchInput.value || "";
    renderTapeList(lastTape);
  });
}

/* ---------- Mode papier journal (thème crème / serif) ---------- */

const paperBtn = document.getElementById("btn-paper");

function setPaperMode(on) {
  document.body.classList.toggle("paper-mode", on);
  if (paperBtn) {
    paperBtn.textContent = on ? "🖥 Mode terminal" : "📰 Mode papier";
  }
  try {
    localStorage.setItem("newsperso-paper", on ? "1" : "0");
  } catch (e) {
    /* stockage indisponible */
  }
}

if (paperBtn) {
  paperBtn.addEventListener("click", () =>
    setPaperMode(!document.body.classList.contains("paper-mode"))
  );
  try {
    if (localStorage.getItem("newsperso-paper") === "1") setPaperMode(true);
  } catch (e) {
    /* stockage indisponible */
  }
}

/* ---------- Palette de commandes (Ctrl+K) ---------- */

const palette = document.getElementById("command-palette");
const paletteInput = document.getElementById("palette-input");
const paletteResults = document.getElementById("palette-results");
let paletteOpen = false;
let paletteIndex = 0;

function paletteItems(query) {
  const needle = foldText(query);
  const matches = (text) => !needle || foldText(text).includes(needle);
  const entries = [];
  const actions = [
    { icon: "⚡", label: "Générer l'édition maintenant", type: "action", run: () => generate() },
    { icon: "🖥", label: "Basculer la vue terminal", type: "action", run: () => terminalBtn.click() },
    { icon: "📰", label: "Basculer le mode papier journal", type: "action", run: () => paperBtn.click() },
    { icon: "📺", label: "Mode TV plein écran (rotation automatique)", type: "action", run: () => enterTvMode() },
    { icon: "🔔", label: "Activer les notifications navigateur", type: "action", run: () => requestNotifyPermission() },
    {
      icon: soundEnabled() ? "🔇" : "🔊",
      label: soundEnabled() ? "Couper les alertes sonores" : "Activer les alertes sonores (bip de salle de marché)",
      type: "action",
      run: () => {
        setSoundEnabled(!soundEnabled());
        if (soundEnabled()) playAlertTick();
      },
    },
  ];
  if (lastEdition) {
    actions.push({
      icon: "🎞",
      label: "Lire l'édition en mode récit",
      type: "action",
      run: () => openStoryMode(0),
    });
  }
  if (lastEdition) {
    actions.push({
      icon: "⬇",
      label: "Exporter l'édition en Markdown",
      type: "action",
      run: () => {
        window.location.href = `/api/editions/${lastEdition.id}/export.md`;
      },
    });
  }
  for (const action of actions) {
    if (matches(action.label)) entries.push(action);
  }
  for (const indicator of lastLiveIndicators || []) {
    const label = `${indicator.label} — ${formatIndicatorValue(indicator)}`;
    if (matches(label)) {
      entries.push({
        icon: "📈",
        label,
        type: "indicateur",
        run: () => {
          chartSymbol = indicator.symbol;
          renderLiveIndicators(lastLiveIndicators);
          const live = document.getElementById("indicators-live");
          if (live && live.scrollIntoView) live.scrollIntoView({ behavior: "smooth" });
        },
      });
    }
  }
  for (const item of (lastTape || []).slice(0, 200)) {
    if (matches(item.title)) {
      entries.push({
        icon: "🔗",
        label: item.title,
        type: item.source || "fil",
        run: () => window.open(item.url, "_blank", "noopener"),
      });
    }
  }
  for (const entry of editions || []) {
    if (matches(entry.headline || "")) {
      entries.push({
        icon: "🗞",
        label: `${frenchDate(entry.edition_date)} — ${entry.headline}`,
        type: "édition",
        run: () => selectEdition(entry.id),
      });
    }
  }
  return entries.slice(0, 9);
}

function renderPalette(query) {
  if (!paletteResults) return;
  const items = paletteItems(query);
  paletteResults.innerHTML =
    items
      .map(
        (item, index) => `<button class="palette-item${index === paletteIndex ? " active" : ""}" data-index="${index}" type="button">
            <span class="palette-icon">${esc(item.icon)}</span>
            <span class="palette-label">${esc(item.label)}</span>
            <span class="palette-type">${esc(item.type || "")}</span>
          </button>`
      )
      .join("") || '<p class="search-empty">Aucun résultat.</p>';
  paletteResults.querySelectorAll(".palette-item").forEach((button) => {
    button.addEventListener("click", () => {
      runPaletteItem(items[Number(button.dataset.index)]);
    });
  });
}

function runPaletteItem(item) {
  closePalette();
  if (item && item.run) item.run();
}

function openPalette() {
  if (!palette) return;
  paletteOpen = true;
  paletteIndex = 0;
  palette.classList.remove("hidden");
  if (paletteInput) {
    paletteInput.value = "";
    paletteInput.focus();
  }
  renderPalette("");
}

function closePalette() {
  paletteOpen = false;
  if (palette) palette.classList.add("hidden");
}

if (paletteInput) {
  paletteInput.addEventListener("input", () => {
    paletteIndex = 0;
    renderPalette(paletteInput.value);
  });
}
if (palette) {
  palette.addEventListener("click", (event) => {
    if (event.target === palette) closePalette();
  });
}

document.addEventListener("keydown", (event) => {
  if ((event.ctrlKey || event.metaKey) && String(event.key).toLowerCase() === "k") {
    event.preventDefault();
    if (paletteOpen) closePalette();
    else openPalette();
    return;
  }
  if (event.key === "Escape") {
    if (paletteOpen) closePalette();
    closeFocus();
    closeErrorReport();
    exitTvMode();
    closeStory();
    return;
  }
  if (storyOverlay && !storyOverlay.classList.contains("hidden")) {
    if (event.key === "ArrowRight") {
      event.preventDefault();
      storyStep(1);
      return;
    }
    if (event.key === "ArrowLeft") {
      event.preventDefault();
      storyStep(-1);
      return;
    }
  }
  if (!paletteOpen) return;
  const items = paletteItems(paletteInput ? paletteInput.value : "");
  if (event.key === "ArrowDown") {
    event.preventDefault();
    paletteIndex = Math.min(paletteIndex + 1, Math.max(0, items.length - 1));
    renderPalette(paletteInput ? paletteInput.value : "");
  } else if (event.key === "ArrowUp") {
    event.preventDefault();
    paletteIndex = Math.max(paletteIndex - 1, 0);
    renderPalette(paletteInput ? paletteInput.value : "");
  } else if (event.key === "Enter") {
    event.preventDefault();
    runPaletteItem(items[paletteIndex]);
  }
});

refreshStatus().then(refreshEditions).then(refreshErrors);
refreshTerminal();
setInterval(refreshTerminal, 60000);

/* ═══════════ L'Observatoire : horloge, ambiance, animations ═══════════ */

function tickClock() {
  const time = document.getElementById("clock-time");
  if (!time || typeof time.textContent !== "string" && time.textContent === undefined) return;
  const now = new Date();
  time.textContent = now.toLocaleTimeString("fr-FR", {
    hour: "2-digit", minute: "2-digit", second: "2-digit",
  });
  const date = document.getElementById("clock-date");
  if (date) {
    date.textContent = now.toLocaleDateString("fr-FR", {
      weekday: "short", day: "numeric", month: "short",
    });
  }
}

function setAmbiance() {
  // L'aurore suit le soleil : aube dorée, jour bleu clair, crépuscule violet,
  // nuit indigo. La teinte pilote les dégradés CSS via --ambiance.
  const root = document.documentElement;
  if (!root || !root.style || typeof root.style.setProperty !== "function") return;
  const hour = new Date().getHours();
  const hue =
    hour >= 5 && hour < 8 ? 22
    : hour >= 8 && hour < 17 ? 205
    : hour >= 17 && hour < 21 ? 285
    : 232;
  root.style.setProperty("--ambiance", String(hue));
}

function animateIndicatorValues(zone) {
  // Compteurs animés : la valeur « roule » vers sa cible (ease-out cubic).
  if (!zone || typeof requestAnimationFrame !== "function") return;
  zone.querySelectorAll(".indicator-value[data-count]").forEach((el) => {
    const target = Number(el.dataset.count);
    if (!isFinite(target) || target === 0) return;
    const kind = el.dataset.kind || "";
    const start = target * 0.985;
    const t0 = performance.now();
    const duration = 650;
    const step = (now) => {
      const t = Math.min(1, (now - t0) / duration);
      const eased = 1 - Math.pow(1 - t, 3);
      el.textContent = formatIndicatorValue({ kind, value: start + (target - start) * eased });
      if (t < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  });
}

function observeReveals() {
  if (typeof IntersectionObserver !== "function") return;
  if (typeof document.querySelectorAll !== "function") return;
  const observer = new IntersectionObserver(
    (entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.add("reveal-in");
          observer.unobserve(entry.target);
        }
      });
    },
    { threshold: 0.06 }
  );
  document
    .querySelectorAll("#content > section, #content > article, #content > div")
    .forEach((el) => {
      el.classList.add("reveal");
      observer.observe(el);
    });
}

tickClock();
setInterval(tickClock, 1000);

/* ---------- Places financières : heures locales + ouvert/fermé (Bloomberg) ---------- */

const MARKET_PLACES = [
  { label: "Paris", flag: "\ud83c\uddeb\ud83c\uddf7", tz: "Europe/Paris", open: 9 * 60, close: 17 * 60 + 30 },
  { label: "Londres", flag: "\ud83c\uddec\ud83c\udde7", tz: "Europe/London", open: 8 * 60, close: 16 * 60 + 30 },
  { label: "New York", flag: "\ud83c\uddfa\ud83c\uddf8", tz: "America/New_York", open: 9 * 60 + 30, close: 16 * 60 },
  { label: "Tokyo", flag: "\ud83c\uddef\ud83c\uddf5", tz: "Asia/Tokyo", open: 9 * 60, close: 15 * 60 },
];

function zoneParts(tz, now) {
  // Renvoie {weekday, minutes} dans le fuseau demandé, ou null si Intl.timeZone
  // n'est pas disponible (navigateur ancien).
  try {
    const parts = new Intl.DateTimeFormat("fr-FR", {
      timeZone: tz,
      weekday: "short",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).formatToParts(now);
    const pick = (type) => (parts.find((p) => p.type === type) || {}).value || "";
    const h = Number(pick("hour"));
    const m = Number(pick("minute"));
    if (!isFinite(h) || !isFinite(m)) return null;
    return { weekday: pick("weekday"), minutes: h * 60 + m, label: `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}` };
  } catch (e) {
    return null;
  }
}

function marketState(place, now) {
  const parts = zoneParts(place.tz, now);
  if (!parts) return null;
  const closedDays = ["sam.", "dim."];
  const open = !closedDays.includes(parts.weekday) && parts.minutes >= place.open && parts.minutes < place.close;
  return { open, time: parts.label };
}

function marketClockHtml() {
  const now = new Date();
  const chips = [];
  for (const place of MARKET_PLACES) {
    const state = marketState(place, now);
    if (!state) continue;
    chips.push(
      `<span class="market-chip${state.open ? " open" : ""}" title="${esc(place.label)} — séance ${state.open ? "ouverte" : "fermée"} (heure locale ${state.time})">
        <span class="market-dot" aria-hidden="true"></span>
        <span class="market-flag">${place.flag}</span>
        <span class="market-label">${esc(place.label)}</span>
        <span class="market-time">${state.time}</span>
        <span class="market-status">${state.open ? "OUVERT" : "FERMÉ"}</span>
      </span>`
    );
  }
  return chips.join("");
}

function renderMarketClock() {
  const zone = document.getElementById("market-clock");
  if (!zone) return;
  const html = marketClockHtml();
  zone.classList.toggle("hidden", !html);
  if (html) zone.innerHTML = html;
}
renderMarketClock();
setInterval(renderMarketClock, 30000);

/* ---------- Alertes sonores : bip de salle de marché (WebAudio, 100 % local) ---------- */

function soundEnabled() {
  try {
    return localStorage.getItem("newsperso-sound") === "1";
  } catch (e) {
    return false;
  }
}

function setSoundEnabled(on) {
  try {
    localStorage.setItem("newsperso-sound", on ? "1" : "0");
  } catch (e) { /* stockage indisponible */ }
  renderSoundButton();
}

function playAlertTick() {
  if (!soundEnabled()) return;
  try {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (typeof Ctx === "undefined") return;
    playAlertTick._ctx = playAlertTick._ctx || new Ctx();
    const ctx = playAlertTick._ctx;
    if (ctx.resume) ctx.resume();
    const t0 = ctx.currentTime;
    [0, 0.16].forEach((offset, index) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.value = index ? 1318 : 880;
      gain.gain.setValueAtTime(0.0001, t0 + offset);
      gain.gain.exponentialRampToValueAtTime(0.14, t0 + offset + 0.012);
      gain.gain.exponentialRampToValueAtTime(0.0001, t0 + offset + 0.15);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(t0 + offset);
      osc.stop(t0 + offset + 0.17);
    });
  } catch (e) { /* audio indisponible : silence volontaire */ }
}

function renderSoundButton() {
  const btn = document.getElementById("btn-sound");
  if (!btn) return;
  const on = soundEnabled();
  btn.textContent = on ? "\ud83d\udd0a" : "\ud83d\udd07";
  btn.setAttribute("aria-pressed", on ? "true" : "false");
  btn.title = on
    ? "Alertes sonores activées (bip de salle de marché sur seuil watchlist) — cliquer pour couper"
    : "Alertes sonores coupées — cliquer pour activer le bip de salle de marché (100 % local)";
}

const soundBtn = document.getElementById("btn-sound");
if (soundBtn) {
  soundBtn.addEventListener("click", () => {
    const next = !soundEnabled();
    setSoundEnabled(next);
    if (next) playAlertTick(); // feedback immédiat (geste utilisateur = autorisé)
    showBanner(next ? "\ud83d\udd0a Alertes sonores activées : un bip de salle de marché accompagnera les franchissements de seuils." : "\ud83d\udd07 Alertes sonores coupées.", "info");
  });
}
renderSoundButton();
setAmbiance();
setInterval(setAmbiance, 600000);
observeReveals();

/* ═══════════════ Globe 3D, mode TV, mode récit, favoris, notifications, watchlist ═══════════════ */

/* ---------- Globe 3D des actualités (canvas, orthographique) ---------- */

const GLOBE_POINTS = {
  "France": { lat: 46.6, lon: 2.4 },
  "Europe": { lat: 50.0, lon: 14.0 },
  "Afrique": { lat: 2.0, lon: 20.0 },
  "Asie": { lat: 34.0, lon: 105.0 },
  "Océanie": { lat: -25.0, lon: 134.0 },
  "Amériques": { lat: -8.0, lon: -60.0 },
};
let globeRotation = -0.6;
let globeRaf = null;
let globePaused = false;

function globeCounts() {
  // Compte par zone de l'édition affichée. Les sujets classés « Monde »
  // (sujets globaux, non localisables) sont comptés à part : ils n'ont pas de
  // point sur le globe mais restent visibles dans la légende.
  const source = (lastEdition && lastEdition.items) || [];
  const counts = new Map();
  let monde = 0;
  for (const item of source) {
    const region = item.region || "Monde";
    if (!GLOBE_POINTS[region]) {
      monde += 1;
      continue;
    }
    counts.set(region, (counts.get(region) || 0) + 1);
  }
  counts.set("__monde", monde);
  return counts;
}

function filterEditionToRegion(region) {
  // Clic depuis le globe (halo ou légende) : filtre l'édition sur la zone,
  // amène l'édition à l'écran et confirme — sinon le clic paraît sans effet.
  if (!lastEdition || !lastEdition.items || !lastEdition.items.length) {
    showBanner(`Filtrage sur « ${region} » impossible : aucune édition affichée pour l'instant.`, "info");
    return;
  }
  regionFilter = region;
  topicFilter = "Tous";
  renderEdition(lastEdition);
  const edition = document.getElementById("edition");
  if (edition && typeof edition.scrollIntoView === "function") {
    edition.scrollIntoView({ behavior: "smooth", block: "start" });
  }
  showBanner(`Édition filtrée sur « ${region} » — cliquez sur « Toutes » dans les onglets de zone pour tout réafficher.`, "info");
}

function renderGlobe() {
  const panel = document.getElementById("globe-panel");
  const canvas = document.getElementById("world-globe");
  if (!panel || !canvas) return;
  const counts = globeCounts();
  const items = (lastEdition && lastEdition.items) || [];
  if (!items.length) {
    panel.classList.add("hidden");
    return;
  }
  panel.classList.remove("hidden");
  const zonedCounts = [...counts.entries()].filter(([key]) => key !== "__monde");
  const max = Math.max(1, ...zonedCounts.map(([, count]) => count));
  const mondeCount = counts.get("__monde") || 0;
  const legendZone = document.getElementById("globe-legend");
  if (legendZone) {
    legendZone.innerHTML = `<li class="globe-monde" title="Sujets globaux ou non localisables : ils n'ont pas de point sur le globe mais restent dans l'édition">🌍 Monde (sujets globaux) <span class="map-count">${mondeCount}</span></li>`
      + Object.keys(GLOBE_POINTS)
      .map((region) => {
        const count = counts.get(region) || 0;
        return `<li class="${count ? "globe-on" : "globe-off"}" data-globe-region="${esc(region)}" title="Filtrer l'édition sur ${esc(region)}">${esc(region)} <span class="map-count">${count}</span></li>`;
      })
      .join("");
    // Toutes les zones sont cliquables, même à 0 (la réponse est alors la
    // mention « Aucune information pour cette zone » dans l'édition).
    legendZone.querySelectorAll("li[data-globe-region]").forEach((el) => {
      el.addEventListener("click", () => filterEditionToRegion(el.dataset.globeRegion));
    });
  }
  // Le harnais de test Node n'a pas de canvas 2D : on s'arrête après la légende.
  if (typeof canvas.getContext !== "function") return;
  const ctx = canvas.getContext("2d");
  if (!ctx || typeof ctx.clearRect !== "function") return;
  if (typeof requestAnimationFrame !== "function") return;
  const width = Number(canvas.width) || 360;
  const height = Number(canvas.height) || 360;
  const cx = width / 2;
  const cy = height / 2;
  const radius = Math.min(cx, cy) - 6;
  const rad = Math.PI / 180;
  let hitPoints = [];

  function project(lat, lon) {
    const lonR = lon * rad + globeRotation;
    const latR = lat * rad;
    return {
      x: cx + Math.cos(latR) * Math.sin(lonR) * radius,
      y: cy - Math.sin(latR) * radius,
      z: Math.cos(latR) * Math.cos(lonR),
    };
  }

  function strokeFront(points) {
    let started = false;
    ctx.beginPath();
    for (const point of points) {
      if (point.z <= 0) {
        started = false;
        continue;
      }
      if (!started) {
        ctx.moveTo(point.x, point.y);
        started = true;
      } else {
        ctx.lineTo(point.x, point.y);
      }
    }
    ctx.stroke();
  }

  function draw() {
    ctx.clearRect(0, 0, width, height);
    ctx.beginPath();
    ctx.arc(cx, cy, radius, 0, Math.PI * 2);
    ctx.strokeStyle = "rgba(34,211,238,0.55)";
    ctx.lineWidth = 1.4;
    ctx.stroke();
    if (typeof ctx.createRadialGradient === "function") {
      const glow = ctx.createRadialGradient(cx, cy, radius * 0.2, cx, cy, radius);
      glow.addColorStop(0, "rgba(34,211,238,0.12)");
      glow.addColorStop(1, "rgba(7,11,19,0)");
      ctx.fillStyle = glow;
      ctx.fill();
    }
    ctx.strokeStyle = "rgba(159,176,200,0.22)";
    ctx.lineWidth = 0.6;
    for (let lon = -180; lon < 180; lon += 30) {
      const line = [];
      for (let lat = -90; lat <= 90; lat += 6) line.push(project(lat, lon));
      strokeFront(line);
    }
    for (let lat = -60; lat <= 60; lat += 30) {
      const line = [];
      for (let lon = -180; lon <= 180; lon += 6) line.push(project(lat, lon));
      strokeFront(line);
    }
    hitPoints = [];
    const pulseT = Date.now() / 1000;
    for (const [region, coords] of Object.entries(GLOBE_POINTS)) {
      const count = counts.get(region) || 0;
      if (!count) continue;
      const point = project(coords.lat, coords.lon);
      if (point.z <= 0) continue;
      const pulse = 1 + 0.25 * Math.sin(pulseT * 2 + coords.lon);
      const dot = (2.5 + 4.5 * (count / max)) * pulse;
      ctx.beginPath();
      ctx.arc(point.x, point.y, dot, 0, Math.PI * 2);
      ctx.fillStyle = "rgba(232,176,75,0.85)";
      ctx.fill();
      ctx.beginPath();
      ctx.arc(point.x, point.y, dot + 4, 0, Math.PI * 2);
      ctx.strokeStyle = "rgba(232,176,75,0.35)";
      ctx.lineWidth = 1;
      ctx.stroke();
      hitPoints.push({ region, x: point.x, y: point.y, radius: dot });
    }
  }

  function loop() {
    if (!globePaused) globeRotation += 0.0025;
    draw();
    globeRaf = requestAnimationFrame(loop);
  }

  if (!canvas.dataset.globeWired) {
    canvas.dataset.globeWired = "1";
    canvas.addEventListener("mouseenter", () => { globePaused = true; });
    canvas.addEventListener("mouseleave", () => { globePaused = false; });
    canvas.addEventListener("click", (event) => {
      if (!hitPoints.length) return;
      const rect = typeof canvas.getBoundingClientRect === "function"
        ? canvas.getBoundingClientRect()
        : { left: 0, top: 0 };
      const mx = event.clientX - rect.left;
      const my = event.clientY - rect.top;
      let best = null;
      for (const point of hitPoints) {
        const dist = (mx - point.x) ** 2 + (my - point.y) ** 2;
        if (dist <= (point.radius + 12) ** 2 && (!best || dist < best.dist)) {
          best = { region: point.region, dist };
        }
      }
      if (best) filterEditionToRegion(best.region);
    });
  }
  if (globeRaf !== null && typeof cancelAnimationFrame === "function") {
    cancelAnimationFrame(globeRaf);
  }
  loop();
}

/* ---------- Mode TV / écran de veille ---------- */

const tvOverlay = document.getElementById("tv-overlay");
const tvBtn = document.getElementById("btn-tv");
let tvTimer = null;
let tvSlideIndex = 0;

function tvSlides() {
  const slides = [];
  const now = new Date();
  slides.push({
    kind: "horloge",
    html: `<p class="tv-kicker">${esc(now.toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long", year: "numeric" }))}</p>
      <p class="tv-clock">${esc(now.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" }))}</p>
      <p class="tv-places">${marketClockHtml()}</p>
      <p class="tv-headline">${esc(lastEdition && lastEdition.headline ? lastEdition.headline : "newsperso — l'observatoire du monde")}</p>`,
  });
  if (lastLiveIndicators && lastLiveIndicators.length) {
    slides.push({
      kind: "marchés",
      html: `<h2 class="tv-title">Marchés en direct</h2><div class="indicators-grid">${indicatorsGrid(lastLiveIndicators)}</div>`,
    });
  }
  if (lastTape && lastTape.length) {
    const rows = lastTape
      .slice(0, 12)
      .map((item) => `<li><span class="tape-source">${esc(item.source)}</span> ${esc(item.title)}</li>`)
      .join("");
    slides.push({ kind: "fil", html: `<h2 class="tv-title">Fil marchés &amp; monde</h2><ul class="tv-tape">${rows}</ul>` });
  }
  if (lastCalendarEvents && lastCalendarEvents.length) {
    const rows = lastCalendarEvents
      .filter((event) => impactClass(event.impact) === "high")
      .slice(0, 8)
      .map(
        (event) =>
          `<li><span class="impact impact-high">${esc(event.impact || "High")}</span><span class="event-when">${esc(eventTime(event))}</span><span class="event-country">${esc(event.country)}</span> ${esc(event.title)}</li>`
      )
      .join("");
    if (rows) {
      slides.push({ kind: "échéances", html: `<h2 class="tv-title">Échéances économiques</h2><ul class="tv-agenda">${rows}</ul>` });
    }
  }
  return slides;
}

function renderTvSlide() {
  if (!tvOverlay) return;
  const slides = tvSlides();
  if (!slides.length) return;
  if (tvSlideIndex >= slides.length) tvSlideIndex = 0;
  const slide = slides[tvSlideIndex];
  tvOverlay.innerHTML = `<p class="tv-counter">${tvSlideIndex + 1} / ${slides.length} · ${esc(slide.kind)}</p>
    <div class="tv-slide">${slide.html}</div>
    <p class="tv-hint">Échap pour quitter · rotation automatique toutes les 15 s</p>`;
}

function enterTvMode() {
  if (!tvOverlay) return;
  if (!tvSlides().length) {
    showBanner("Mode TV : aucune donnée à afficher pour l'instant.", "info");
    return;
  }
  tvOverlay.classList.remove("hidden");
  if (document.body && document.body.classList) document.body.classList.add("tv-open");
  tvSlideIndex = 0;
  renderTvSlide();
  if (tvTimer !== null) clearInterval(tvTimer);
  tvTimer = setInterval(() => {
    tvSlideIndex += 1;
    renderTvSlide();
  }, 15000);
}

function exitTvMode() {
  if (tvTimer !== null) {
    clearInterval(tvTimer);
    tvTimer = null;
  }
  if (tvOverlay) tvOverlay.classList.add("hidden");
  if (document.body && document.body.classList) document.body.classList.remove("tv-open");
}

if (tvBtn) {
  tvBtn.addEventListener("click", () => {
    if (tvOverlay && !tvOverlay.classList.contains("hidden")) exitTvMode();
    else enterTvMode();
  });
}

/* ---------- Mode récit : un sujet à la fois ---------- */

const storyOverlay = document.getElementById("story-overlay");
let storyIndex = 0;

function openStoryMode(index) {
  if (!storyOverlay) return;
  if (!lastEdition || !lastEdition.items || !lastEdition.items.length) {
    showBanner("Mode récit : générez d'abord une édition.", "info");
    return;
  }
  storyIndex = Math.max(0, Math.min(index || 0, lastEdition.items.length - 1));
  if (document.body && document.body.classList) document.body.classList.add("story-open");
  storyOverlay.classList.remove("hidden");
  renderStory();
}

function renderStory() {
  if (!storyOverlay || !lastEdition) return;
  const items = lastEdition.items;
  const item = items[storyIndex];
  if (!item) {
    closeStory();
    return;
  }
  const color = topicColor(normalizeTopic(item.topic));
  const dots = items
    .map((_, i) => `<span class="story-dot${i === storyIndex ? " on" : ""}"></span>`)
    .join("");
  const paragraphs = String(item.summary || "")
    .split(/\n{2,}/)
    .filter((paragraph) => paragraph.trim())
    .map((paragraph) => `<p>${esc(paragraph.trim())}</p>`)
    .join("");
  storyOverlay.innerHTML = `
    <header class="story-top">
      <span class="region-badge" style="border-color:${color};color:${color}">${esc(item.region || "Monde")}</span>
      <span class="story-topic">${esc(normalizeTopic(item.topic))}</span>
      <span class="story-pos">${storyIndex + 1} / ${items.length}</span>
      <button class="story-close btn-ghost" type="button">✕ Fermer (Échap)</button>
    </header>
    <div class="story-progress" aria-hidden="true">${dots}</div>
    <div class="story-card">
      <h2>${esc(item.title)}</h2>
      <div class="story-body">${paragraphs}</div>
      ${item.source_url ? `<p class="source-line">Source : <a href="${esc(item.source_url)}" target="_blank" rel="noopener noreferrer">${esc(item.source_name || item.source_url)}</a></p>` : ""}
      <div class="story-nav">
        <button class="btn-ghost story-prev" type="button">← Précédent</button>
        <button class="btn-primary story-next" type="button">${storyIndex + 1 < items.length ? "Sujet suivant →" : "Revenir au début"}</button>
      </div>
    </div>`;
  const close = storyOverlay.querySelector(".story-close");
  if (close) close.addEventListener("click", closeStory);
  const prev = storyOverlay.querySelector(".story-prev");
  if (prev) prev.addEventListener("click", () => storyStep(-1));
  const next = storyOverlay.querySelector(".story-next");
  if (next) next.addEventListener("click", () => storyStep(1));
}

function storyStep(delta) {
  if (!lastEdition || !lastEdition.items || !lastEdition.items.length) return;
  const total = lastEdition.items.length;
  storyIndex = (storyIndex + delta + total) % total;
  renderStory();
}

function closeStory() {
  if (storyOverlay) storyOverlay.classList.add("hidden");
  if (document.body && document.body.classList) document.body.classList.remove("story-open");
}

/* ---------- Favoris « à lire plus tard » (localStorage) ---------- */

const FAVS_KEY = "newsperso-favs";

function readFavs() {
  try {
    const parsed = JSON.parse(localStorage.getItem(FAVS_KEY) || "[]");
    return Array.isArray(parsed) ? parsed : [];
  } catch (e) {
    return [];
  }
}

function writeFavs(list) {
  try {
    localStorage.setItem(FAVS_KEY, JSON.stringify(list.slice(0, 100)));
  } catch (e) { /* stockage indisponible */ }
}

function isFavorite(url) {
  return readFavs().some((fav) => fav.url === url);
}

function toggleFavorite(url, title, source) {
  if (!url) return;
  const existed = isFavorite(url);
  const favs = readFavs().filter((fav) => fav.url !== url);
  if (!existed) {
    favs.unshift({ url, title: title || url, source: source || "", ts: Date.now() });
  }
  writeFavs(favs);
  renderFavs();
  renderTapeList(lastTape);
}

function renderFavs() {
  const panel = document.getElementById("favs-panel");
  const list = document.getElementById("favs-list");
  if (!panel || !list) return;
  const favs = readFavs();
  if (!favs.length) {
    panel.classList.add("hidden");
    list.innerHTML = "";
    return;
  }
  panel.classList.remove("hidden");
  list.innerHTML = favs
    .map(
      (fav) => `<li><a href="${esc(fav.url)}" target="_blank" rel="noopener noreferrer">
          <span class="tape-title">${esc(fav.title)}</span>
          ${fav.source ? `<span class="tape-source">${esc(fav.source)}</span>` : ""}
        </a><button class="fav-btn" type="button" data-fav="${esc(fav.url)}" title="Retirer des favoris">✕</button></li>`
    )
    .join("");
  list.querySelectorAll(".fav-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      toggleFavorite(btn.dataset.fav, "", "");
    });
  });
}

renderFavs();

/* ---------- Notifications navigateur ---------- */

function notifySupported() {
  return typeof Notification !== "undefined";
}

function sendNotification(title, body) {
  if (!notifySupported() || Notification.permission !== "granted") return;
  try {
    new Notification(title, { body });
  } catch (e) { /* création impossible */ }
}

function requestNotifyPermission() {
  if (!notifySupported()) {
    showBanner("Ce navigateur ne prend pas en charge les notifications.", "info");
    return;
  }
  try {
    Notification.requestPermission().then((permission) => {
      if (permission === "granted") {
        sendNotification(
          "newsperso",
          "Notifications activées : vous serez prévenu quand l'édition est prête et avant les échéances majeures."
        );
      } else {
        showBanner("Notifications refusées : réactivez-les dans les réglages du navigateur.", "info");
      }
    });
  } catch (e) { /* API indisponible */ }
}

let notifiedEditionChecked = false;

async function checkEditionNotification() {
  if (!notifySupported() || notifiedEditionChecked) return;
  let permission = "";
  try {
    permission = Notification.permission;
  } catch (e) {
    return;
  }
  if (permission !== "granted") return;
  notifiedEditionChecked = true; // une seule vérification par chargement de page
  let editions = [];
  try {
    editions = await api("/api/editions");
  } catch (e) {
    return;
  }
  if (!editions || !editions.length) return;
  const latest = editions[0];
  let lastSeen = null;
  try {
    lastSeen = localStorage.getItem("newsperso-last-notified-edition");
  } catch (e) {
    return;
  }
  if (lastSeen === null) {
    // Première exécution : on enregistre sans notifier (pas de bruit au démarrage).
    try {
      localStorage.setItem("newsperso-last-notified-edition", String(latest.id));
    } catch (e) { /* stockage indisponible */ }
    return;
  }
  if (Number(lastSeen) < Number(latest.id)) {
    try {
      localStorage.setItem("newsperso-last-notified-edition", String(latest.id));
    } catch (e) { /* stockage indisponible */ }
    sendNotification("Édition prête ✅", latest.headline || frenchDate(latest.edition_date));
  }
}

function checkHighEventNotifications(events) {
  if (!notifySupported() || !events || !events.length) return;
  let permission = "";
  try {
    permission = Notification.permission;
  } catch (e) {
    return;
  }
  if (permission !== "granted") return;
  const nowMs = Date.now();
  const dayKey = new Date(nowMs).toISOString().slice(0, 10);
  for (const event of events) {
    if (impactClass(event.impact) !== "high" || !event.datetime_iso) continue;
    const whenMs = new Date(event.datetime_iso).getTime();
    if (isNaN(whenMs) || whenMs < nowMs || whenMs - nowMs > 30 * 60000) continue;
    const key = `newsperso-notified-${dayKey}-${event.datetime_iso}`;
    let already = false;
    try {
      already = localStorage.getItem(key) === "1";
    } catch (e) { /* stockage indisponible */ }
    if (already) continue;
    try {
      localStorage.setItem(key, "1");
    } catch (e) { /* stockage indisponible */ }
    sendNotification(
      `Échéance majeure ${countdownLabel(whenMs, nowMs)}`,
      `${event.title} (${event.country})`
    );
  }
}

/* ---------- Watchlist : alertes de seuil sur les marchés ---------- */

const WATCH_KEY = "newsperso-watch";

function readWatch() {
  try {
    const parsed = JSON.parse(localStorage.getItem(WATCH_KEY) || "[]");
    return Array.isArray(parsed) ? parsed : [];
  } catch (e) {
    return [];
  }
}

function writeWatch(list) {
  try {
    localStorage.setItem(WATCH_KEY, JSON.stringify(list.slice(0, 20)));
  } catch (e) { /* stockage indisponible */ }
}

function renderWatchlistForm(zone) {
  if (!zone) return;
  const rules = readWatch();
  const options = (lastLiveIndicators || [])
    .map((indicator) => `<option value="${esc(indicator.symbol)}">${esc(indicator.label)}</option>`)
    .join("");
  const rows = rules
    .map(
      (rule, index) =>
        `<li><span class="watch-rule">${esc(rule.label || rule.symbol)} ${rule.direction === "below" ? "≤" : "≥"} ${esc(String(rule.threshold))}</span><button class="watch-del" type="button" data-index="${index}" title="Supprimer cette alerte">✕</button></li>`
    )
    .join("");
  zone.innerHTML = `
    <h4>🔔 Alertes de seuil</h4>
    ${rules.length ? `<ul class="watch-rules">${rows}</ul>` : '<p class="panel-hint">Aucune alerte pour l\'instant. Choisissez un indicateur et un seuil : vous serez alerté quand il franchira la ligne.</p>'}
    <form class="watch-form" id="watch-form">
      <select id="watch-symbol" aria-label="Indicateur suivi">${options}</select>
      <select id="watch-direction" aria-label="Direction de l'alerte">
        <option value="above">au-dessus de</option>
        <option value="below">en dessous de</option>
      </select>
      <input id="watch-threshold" type="number" step="any" placeholder="Seuil" aria-label="Seuil" />
      <button class="btn-ghost" type="submit">Suivre</button>
    </form>`;
  const form = zone.querySelector("#watch-form");
  if (form) {
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const symbolInput = zone.querySelector("#watch-symbol");
      const directionInput = zone.querySelector("#watch-direction");
      const thresholdInput = zone.querySelector("#watch-threshold");
      const symbol = symbolInput ? symbolInput.value : "";
      const direction = directionInput ? directionInput.value : "above";
      const threshold = thresholdInput ? Number(thresholdInput.value) : NaN;
      if (!symbol || !isFinite(threshold)) {
        showBanner("Alerte : choisissez un indicateur et saisissez un seuil numérique.", "info");
        return;
      }
      const indicator = (lastLiveIndicators || []).find((ind) => ind.symbol === symbol);
      const rules = readWatch();
      rules.push({
        symbol,
        label: indicator ? indicator.label : symbol,
        kind: indicator ? indicator.kind : "",
        direction,
        threshold,
      });
      writeWatch(rules);
      renderWatchlistForm(zone);
    });
  }
  zone.querySelectorAll(".watch-del").forEach((btn) => {
    btn.addEventListener("click", () => {
      const rules = readWatch();
      rules.splice(Number(btn.dataset.index), 1);
      writeWatch(rules);
      renderWatchlistForm(zone);
    });
  });
}

function checkWatchlist(indicators) {
  const rules = readWatch();
  if (!rules.length || !indicators || !indicators.length) return;
  const dayKey = new Date().toISOString().slice(0, 10);
  for (const rule of rules) {
    const indicator = indicators.find((ind) => ind.symbol === rule.symbol);
    if (!indicator || indicator.value == null) continue;
    const value = Number(indicator.value);
    if (!isFinite(value)) continue;
    const threshold = Number(rule.threshold);
    const hit = rule.direction === "below" ? value <= threshold : value >= threshold;
    if (!hit) continue;
    const key = `newsperso-watch-alert-${dayKey}-${rule.symbol}-${rule.direction}-${rule.threshold}`;
    let already = false;
    try {
      already = localStorage.getItem(key) === "1";
    } catch (e) { /* stockage indisponible */ }
    if (already) continue;
    try {
      localStorage.setItem(key, "1");
    } catch (e) { /* stockage indisponible */ }
    const message = `${indicator.label} a franchi votre seuil : ${formatIndicatorValue(indicator)} (${rule.direction === "below" ? "≤" : "≥"} ${rule.threshold})`;
    showBanner(`🔔 Alerte : ${message}`);
    sendNotification("Alerte de seuil franchie", message);
    playAlertTick();
  }
}

/* ═══════════════ La Température du monde + parallaxe du ciel ═══════════════ */

const MOOD_TENSION_WORDS = [
  "guerre", "conflit", "missile", "frappe", "offensive", "cessez-le-feu",
  "sanctions", "nucléaire", "attaque", "raid", "incursion", "évacuation",
  "tension", "crise",
];

function computeWorldMood() {
  // Indice 0-100 calculé 100 % localement, à partir des données déjà présentes
  // à l'écran : échéances économiques majeures sous 24 h, signaux de tension
  // dans le fil, et volatilité des marchés. Aucun appel réseau supplémentaire.
  let score = 30;
  const nowMs = Date.now();
  const horizon = nowMs + 24 * 3600 * 1000;
  const highEvents = (lastCalendarEvents || []).filter((event) => {
    if (impactClass(event.impact) !== "high" || !event.datetime_iso) return false;
    const when = new Date(event.datetime_iso).getTime();
    return !isNaN(when) && when >= nowMs && when <= horizon;
  });
  score += Math.min(26, highEvents.length * 9);
  const conflictItems = (lastTape || []).filter((item) => {
    const text = String(item.title || "").toLowerCase();
    return MOOD_TENSION_WORDS.some((word) => text.includes(word));
  });
  score += Math.min(24, conflictItems.length * 4);
  const moves = (lastLiveIndicators || []).map(
    (indicator) => Math.abs(Number(indicator.change_pct) || 0)
  );
  const maxMove = moves.length ? Math.max(...moves) : 0;
  if (maxMove >= 2) score += 18;
  else if (maxMove >= 1) score += 10;
  score = Math.max(0, Math.min(100, Math.round(score)));
  const label = score < 35 ? "Calme" : score < 55 ? "Attentif" : score < 75 ? "Agité" : "Tendu";
  return { score, label, highEvents, conflictCount: conflictItems.length, maxMove };
}

function renderMoodBand() {
  const zone = document.getElementById("mood-band");
  if (!zone) return;
  const hasData = (lastTape || []).length || (lastCalendarEvents || []).length;
  if (!hasData) {
    zone.classList.add("hidden");
    return;
  }
  const mood = computeWorldMood();
  const hour = new Date().getHours();
  const greeting = hour < 5 ? "Nuit calme 🌙" : hour < 12 ? "Bonjour ☀️" : hour < 18 ? "Bel après-midi 🌤" : "Bonsoir 🌆";
  const details = [];
  if (mood.highEvents.length) {
    const n = mood.highEvents.length;
    details.push(`${n} échéance${n > 1 ? "s" : ""} majeure${n > 1 ? "s" : ""} sous 24 h`);
  }
  if (mood.conflictCount) {
    const n = mood.conflictCount;
    details.push(`${n} sign${n > 1 ? "aux" : "al"} de tension dans le fil`);
  }
  if (mood.maxMove >= 1) {
    details.push(`marchés mobiles (±${mood.maxMove.toFixed(1).replace(".", ",")} %)`);
  }
  zone.classList.remove("hidden");
  zone.innerHTML = `<span class="mood-greeting">${esc(greeting)}</span>
    <span class="mood-gauge" title="Indice calculé localement : échéances majeures à venir, signaux de tension dans le fil, volatilité des marchés. Aucune donnée ne quitte votre machine.">
      <span class="mood-track"><span class="mood-fill mood-${mood.label.toLowerCase()}" style="width:${mood.score}%"></span></span>
      <span class="mood-score">${mood.score} / 100 · ${esc(mood.label)}</span>
    </span>
    <span class="mood-details">${esc(details.join(" · ") || "le monde tourne au ralenti")}</span>`;
}

function attachParallax() {
  // Le ciel suit discrètement la souris (aurores et étoiles à des vitesses
  // différentes) — désactivé si l'utilisateur préfère réduire les animations.
  if (typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    return;
  }
  document.addEventListener("mousemove", (event) => {
    const root = document.documentElement;
    if (!root || !root.style || typeof root.style.setProperty !== "function") return;
    const x = (event.clientX / (window.innerWidth || 1)) - 0.5;
    const y = (event.clientY / (window.innerHeight || 1)) - 0.5;
    root.style.setProperty("--mx", x.toFixed(3));
    root.style.setProperty("--my", y.toFixed(3));
  });
}

attachParallax();
