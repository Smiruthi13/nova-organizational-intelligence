"""Regenerates the binary sample documents (PDF, DOCX, EML, VTT) in sample_data/altair.

    .venv\\Scripts\\python scripts\\make_sample_files.py

The PDF is printed by headless Microsoft Edge (already on Windows 11); the DOCX uses
python-docx. Altair Logistics and everyone in it are fictional.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from email.message import EmailMessage
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "sample_data" / "altair"

# ---------------------------------------------------------------- 2024 PDF post-incident review
PDF_META = [("Title", "Ledger Billing Webhook Retry Storm - Post-Incident Review"), ("Project", "Ledger"),
            ("Team", "Payments team"), ("Authors", "Mei Lin Tan, Jonas Weber"), ("Date", "2024-09-12")]
PDF_SECTIONS = [
    ("Summary", [
        "On 9 September 2024 the Ledger billing service sent 380,000 webhook deliveries in four hours after the "
        "Fernhill Retail partner endpoint went down for maintenance.",
        "Partners received duplicate invoice.paid notifications and Fernhill posted 2,140 invoices twice.",
    ]),
    ("Impact", [
        "The webhook worker queue grew from a few hundred to 380,000 pending retries and delayed every other partner by up to 3 hours.",
        "Finance spent two days reversing duplicate postings by hand.",
    ]),
    ("Root cause", [
        "Root cause: the webhook dispatcher retried every failed delivery at a fixed 5 second interval with no backoff and no retry limit.",
        "The payloads carried no idempotency key, so partner systems could not tell a retry from a new event and processed duplicates.",
    ]),
    ("Resolution", [
        "We fixed the retry storm by switching the dispatcher to exponential backoff with full jitter, starting at 30 seconds and capped at 30 minutes.",
        "Every webhook now carries an Idempotency-Key header (the event id) so receivers can safely ignore duplicates.",
        "After 8 failed attempts a delivery moves to a dead-letter queue, and a per-partner circuit breaker pauses deliveries while an endpoint is down.",
    ]),
    ("Lessons learned", [
        "Lesson: never retry outbound webhooks at a fixed interval; always use backoff with jitter and a retry limit.",
        "Lesson: every outbound event must carry an idempotency key, otherwise retries become duplicate business transactions.",
    ]),
    ("Action items", [
        "Jonas Weber to add the retry policy to the shared integration guidelines.",
        "Mei Lin Tan to add a dashboard alert when any partner queue exceeds 5,000 pending deliveries.",
    ]),
]

# ---------------------------------------------------------------- 2025 DOCX decision record
DOCX_META = [("Title", "Map Provider Selection for the Beacon Driver App"), ("Type", "decision"), ("Project", "Beacon"),
             ("Team", "Mobile team"), ("Authors", "Aisha Bello, Marcus Chen"), ("Date", "2025-06-18")]
DOCX_SECTIONS = [
    ("Context", [
        "The Beacon driver app shows a live route map to 3,800 drivers, about 1.2 million map sessions per month.",
        "Many warehouses and rural depots have poor mobile coverage, so drivers need maps that keep working offline.",
    ]),
    ("Options considered", [
        "Google Maps Platform: excellent data and familiar to users, but dynamic map loads were estimated at about $14,000 per month at our volume, and its terms do not allow caching map tiles for offline use.",
        "Mapbox: good offline support, but per-user pricing grows with the driver fleet.",
        "MapLibre GL with self-hosted OpenStreetMap vector tiles: free to use, works fully offline, and tiles are served from our own CDN.",
    ]),
    ("Decision", [
        "We decided to use MapLibre GL with self-hosted OpenStreetMap vector tiles for all Altair map views instead of Google Maps Platform.",
    ]),
    ("Rationale", [
        "The main reasons were offline maps for depots without coverage and the cost: self-hosting costs about $600 per month against roughly $14,000 for Google Maps.",
        "Owning the tile pipeline also lets us add warehouse dock and gate overlays that third-party providers cannot show.",
    ]),
    ("Consequences", [
        "The platform team must run a monthly tile refresh job; stale tiles were accepted as a known risk.",
        "Any future customer-facing map should reuse the same tile service rather than adding a second provider.",
    ]),
]

# ---------------------------------------------------------------- 2026 VTT retrospective (repeats the 2024 mistake)
VTT = """WEBVTT

NOTE
Title: Orion Sprint 14 Retrospective
Type: meeting
Project: Orion
Team: Customer Experience team
Attendees: Sofia Alvarez, Ravi Shah, Ben Carter, Lena Fischer
Date: 2026-12-03

