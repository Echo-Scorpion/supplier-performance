"""Generate a portable offline walkthrough from only the supplied fictional cases."""

import argparse
import io
from contextlib import redirect_stderr, redirect_stdout
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from supplier_performance.cli import main
from supplier_performance.reporting import resource
from supplier_performance.storage import atomic_write, encode, parse_json, protect_paths
from tools.generate_history import generate, threshold_history

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
SCENARIOS = ROOT / "scenarios"

PAGES = [
    (
        "moved",
        "01 · Purchasing",
        "Which promise counted?",
        "Compare both physical commitments with a later update and an eight-piece need.",
    ),
    (
        "held",
        "02 · Quality",
        "Who follows up?",
        "Separate a three-piece hold from a six-piece supplier balance.",
    ),
    (
        "planner",
        "03 · Production",
        "Can the 25-piece job start?",
        "Follow 48 ordered pieces from the gate to free stock and protected reservations.",
    ),
    (
        "correction",
        "04 · Dispute",
        "What changed the verdict?",
        "Compare the original Friday arrival with corrected Tuesday evidence.",
    ),
    (
        "returns",
        "05 · Receiving",
        "What remains after a return?",
        "Trace each 24-piece receipt and a 12-piece return under agreement A-12.",
    ),
    (
        "quantity",
        "06 · Inspection",
        "What protects the next job?",
        "Compare an earlier quality slot with a rush shipment for 30 of 100 pieces.",
    ),
    (
        "competing",
        "07 · Planning",
        "Who would lose stock?",
        "Test a transfer, two expedites and changes to the production sequence.",
    ),
    (
        "forecast",
        "08 · Validation",
        "Is a forecast an improvement?",
        "Inspect the strongest simple comparison, late quantities, errors and uncertainty.",
    ),
    (
        "shift",
        "09 · Process change",
        "When should we stop predicting?",
        "The West plant removes its usual delay. Check abstentions and false alarms.",
    ),
]


