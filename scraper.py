"""Scrape all petition detail pages from petition.kyivcity.gov.ua.

Resumable: already-scraped pids (present in data/petitions.jsonl) are skipped.
Output: data/petitions.jsonl (one JSON record per petition)
        data/raw/<pid>.html.gz (raw HTML for re-parsing without re-fetching)
"""

import gzip
import json
import random
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests
from lxml import html as lhtml

BASE_URL = "https://petition.kyivcity.gov.ua/petition/?pid={pid}"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
)
DATA_DIR = Path(__file__).parent / "data"
RAW_DIR = DATA_DIR / "raw"
OUT_FILE = DATA_DIR / "petitions.jsonl"
MISSING_FILE = DATA_DIR / "missing_pids.txt"

CONCURRENCY = 6
MAX_RETRIES = 4
REQUEST_TIMEOUT = 30

write_lock = threading.Lock()
thread_local = threading.local()


def get_session() -> requests.Session:
    if not hasattr(thread_local, "session"):
        session = requests.Session()
        session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "uk-UA,uk;q=0.9,en;q=0.8",
        })
        thread_local.session = session
    return thread_local.session


def text_of(nodes) -> str:
    if not nodes:
        return ""
    return " ".join(nodes[0].text_content().split())


def parse_petition(pid: int, page: str) -> dict:
    """Extract structured record from a petition detail page."""
    tree = lhtml.fromstring(page)

    title = text_of(tree.xpath('//div[@class="petition__name"]/span[2]'))
    if not title:
        meta = tree.xpath('//meta[@property="og:title"]/@content')
        title = meta[0].strip() if meta else ""

    date_published = ""
    date_nodes = tree.xpath('//div[@itemprop="datePublished"]/@content')
    if date_nodes:
        date_published = date_nodes[0].strip()

    author = text_of(tree.xpath('//div[@itemprop="author"]'))
    author_link = ""
    link_nodes = tree.xpath(
        '//div[@itemprop="author"]/following::a[contains(@class,"link-author")]/@href'
        ' | //div[contains(@class,"petition__date-author")]//a/@href'
    )
    if link_nodes:
        author_link = link_nodes[0].strip()

    votes = None
    votes_nodes = tree.xpath('//span[@class="signature__count"]/text()')
    if votes_nodes:
        digits = re.sub(r"\D", "", votes_nodes[0])
        votes = int(digits) if digits else None

    threshold = None
    thr_nodes = tree.xpath('//div[@class="progress__max"]/text()')
    if thr_nodes:
        digits = re.sub(r"\D", "", thr_nodes[0])
        threshold = int(digits) if digits else None

    status = ""
    status_nodes = tree.xpath('//div[contains(@class,"status__type")]')
    for node in status_nodes:
        value = " ".join(node.text_content().split())
        if value:
            status = value
            break

    days_left = None
    dl_nodes = tree.xpath('//div[@class="days-left__count"]/text()')
    if dl_nodes:
        digits = re.sub(r"\D", "", dl_nodes[0])
        days_left = int(digits) if digits else None

    body = text_of(tree.xpath('//div[@class="petition__content"]'))

    # Timeline ("Хроніка подій"): event dates + labels
    timeline = []
    for block in tree.xpath('//div[contains(@class,"date-pet-hronika")]'):
        event_date = " ".join(block.text_content().split())
        label_nodes = block.xpath(
            './following-sibling::div[contains(@class,"pet-hronika")][1]'
            '//div[@class="text-pet-hronika"]/a[1]'
        )
        label = text_of(label_nodes[:1])
        if re.match(r"\d{2}\.\d{2}\.\d{4}", event_date):
            timeline.append({"date": event_date[:10], "label": label[:120]})

    # Newest signature timestamps (list is newest-first)
    sig_dates = []
    for node in tree.xpath(
        '//div[@id="votefioCont"]//div[@class="date"]/text()'
        ' | //p[@class="petition-signed"]/following::div[@class="date"]/text()'
    )[:5]:
        match = re.match(r"(\d{2})\.(\d{2})\.(\d{4})\s*о?\s*(\d{2}):(\d{2})", node.strip())
        if match:
            d, mo, y, h, mi = match.groups()
            sig_dates.append(f"{y}-{mo}-{d} {h}:{mi}")

    return {
        "pid": pid,
        "title": title,
        "date_published": date_published,
        "author": author,
        "author_link": author_link,
        "votes": votes,
        "threshold": threshold,
        "status": status,
        "days_left": days_left,
        "text": body,
        "timeline": timeline,
        "last_signatures": sig_dates,
    }


