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
  return div.innerHTML;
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
  list.innerHTML = errors
    .map(
      (entry) => `
      <li>
        <span class="error-date">${esc(entry.created_at.replace("T", " "))}</span>
        ${entry.code ? `<button class="error-code" type="button" data-code="${esc(entry.code)}" title="Cliquez pour copier le code d'erreur">${esc(entry.code)}</button>` : ""}
        <span class="error-message" title="${esc(entry.message)}">${esc(entry.message)}</span>
      </li>`
    )
    .join("");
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
    <span class="indicator-value">${formatIndicatorValue(indicator)}</span>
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
    ${indicatorsGrid(indicators)}`;
  zone.querySelectorAll(".indicator-card").forEach((el) => {
    el.addEventListener("click", () => {
      chartSymbol = chartSymbol === el.dataset.symbol ? null : el.dataset.symbol;
      renderLiveIndicators(lastLiveIndicators);
    });
  });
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
      (item) => `<li><a href="${esc(item.url)}" target="_blank" rel="noopener noreferrer">
          <span class="tape-source">${esc(item.source)}</span>
          <span class="tape-title">${esc(item.title)}</span>
          ${(item.sources_count || 1) > 1 ? `<span class="tape-x" title="Repris par ${esc(String(item.sources_count))} rédactions">×${esc(String(item.sources_count))}</span>` : ""}
          <span class="tape-cat">${esc(item.category || "Monde")}</span>
          <span class="tape-time">${esc(relativeTime(item.published_at))}</span>
        </a></li>`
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
  const todayEvents = (events || []).filter(
    (event) => event.datetime_iso && parisDayKey(event.datetime_iso) === today
  );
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
    ${indicatorsHtml(edition.indicators)}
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
      <a href="/api/editions/${edition.id}/export.md" download>
        <button class="btn-ghost">Exporter en Markdown</button>
      </a>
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
    return;
  }
  detail.innerHTML =
    '<p class="article-loading"><span class="spinner"></span> Rédaction de l’article détaillé…</p>';
  try {
    const result = await api(`/api/items/${itemId}/article`, { method: "POST" });
    item.article = result.article;
    renderArticle(detail, result.article);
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

refreshStatus().then(refreshEditions).then(refreshErrors);
refreshTerminal();
setInterval(refreshTerminal, 60000);
