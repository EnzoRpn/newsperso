"""Vue imprimable d'une édition — PDF via la boîte d'impression du navigateur.

Renvoie une page HTML autonome, optimisée pour l'impression (fond blanc,
typographie presse) ; le navigateur ouvre la boîte d'impression au chargement
et propose « Enregistrer au format PDF ». Aucune dépendance, aucun service
externe : le PDF est produit par le moteur d'impression du navigateur.
"""

from __future__ import annotations

import html
from collections.abc import Iterable

from .database import today_key


def _escape(value: object) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _items_by_topic(items: Iterable) -> list[tuple[str, list]]:
    order: list[str] = []
    grouped: dict[str, list] = {}
    for item in items:
        topic = item.get("topic") or "Autre"
        if topic not in grouped:
            grouped[topic] = []
            order.append(topic)
        grouped[topic].append(item)
    return [(topic, grouped[topic]) for topic in order]


def render_print_html(edition: dict) -> str:
    """Page HTML autonome et imprimable pour une édition."""
    item_rows: list[str] = []
    for topic, items in _items_by_topic(edition.get("items") or []):
        cards: list[str] = []
        for item in items:
            source = (
                f'<a href="{_escape(item.get("source_url"))}">'
                f"{_escape(item.get('source_name') or item.get('source_url'))}</a>"
                if item.get("source_url")
                else _escape(item.get("source_name") or "source inconnue")
            )
            cards.append(
                f"""<article class="card">
      <p class="region">{_escape(item.get("region") or "Monde")}</p>
      <h3>{_escape(item.get("title"))}</h3>
      <p>{_escape(item.get("summary"))}</p>
      <p class="source">Source&nbsp;: {source}</p>
    </article>"""
            )
        item_rows.append(
            f'<section><h2 class="topic">{_escape(topic)}</h2>{"".join(cards)}</section>'
        )

    essential = "".join(
        f"<li>{_escape(point)}</li>" for point in edition.get("essential") or []
    )

    indicator_rows: list[str] = []
    for indicator in edition.get("indicators") or []:
        change = indicator.get("change_pct")
        change_text = "n/d" if change is None else f"{change:+.2f} %".replace(".", ",")
        value = indicator.get("value")
        value_text = (
            "n/d"
            if value is None
            else f"{value:,.2f}".replace(",", " ").replace(".", ",")
        )
        indicator_rows.append(
            "<tr>"
            f"<td>{_escape(indicator.get('label'))}</td>"
            f"<td>{_escape(indicator.get('kind'))}</td>"
            f"<td class='num'>{value_text}</td>"
            f"<td class='num'>{change_text}</td>"
            f"<td>{_escape(indicator.get('source'))}</td>"
            "</tr>"
        )
    indicators_block = (
        f"""<section>
      <h2 class="topic">Marchés &amp; indicateurs</h2>
      <table>
        <thead><tr><th>Indicateur</th><th>Type</th><th>Valeur</th><th>Variation</th><th>Source</th></tr></thead>
        <tbody>{"".join(indicator_rows)}</tbody>
      </table>
    </section>"""
        if indicator_rows
        else ""
    )

    agenda_rows: list[str] = []
    for event in edition.get("economic_agenda") or []:
        agenda_rows.append(
            "<tr>"
            f"<td>{_escape(event.get('impact'))}</td>"
            f"<td>{_escape(event.get('country'))}</td>"
            f"<td>{_escape(event.get('title'))}</td>"
            "</tr>"
        )
    agenda_block = (
        f"""<section>
      <h2 class="topic">Ce que le marché attend</h2>
      <table>
        <thead><tr><th>Impact</th><th>Pays</th><th>Événement</th></tr></thead>
        <tbody>{"".join(agenda_rows)}</tbody>
      </table>
    </section>"""
        if agenda_rows
        else ""
    )

    generated = _escape(edition.get("edition_date") or today_key())
    provider = _escape(edition.get("provider") or "")
    model = _escape(edition.get("model") or "")

    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8" />
<title>newsperso — édition du {generated}</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{
    font-family: Georgia, "Times New Roman", serif;
    color: #1a1a1a;
    max-width: 800px;
    margin: 0 auto;
    padding: 32px 24px 48px;
    line-height: 1.55;
    background: #ffffff;
  }}
  header {{
    text-align: center;
    border-bottom: 4px double #1a1a1a;
    padding-bottom: 14px;
    margin-bottom: 22px;
  }}
  header .brand {{
    font-family: Helvetica, Arial, sans-serif;
    font-size: 11px;
    letter-spacing: 0.22em;
    text-transform: uppercase;
    color: #555;
    margin: 0 0 6px;
  }}
  header .date {{
    font-family: Helvetica, Arial, sans-serif;
    font-size: 12px;
    color: #555;
    margin: 6px 0 0;
  }}
  h1 {{ font-size: 30px; line-height: 1.2; margin: 8px 0; }}
  h2.topic {{
    font-family: Helvetica, Arial, sans-serif;
    font-size: 13px;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    border-bottom: 1px solid #bbb;
    padding-bottom: 4px;
    margin: 26px 0 12px;
  }}
  .card {{ margin: 0 0 14px; page-break-inside: avoid; }}
  .card h3 {{ margin: 0 0 4px; font-size: 17px; }}
  .card p {{ margin: 0 0 4px; font-size: 14px; }}
  .card .region {{
    font-family: Helvetica, Arial, sans-serif;
    font-size: 10px;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    color: #777;
  }}
  .card .source, .source-line {{ font-size: 12px; color: #555; }}
  .essential {{ background: #f4f1ea; padding: 14px 20px; border-radius: 6px; }}
  .essential li {{ margin: 4px 0; font-size: 14px; }}
  table {{
    width: 100%;
    border-collapse: collapse;
    font-family: Helvetica, Arial, sans-serif;
    font-size: 12px;
  }}
  th, td {{ border: 1px solid #ccc; padding: 5px 8px; text-align: left; }}
  th {{ background: #f0ece2; }}
  td.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  footer {{
    margin-top: 28px;
    border-top: 1px solid #bbb;
    padding-top: 10px;
    font-family: Helvetica, Arial, sans-serif;
    font-size: 11px;
    color: #666;
    display: flex;
    justify-content: space-between;
    gap: 12px;
  }}
  .no-print {{
    font-family: Helvetica, Arial, sans-serif;
    font-size: 13px;
    background: #f4f1ea;
    border: 1px solid #d8d2c2;
    border-radius: 8px;
    padding: 10px 14px;
    margin-bottom: 20px;
  }}
  @media print {{
    .no-print {{ display: none; }}
    body {{ padding: 0; }}
  }}
</style>
</head>
<body>
<p class="no-print">
  La boîte d'impression s'ouvre automatiquement — choisissez
  <b>« Enregistrer au format PDF »</b> comme destination.
  Si rien ne s'ouvre, faites <b>Ctrl+P</b> (ou ⌘+P).
</p>
<header>
  <p class="brand">newsperso · votre briefing quotidien sur le monde</p>
  <h1>{_escape(edition.get("headline"))}</h1>
  <p class="date">Édition du {generated}</p>
</header>
<section class="essential">
  <h2 class="topic">L'essentiel</h2>
  <ol>{essential}</ol>
</section>
{"".join(item_rows)}
{indicators_block}
{agenda_block}
<footer>
  <span>newsperso · édition générée via {provider} · {model}</span>
  <span>Document généré localement — aucun service externe</span>
</footer>
<script>
  window.addEventListener("load", function () {{
    setTimeout(function () {{ window.print(); }}, 350);
  }});
</script>
</body>
</html>"""