def fetch_pid(pid: int) -> tuple[int, str, dict | None]:
    """Fetch one petition. Returns (pid, outcome, record)."""
    session = get_session()
    url = BASE_URL.format(pid=pid)
    last_error = ""
    for attempt in range(MAX_RETRIES):
        try:
            resp = session.get(url, timeout=REQUEST_TIMEOUT, allow_redirects=False)
            if resp.status_code in (301, 302, 303, 404, 410):
                return pid, "missing", None
            if resp.status_code == 200:
                record = parse_petition(pid, resp.text)
                if not record["title"] and not record["date_published"]:
                    return pid, "missing", None
                raw_path = RAW_DIR / f"{pid}.html.gz"
                with gzip.open(raw_path, "wt", encoding="utf-8") as f:
                    f.write(resp.text)
                return pid, "ok", record
            last_error = f"http {resp.status_code}"
        except requests.RequestException as exc:
            last_error = str(exc)[:200]
        time.sleep(1.5 * (attempt + 1) + random.random())
    return pid, f"error: {last_error}", None


def load_done_pids() -> set[int]:
    done: set[int] = set()
    if OUT_FILE.exists():
        with open(OUT_FILE, encoding="utf-8") as f:
            for line in f:
                try:
                    done.add(json.loads(line)["pid"])
                except (json.JSONDecodeError, KeyError):
                    continue
    if MISSING_FILE.exists():
        with open(MISSING_FILE, encoding="utf-8") as f:
            done.update(int(x) for x in f.read().split() if x.strip().isdigit())
    return done


def find_max_pid() -> int:
    """Detect current max pid from the newest-petitions list."""
    session = get_session()
    resp = session.get(
        "https://petition.kyivcity.gov.ua/petitionslist/?tp=1", timeout=REQUEST_TIMEOUT
    )
    pids = [int(m) for m in re.findall(r"pid=(\d+)", resp.text)]
    return max(pids) if pids else 14310


def main() -> None:
    DATA_DIR.mkdir(exist_ok=True)
    RAW_DIR.mkdir(exist_ok=True)

    max_pid = find_max_pid() + 2  # small headroom for petitions added mid-run
    done = load_done_pids()
    todo = [pid for pid in range(2, max_pid + 1) if pid not in done]
    print(f"max_pid={max_pid} done={len(done)} todo={len(todo)}", flush=True)

    counters = {"ok": 0, "missing": 0, "error": 0}
    started = time.time()

    out_f = open(OUT_FILE, "a", encoding="utf-8")
    miss_f = open(MISSING_FILE, "a", encoding="utf-8")
    try:
        with ThreadPoolExecutor(max_workers=CONCURRENCY) as pool:
            futures = {pool.submit(fetch_pid, pid): pid for pid in todo}
            for i, future in enumerate(as_completed(futures), 1):
                pid, outcome, record = future.result()
                with write_lock:
                    if outcome == "ok" and record is not None:
                        out_f.write(json.dumps(record, ensure_ascii=False) + "\n")
                        counters["ok"] += 1
                    elif outcome == "missing":
                        miss_f.write(f"{pid}\n")
                        counters["missing"] += 1
                    else:
                        counters["error"] += 1
                        print(f"FAIL pid={pid}: {outcome}", flush=True)
                    if i % 200 == 0:
                        rate = i / (time.time() - started)
                        eta_min = (len(todo) - i) / rate / 60 if rate else 0
                        print(
                            f"[{i}/{len(todo)}] ok={counters['ok']} "
                            f"missing={counters['missing']} err={counters['error']} "
                            f"rate={rate:.1f}/s eta={eta_min:.0f}m",
                            flush=True,
                        )
                        out_f.flush()
                        miss_f.flush()
    finally:
        out_f.close()
        miss_f.close()

    print(f"DONE ok={counters['ok']} missing={counters['missing']} "
          f"err={counters['error']} elapsed={(time.time()-started)/60:.1f}m", flush=True)


if __name__ == "__main__":
    sys.exit(main())
