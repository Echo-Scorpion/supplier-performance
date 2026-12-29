"""Deterministic, portable exports. Never interpret imported values as markup."""

import csv
import io
from base64 import b64encode
from hashlib import sha256
from pathlib import Path

from .storage import encode


def resource(name):
    # Source trees and installed wheels have these assets beside the module.
    try:
        return (Path(__file__).with_name("resources") / name).read_text(encoding="utf-8")
    except (FileNotFoundError, NotADirectoryError):
        from importlib.resources import files

        return files("supplier_performance").joinpath("resources", name).read_text(encoding="utf-8")


PAGES = {
    "review-v1": ("Supplier review", "review.js"),
    "evaluation-v1": ("Forecast comparison", "evaluation.js"),
}


def render_report(report, *, stylesheet=None):
    """Render trusted local code and inert JSON. A replacement stylesheet is local trusted code."""
    return render_serialized(report["schema"], encode(report), stylesheet=stylesheet)


def render_serialized(schema, encoded, *, stylesheet=None):
    if schema not in PAGES:
        raise ValueError("Unsupported report version")
    title, page = PAGES[schema]
    style = resource("theme.css") if stylesheet is None else stylesheet
    if "</style" in style.lower():
        raise ValueError("Use CSS only for report styling")
    script = resource("common.js") + "\n" + resource(page)
    digest = b64encode(sha256(script.encode("utf-8")).digest()).decode("ascii")
    payload = (
        encoded.decode("utf-8")
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )
    html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; connect-src 'none'; script-src 'sha256-{digest}'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>{title} · Supply review</title>
<style>{style}</style>
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header><div class="frame"><b class="brand"><span aria-hidden="true"><i></i><i></i><i></i></span>Supply review</b><span class="offline">Offline · Local file</span><div id="actions"></div></div></header>
<main id="main" class="frame" tabindex="-1"><noscript>This offline report uses local JavaScript. Open the evidence JSON to read the same decisions without scripts.</noscript></main>
<div id="announce" class="sr" role="status" aria-live="polite"></div>
<script id="payload" type="application/json">{payload}</script>
<script>{script}</script>
</body>
</html>
"""
    return html.encode("utf-8")


def _cell(value):
    if isinstance(value, str) and (
        value.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠"))
        or value.startswith(("\t", "\n", "\r"))
    ):
        return "'" + value
    return value


def reconciliation_table(report):
    """Spreadsheet convenience view. JSON and immutable source data retain exact identifiers."""
    if report["schema"] != "review-v1":
        raise ValueError("Use --table with a release review")
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, quoting=csv.QUOTE_ALL)
    keys = (
        "line",
        "plant",
        "supplier",
        "part",
        "unit",
        "state",
        "ordered",
        "qty",
        "received",
        "outstanding",
        "cleared",
        "first_usable",
        "complete_receipt",
        "complete_usable",
        "original_due",
        "frozen_due",
        "latest_due",
        "met_original",
        "met_frozen",
        "excluded",
        "original_late_qty",
        "frozen_late_qty",
        "route",
        "source",
    )
    stock = ("at_gate", "held", "rejected", "returned", "free", "reserved", "delivered")
    writer.writerow(
        [
            "original_count",
            "frozen_count",
            "scored_lines",
            "snapshot",
            "as_of",
            *("ordered_qty" if k == "qty" else k for k in keys),
            *stock,
            "known_at",
        ]
    )
    for line in report["lines"]:
        row = [report[k] for k in ("met_original", "met_frozen", "scored_lines")]
        row.extend((report.get("snapshot"), report.get("as_of")))
        row.extend(line.get(k) for k in keys)
        row.extend(line.get("stock", {}).get(k) for k in stock)
        row.append(report.get("known_at"))
        writer.writerow(map(_cell, row))
    return stream.getvalue().encode("utf-8-sig")
