"""Build pid -> category map via the site's session-based category search.

For each category id (cn), POST the search form once (stores criteria in the
PHP session), then page through /petitionslistmore?pgn=N with the same cookie
until an empty chunk is returned.

Output: data/categories.json  {"<cn>": {"name": ..., "pids": [...]}, ...}
"""

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests

BASE = "https://petition.kyivcity.gov.ua"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
)
OUT_FILE = Path(__file__).parent / "data" / "categories.json"

CATEGORIES = {
    3: "Благоустрій та довкілля", 6: "Житлово-комунальна інфраструктура",
    7: "Соціальний захист", 8: "Транспорт", 10: "Містобудування", 11: "Інше",
    12: "МАФи та стихійна торгівля", 13: "Сміття",
    14: "Найменування та перейменування вулиць", 15: "Тварини",
    16: "Культура та збереження культурної спадщини",
    17: "Охорона здоров'я та спорт", 18: "Дорожнє господарство",
    19: "Паркування", 20: "Реклама", 21: "Екологічна політика", 22: "Туризм",
    23: "Законність, правопорядок", 24: "Освіта, наука", 25: "Бюджет",
    26: "Місцеве самоврядування", 27: "Пам'ятки", 28: "Масові заходи",
    29: "Земельні питання", 30: "Питання власності", 31: "Житлові питання",
    32: "Благоустрій", 33: "Торгівля", 34: "Територіальна оборона",
    35: "Цифровізація", 36: "Укриття та захисні споруди",
    37: "Інклюзивна політика", 38: "Спорудження(встановлення) пам'ятників",
}

PAGE_SIZE = 6
MAX_PAGES = 800  # safety cap per category
RETRIES = 3


def collect_category(cn: int) -> tuple[int, list[int]]:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    form = {
        "tp": "1", "cn": str(cn), "status": "type=all",
        "signatures": "type=all", "num": "", "author": "",
        "words": "", "from": "", "to": "",
    }
    resp = session.post(f"{BASE}/petitionslist/", data=form, timeout=30)
    resp.raise_for_status()
    pids: list[int] = []
    seen: set[int] = set()

    def add_from(text: str) -> int:
        added = 0
        for match in re.findall(r"pid=(\d+)", text):
            pid = int(match)
            if pid not in seen:
                seen.add(pid)
                pids.append(pid)
                added += 1
        return added

    add_from(resp.text)
    offset = PAGE_SIZE
    for _ in range(MAX_PAGES):
        chunk = ""
        for attempt in range(RETRIES):
            try:
                page = session.get(
                    f"{BASE}/petitionslistmore?pgn={offset}", timeout=30
                )
                if page.status_code == 200:
                    chunk = page.text
                    break
            except requests.RequestException:
                time.sleep(1 + attempt)
        if not chunk.strip():
            break
        if add_from(chunk) == 0:
            break
        offset += PAGE_SIZE
    return cn, pids


def main() -> None:
    results: dict[str, dict] = {}
    started = time.time()
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(collect_category, cn): cn for cn in CATEGORIES}
        for future in as_completed(futures):
            cn, pids = future.result()
            results[str(cn)] = {"name": CATEGORIES[cn], "pids": pids}
            print(f"cn={cn} {CATEGORIES[cn]}: {len(pids)} petitions", flush=True)
    OUT_FILE.write_text(json.dumps(results, ensure_ascii=False), encoding="utf-8")
    total = sum(len(v["pids"]) for v in results.values())
    print(f"DONE {total} category assignments in {(time.time()-started)/60:.1f}m")


if __name__ == "__main__":
    main()