def index():
    links = "".join(
        f'<a class="panel padded stack" href="{file}.html"><span class="kicker">{role}</span>'
        f"<h2>{escape(title)}</h2><p>{escape(text)}</p><b>Open review →</b></a>"
        for file, role, title, text in PAGES
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
<title>Supply review · Worked cases</title><style>{resource("theme.css")}
.cards{{display:grid; grid-template-columns:repeat(auto-fit,minmax(min(335px,100%),1fr));gap:16px}}
a.panel{{text-decoration:none;color:var(--ink);grid-template-rows:auto auto 1fr auto;gap:10px}}
a:hover{{border-color:var(--sea);background:#fcfffc}} a.panel b{{color:var(--sea);font-size:14px}}
.title{{max-width:720px}} h1{{margin-bottom:12px}}
</style></head>
<body><header><div class="frame"><b class="brand"><span aria-hidden="true"><i></i><i></i><i></i></span>Supply review</b>
<span class="offline">Offline · Fictional examples</span></div></header>
<main class="frame"><div class="title"><div class="kicker">Nine worked decisions</div>
<h1>Which promise can production trust?</h1>
<p>Start with a purchase release, trace what cleared inspection and see which material a job can actually use.
Each review opens locally and includes its supporting evidence.</p></div>
<div class="cards">{links}</div><footer>Fictional cases only. No purchases, inventory changes or production releases are made.</footer></main></body></html>""".encode(
        "utf-8"
    )


def demo(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    targets = {name + suffix for name, *_ in PAGES for suffix in (".html", ".json", ".csv")}
    targets.add("index.html")
    targets.add("planner.handoff.json")
    for p in folder.iterdir():
        if p.name not in targets or p.is_symlink() or not p.is_file():
            raise ValueError("Use a dedicated output folder for the worked cases")
    with TemporaryDirectory(prefix="worked cases ") as tmp:
        tmp = Path(tmp)
        archive = tmp / "local.db"

        def run(name, *options):
            args = [
                *options,
                "--report",
                folder / (name + ".html"),
                "--evidence",
                folder / (name + ".json"),
            ]
            if "--evaluate" not in options:
                args += ["--table", folder / (name + ".csv")]
            errors = io.StringIO()
            with redirect_stdout(io.StringIO()), redirect_stderr(errors):
                status = main(list(map(str, args)))
            if status:
                raise ValueError(f"Could not generate {name} ({errors.getvalue()})")
            print("Generated", name, flush=True)
            return parse_json((folder / (name + ".json")).read_bytes())

        run(
            "moved",
            EXAMPLES / "01-moved-promise",
            "--as-of",
            "2027-01-09",
            "--requests",
            SCENARIOS / "moved-requests.json",
        )
        run("held", EXAMPLES / "02-held-and-open", "--as-of", "2027-01-15")
        packet = SCENARIOS / "pack-and-hold.json"
        planning = ["--requests", SCENARIOS / "planning-requests.json", "--archive", archive]
        original = run("planner", packet, *planning, "--handoff", folder / "planner.handoff.json")
        corrected = parse_json(packet.read_bytes())
        second = next(e for e in corrected["events"] if e["id"] == "E06")
        corrected["events"].append(
            {
                **second,
                "at": "2027-01-19T07:55:00-05:00",
                "id": "C01",
                "supersedes": "E06",
                "reason": "The carrier record confirms Tuesday arrival. Friday was a dispatch notification.",
                "recorded_at": "2027-01-20T12:00:00-05:00",
            }
        )
        corrected_packet = tmp / "corrected.json"
        corrected_packet.write_bytes(encode(corrected))
        updated = run(
            "correction",
            corrected_packet,
            *planning,
            "--known-at",
            "2027-01-20T12:00:00-05:00",
            "--compare",
            original["snapshot"],
        )
        if original["met_frozen"] != 1 or updated["met_frozen"] != 0:
            raise RuntimeError("Unexpected correction decision")
        run("returns", SCENARIOS / "pack-and-return.json")
        history = tmp / "history.json"
        expanded = generate()
        expanded["rows"].extend(threshold_history()["rows"])
        history.write_bytes(encode(expanded))
        run(
            "quantity",
            SCENARIOS / "quantity-review.json",
            "--history",
            history,
            "--requests",
            SCENARIOS / "quantity-requests.json",
            "--options",
            SCENARIOS / "quality-options.json",
        )
        run(
            "competing",
            SCENARIOS / "competing-jobs.json",
            "--options",
            SCENARIOS / "compare-options.json",
        )
        for name in ("forecast", "shift"):
            history.write_bytes(encode(generate(shifted=name == "shift")))
            run(name, "--evaluate", history)
    atomic_write(folder / "index.html", index())


def bundle(folder, path):
    """Package the fictional reports, planner observation and distribution notices."""
    notices = {name: ROOT / name for name in ("LICENSE", "NOTICE", "THIRD_PARTY.md")}
    protect_paths([folder, *notices.values()], [path])
    buffer = io.BytesIO()
    names = ["index.html", "planner.handoff.json", *(page[0] + ".html" for page in PAGES)]
    files = {name: folder / name for name in names} | notices
    with ZipFile(buffer, "w") as archive:
        for name, source in files.items():
            archive.writestr(ZipInfo(name), source.read_bytes(), compress_type=ZIP_DEFLATED)
    buffer.seek(0)
    with ZipFile(buffer) as archive:
        if archive.testzip() is not None or archive.namelist() != list(files):
            raise ValueError("Failed to verify the walkthrough")
    atomic_write(path, buffer.getvalue())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?", default=Path("work/demo"))
    parser.add_argument(
        "--zip",
        type=Path,
        help="Also package the nine HTML reports and planner read outside the demo directory",
    )
    args = parser.parse_args()
    demo(args.directory)
    if args.zip:
        bundle(args.directory, args.zip)
