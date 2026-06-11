"""Fetch official statistics from the site's /api/stat/statistics.php.

Gives data unavailable elsewhere: registered users ("нових користувачів" —
signing requires an account, so this is the official count of unique
participants) and the official category (razdel) distribution covering ALL
petitions.

Output: data/official_stats.json
        {"all": {...}, "by_year": {"2015": {...}, ...}, "razdels": [...]}
"""

import json
import time
from pathlib import Path

import requests

API = "https://petition.kyivcity.gov.ua/api/stat/statistics.php"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
)
OUT_FILE = Path(__file__).parent / "data" / "official_stats.json"
YEARS = range(2015, 2027)

KEY_MAP = {
    "петицій опублiковано": "published",
    "петицiй що набрали достатньо пiдписiв": "reached_threshold",
    "нових користувачів": "new_users",
    "вiддано пiдписiв": "signatures",
    "петицiй пiдтримано владою": "supported_by_authority",
}


def fetch_stats(session: requests.Session, params: dict) -> dict:
    resp = session.get(API, params={"type": "stat", "stype": "petition", **params},
                       timeout=30)
    resp.raise_for_status()
    return resp.json()


def simplify(stats: dict) -> dict:
    out = {}
    for key, name in KEY_MAP.items():
        value = stats.get(key)
        if value is not None:
            out[name] = int(value)
    return out


def main() -> None:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT,
                            "X-Requested-With": "XMLHttpRequest"})

    all_time = fetch_stats(session, {})
    result = {
        "all": simplify(all_time["stats"]),
        "by_year": {},
        "razdels": sorted(
            (
                {"name": r["name"], "count": int(r["cnt"])}
                for r in all_time["stats2"].get("razdels_detail", [])
            ),
            key=lambda r: -r["count"],
        ),
        "moderation": {
            "moderated": int(all_time["stats2"].get("moderated_count") or 0),
            "rejected_by_moderator":
                int(all_time["stats2"].get("moderator_canceled_count") or 0),
        },
    }

    for year in YEARS:
        data = fetch_stats(session, {
            "date1": f"{year}-01-01", "date2": f"{year}-12-31",
        })
        result["by_year"][str(year)] = simplify(data["stats"])
        print(f"{year}: {result['by_year'][str(year)]}", flush=True)
        time.sleep(0.3)

    OUT_FILE.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {OUT_FILE}")
    print("all-time:", result["all"])


if __name__ == "__main__":
    main()