1
00:00:02.000 --> 00:00:09.500
<v Sofia Alvarez>Let's start with what went badly this sprint, the partner delivery notifications.

2
00:00:10.000 --> 00:00:24.000
<v Ravi Shah>When the Northwind Stores endpoint went down on Tuesday, our status dispatcher kept retrying every 10 seconds. The notification queue grew to more than 200,000 pending messages.

3
00:00:24.500 --> 00:00:36.000
<v Ben Carter>And when Northwind came back they received duplicate delivered notifications, some parcels were marked delivered four times and their support team called us.

4
00:00:36.500 --> 00:00:47.000
<v Lena Fischer>The problem is we have no backoff and the payload has no unique id, so they cannot tell a retry from a new event.

5
00:00:47.500 --> 00:00:58.000
<v Sofia Alvarez>Has anyone at Altair dealt with webhook retries like this before? It feels like we are inventing this from scratch.

6
00:00:58.500 --> 00:01:08.000
<v Ravi Shah>Not that I know of. I'll design a retry policy for the status webhooks next sprint.

7
00:01:08.500 --> 00:01:16.000
<v Ben Carter>Something that went well: the new parcel timeline page shipped on time and beta customers like it.
"""

# ---------------------------------------------------------------- 2026 email (proposes reversing the 2025 decision)
EMAIL = {
    "From": "Daniel Okafor <daniel.okafor@altair.example>",
    "To": "Orion team <orion@altair.example>",
    "Subject": "Proposal: use Google Maps Platform for the Orion customer tracking map",
    "Date": "Tue, 08 Dec 2026 09:14:00 +0000",
    "X-Project": "Orion",
    "X-Team": "Product",
}
EMAIL_BODY = """Hi all,

For the public launch of the Orion customer tracking page I would like us to use Google Maps Platform for the live map.
Customers know the Google Maps look, and Street View would help them recognise their delivery address.

I suggest we sign up for Google Maps Platform this month so the frontend team can start integrating before the January launch.
I have not checked the pricing in detail yet, but I expect it to be manageable.

Can someone from the frontend team confirm by Friday whether this works for the tracking map?

Thanks,
Daniel
"""


def _html(meta, sections) -> str:
    head = "".join(f"<div>{escape(k)}: {escape(v)}</div>" for k, v in meta)
    body = "".join(f"<h2>{escape(h)}</h2>" + "".join(f"<p>{escape(p)}</p>" for p in ps) for h, ps in sections)
    return (f"<!DOCTYPE html><html><head><meta charset='utf-8'><style>body{{font:12pt Georgia,serif;margin:2cm}}"
            f"h2{{font:bold 14pt Arial;margin-top:18pt}}div{{font:10pt Arial;color:#333}}</style></head>"
            f"<body>{head}<br>{body}</body></html>")


def _edge() -> str | None:
    for p in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"):
        if Path(p).exists():
            return p
    return shutil.which("msedge") or shutil.which("chromium") or shutil.which("google-chrome")


def make_pdf(target: Path) -> None:
    browser = _edge()
    if not browser:
        print("  skipped PDF (no Edge/Chromium found)")
        return
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "doc.html"
        src.write_text(_html(PDF_META, PDF_SECTIONS), encoding="utf-8")
        subprocess.run([browser, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                        f"--user-data-dir={Path(tmp) / 'profile'}", f"--print-to-pdf={target}", src.as_uri()],
                       check=True, capture_output=True, timeout=120)
    print(f"  wrote {target.name}")


def make_docx(target: Path) -> None:
    import docx
    d = docx.Document()
    for k, v in DOCX_META:
        d.add_paragraph(f"{k}: {v}")
    d.add_paragraph("")
    d.add_heading(DOCX_META[0][1], level=1)
    for h, ps in DOCX_SECTIONS:
        d.add_heading(h, level=2)
        for p in ps:
            d.add_paragraph(p)
    d.save(target)
    print(f"  wrote {target.name}")


def make_eml(target: Path) -> None:
    msg = EmailMessage()
    for k, v in EMAIL.items():
        msg[k] = v
    msg.set_content(EMAIL_BODY)
    target.write_bytes(bytes(msg))
    print(f"  wrote {target.name}")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    make_pdf(OUT / "15_ledger_webhook_retry_storm_pir.pdf")
    make_docx(OUT / "16_beacon_map_provider_decision.docx")
    (OUT / "17_orion_sprint14_retro.vtt").write_text(VTT, encoding="utf-8", newline="\n")
    print("  wrote 17_orion_sprint14_retro.vtt")
    make_eml(OUT / "18_email_orion_google_maps_proposal.eml")


if __name__ == "__main__":
    sys.exit(main())
