"""Legality analysis of authority responses.

Reads data/responses.jsonl and produces data/legality.json:
  - timeliness: working-days from threshold (signatures gathered) to response;
    % past the statutory 10-working-day review window and the 14-wd full window
    (3 wd to publish start-of-review notice + 10 wd review + 1 wd to publish reply)
  - refusals: corpus of "Не підтримано" justifications + heuristic legal flags

The ONLY objective legislative violation detectable here is a missed statutory
deadline. Content flags mark refusals for legal review — they are candidates,
not verdicts.
"""

import json
import re
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import numpy as np

DATA_DIR = Path(__file__).parent / "data"
RESPONSES = DATA_DIR / "responses.jsonl"
OUT = DATA_DIR / "legality.json"

REVIEW_DEADLINE_WD = 10   # ст. 23-1: розгляд не пізніше 10 робочих днів
FULL_DEADLINE_WD = 14     # +3 wd notice +1 wd publish reply

# Heuristic patterns for legally weak refusal grounds. Each petition that
# gathered the required signatures must be considered on the merits; these
# grounds are commonly insufficient and warrant review.
FLAG_PATTERNS = {
    "cost_only": (
        "Відмова лише з фінансових міркувань",
        [r"затратн", r"дороговартісн", r"відсутн\w* кошт", r"брак кошт",
         r"бюджет\w* не передбач", r"недостатн\w* фінансуванн",
         r"відсутн\w* фінансуванн", r"потребує значних коштів"],
    ),
    "competence_deflection": (
        "Перекладання на брак компетенції/повноважень",
        [r"не належить до (компетенц|повноважен)", r"не віднесен\w* до (компетенц|повноважен)",
         r"поза межами компетенц", r"не у межах повноважен", r"не уповноважен",
         r"не входить до повноважен", r"не є повноваженнями"],
    ),
    "no_legal_basis": (
        "Відмова через нібито відсутність правових підстав",
        [r"відсутн\w* правов\w* підстав", r"законодавством не передбачено",
         r"немає правових підстав", r"не передбачено чинним законодавством"],
    ),
    "inexpedient": (
        "Відмова як «недоцільна» без предметного обґрунтування",
        [r"недоцільн", r"вважати\w* за недоцільне", r"визнати недоцільним"],
    ),
    "claims_contradicts_law": (
        "Стверджує суперечність петиції законодавству",
        [r"суперечить (чинному )?законодавств", r"не відповідає (чинному )?законодавств",
         r"порушує вимоги закон"],
    ),
}


def iso(value: str):
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", value or "")
    return date(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def working_days(start: date, end: date) -> int:
    return int(np.busday_count(start.isoformat(), end.isoformat()))


def flag_refusal(text: str) -> list[str]:
    found = []
    low = text.lower()
    for key, (_label, patterns) in FLAG_PATTERNS.items():
        if any(re.search(p, low) for p in patterns):
            found.append(key)
    return found


def main() -> None:
    recs = [json.loads(l) for l in open(RESPONSES, encoding="utf-8")]

    # ---- timeliness ----
    timed = []
    for r in recs:
        td, rd = iso(r["threshold_date"]), iso(r["response_date"])
        if not td or not rd or rd < td:
            continue
        cal = (rd - td).days
        wd = working_days(td, rd)
        if cal > 800:  # guard against parsing outliers
            continue
        timed.append({
            "pid": r["pid"], "year": td.year, "cal": cal, "wd": wd,
            "status": r["status"], "title": r["title"][:120],
        })

    wd_all = [t["wd"] for t in timed]
    late10 = [t for t in timed if t["wd"] > REVIEW_DEADLINE_WD]
    late14 = [t for t in timed if t["wd"] > FULL_DEADLINE_WD]

    def quant(values):
        if not values:
            return None
        a = np.array(values)
        return {"n": len(a), "median": float(np.median(a)),
                "p25": float(np.percentile(a, 25)), "p75": float(np.percentile(a, 75)),
                "mean": round(float(a.mean()), 1), "max": int(a.max())}

    by_year = defaultdict(lambda: {"total": 0, "late10": 0})
    for t in timed:
        by_year[t["year"]]["total"] += 1
        if t["wd"] > REVIEW_DEADLINE_WD:
            by_year[t["year"]]["late10"] += 1

    wd_hist = Counter(
        ("≤10" if t["wd"] <= 10 else "11–20" if t["wd"] <= 20
         else "21–40" if t["wd"] <= 40 else "41–80" if t["wd"] <= 80 else "80+")
        for t in timed
    )

    worst = sorted(timed, key=lambda t: -t["wd"])[:15]

    timeliness = {
        "n": len(timed),
        "deadline_review_wd": REVIEW_DEADLINE_WD,
        "deadline_full_wd": FULL_DEADLINE_WD,
        "late10_count": len(late10),
        "late10_pct": round(100 * len(late10) / len(timed), 1) if timed else 0,
        "late14_count": len(late14),
        "late14_pct": round(100 * len(late14) / len(timed), 1) if timed else 0,
        "working_days": quant(wd_all),
        "calendar_days": quant([t["cal"] for t in timed]),
        "by_year": {str(y): v for y, v in sorted(by_year.items())},
        "wd_hist": dict(wd_hist),
        "worst": worst,
    }

    # ---- refusal corpus ----
    refusals = []
    flag_counter = Counter()
    for r in recs:
        if r["status"] != "Не підтримано":
            continue
        ground = r["decision_text"] or r["response_text"]
        flags = flag_refusal(ground + " " + r["response_text"])
        for f in flags:
            flag_counter[f] += 1
        refusals.append({
            "pid": r["pid"], "title": r["title"],
            "year": int((r["date_published"] or "0")[:4] or 0),
            "votes": r["votes"], "threshold": r["threshold"],
            "ground": ground[:900],
            "response": r["response_text"][:900],
            "flags": flags,
        })

    refusals.sort(key=lambda x: (-len(x["flags"]), -(x["votes"] or 0)))

    legality = {
        "timeliness": timeliness,
        "refusals": {
            "total": len(refusals),
            "flag_labels": {k: v[0] for k, v in FLAG_PATTERNS.items()},
            "flag_counts": dict(flag_counter),
            "flagged_count": sum(1 for r in refusals if r["flags"]),
            "items": refusals,
        },
    }

    OUT.write_text(json.dumps(legality, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {OUT}")
    print(f"timeliness: n={timeliness['n']} "
          f"late>10wd={timeliness['late10_pct']}% ({timeliness['late10_count']}) "
          f"late>14wd={timeliness['late14_pct']}% "
          f"median_wd={timeliness['working_days']['median']}")
    print(f"refusals: {len(refusals)} total, flagged={legality['refusals']['flagged_count']}")
    print("flag counts:", dict(flag_counter))


if __name__ == "__main__":
    main()
