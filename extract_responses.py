"""Re-parse cached petition HTML to extract full timeline texts and authority
responses. No network: reads data/raw/<pid>.html.gz written by scraper.py.

Output: data/responses.jsonl — one record per petition that has a timeline:
  {pid, status, title, date_published, votes, threshold,
   threshold_date,            # newest signature ts -> moment threshold reached
   events: [{date, label, text}],
   response_date,             # date of first "Відповідь" event (DD.MM.YYYY -> ISO)
   response_text,             # full text of the response/decision (refusal ground)
   decision_text}             # text of the "Розгляд/Результати розгляду" event
"""

import gzip
import json
import re
from pathlib import Path

from lxml import html as lhtml

DATA_DIR = Path(__file__).parent / "data"
RAW_DIR = DATA_DIR / "raw"
PETITIONS = DATA_DIR / "petitions.jsonl"
OUT = DATA_DIR / "responses.jsonl"

RESPONSE_LABELS = ("Відповідь",)
DECISION_LABELS = ("Розгляд петиції", "Результати розгляду", "Рішення",
                   "Стан опрацювання")


def clean(text: str) -> str:
    return " ".join((text or "").split())


def ddmmyyyy_to_iso(value: str) -> str:
    m = re.match(r"(\d{2})\.(\d{2})\.(\d{4})", value or "")
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else ""


def parse_events(tree) -> list[dict]:
    events = []
    for block in tree.xpath('//div[contains(@class,"date-pet-hronika")]'):
        date = clean(block.text_content())[:10]
        if not re.match(r"\d{2}\.\d{2}\.\d{4}", date):
            continue
        sib = block.xpath(
            './following-sibling::div[contains(@class,"pet-hronika")][1]'
        )
        label, text = "", ""
        if sib:
            label_nodes = sib[0].xpath('.//div[@class="text-pet-hronika"]/a[1]')
            label = clean(label_nodes[0].text_content()) if label_nodes else ""
            body = sib[0].xpath('.//div[contains(@class,"blk-txt")]')
            text = clean(body[0].text_content()) if body else ""
        events.append({"date": date, "label": label, "text": text})
    return events


def pick(events, labels):
    """First event whose label starts with any of `labels`."""
    for e in events:
        for prefix in labels:
            if e["label"].startswith(prefix):
                return e
    return None


def main() -> None:
    rows = []
    with open(PETITIONS, encoding="utf-8") as f:
        for line in f:
            rows.append(json.loads(line))

    written = 0
    with open(OUT, "w", encoding="utf-8") as out_f:
        for rec in rows:
            raw_path = RAW_DIR / f"{rec['pid']}.html.gz"
            if not raw_path.exists():
                continue
            src = gzip.open(raw_path, "rt", encoding="utf-8").read()
            tree = lhtml.fromstring(src)
            events = parse_events(tree)
            if not events:
                continue

            response = pick(events, RESPONSE_LABELS)
            decision = pick(events, DECISION_LABELS)
            sigs = rec.get("last_signatures") or []
            threshold_date = sigs[0][:10] if sigs else ""

            out_f.write(json.dumps({
                "pid": rec["pid"],
                "status": rec.get("status", ""),
                "title": rec["title"],
                "date_published": rec.get("date_published", ""),
                "votes": rec.get("votes"),
                "threshold": rec.get("threshold"),
                "threshold_date": threshold_date,
                "events": events,
                "response_date": ddmmyyyy_to_iso(response["date"]) if response else "",
                "response_text": (response["text"] if response else "")[:4000],
                "decision_text": (decision["text"] if decision else "")[:4000],
            }, ensure_ascii=False) + "\n")
            written += 1

    print(f"wrote {OUT}: {written} petitions with timelines")


if __name__ == "__main__":
    main()
