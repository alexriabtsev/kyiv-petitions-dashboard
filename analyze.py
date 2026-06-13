"""Compute dashboard metrics from scraped petitions.

Input:  data/petitions.jsonl, data/categories.json
Output: data/dashboard_data.json (aggregates + compact per-petition table)
"""

import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.neighbors import NearestNeighbors

DATA_DIR = Path(__file__).parent / "data"

SUCCESS_STATUSES = {
    "На розгляді", "Підтримано", "На реалізації", "Реалізовано",
    "Реалізовано*", "Не підтримано",
}
# Statuses that mean "the petition collected enough signatures":
# everything except active collection / failed collection.
FAILED_COLLECTION = "Підписання завершено"

DUP_THRESHOLD_STRICT = 0.75
DUP_THRESHOLD_SOFT = 0.60


def load_petitions() -> list[dict]:
    rows = []
    with open(DATA_DIR / "petitions.jsonl", encoding="utf-8") as f:
        for line in f:
            rows.append(json.loads(line))
    rows.sort(key=lambda r: r["pid"])
    return rows


def load_category_map() -> dict[int, str]:
    path = DATA_DIR / "categories.json"
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    pid_to_cat: dict[int, str] = {}
    for entry in raw.values():
        for pid in entry["pids"]:
            pid_to_cat.setdefault(pid, entry["name"])
    return pid_to_cat


def parse_date(value: str):
    if not value:
        return None
    try:
        return datetime.strptime(value[:10], "%Y-%m-%d")
    except ValueError:
        return None


def reached_threshold(rec: dict) -> bool:
    votes = rec.get("votes") or 0
    threshold = rec.get("threshold")
    if not threshold:
        # threshold was 10000 until ~2021, 6000 after
        pub_year = (rec.get("date_published") or "")[:4]
        threshold = 10000 if pub_year and pub_year < "2021" else 6000
    if votes >= threshold:
        return True
    return rec.get("status") in {
        "На розгляді", "Підтримано", "На реалізації",
        "Реалізовано", "Реалізовано*", "Не підтримано",
    } and votes >= threshold * 0.97  # tolerance for vote-count display glitches


def is_active(rec: dict) -> bool:
    return bool(rec.get("days_left")) and not reached_threshold(rec)


def days_to_threshold(rec: dict):
    """Days from publication to the latest signature (≈ threshold moment)."""
    if not reached_threshold(rec):
        return None
    pub = parse_date(rec.get("date_published", ""))
    sigs = rec.get("last_signatures") or []
    if not pub or not sigs:
        return None
    try:
        last_sig = datetime.strptime(sigs[0][:10], "%Y-%m-%d")
    except ValueError:
        return None
    days = (last_sig - pub).days
    if days < 0 or days > 120:
        return None
    return days


def normalize_text(value: str) -> str:
    value = value.lower()
    value = re.sub(r"[^а-щьюяґєіїa-z0-9\s]", " ", value)
    return " ".join(value.split())


def find_duplicates(rows: list[dict]) -> dict:
    """TF-IDF + cosine NN over title+text; connected components as clusters."""
    docs = [
        normalize_text((r["title"] + " ") * 3 + (r.get("text") or "")[:3000])
        for r in rows
    ]
    vectorizer = TfidfVectorizer(ngram_range=(1, 2), min_df=2, max_features=200_000)
    matrix = vectorizer.fit_transform(docs)

    nn = NearestNeighbors(n_neighbors=8, metric="cosine").fit(matrix)
    distances, indices = nn.kneighbors(matrix)

    def build_clusters(threshold: float):
        parent = list(range(len(rows)))

        def find(x: int) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(a: int, b: int) -> None:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra

        pair_count = 0
        for i in range(len(rows)):
            for dist, j in zip(distances[i], indices[i]):
                if j == i:
                    continue
                if 1 - dist >= threshold:
                    union(i, int(j))
                    pair_count += 1
        groups = defaultdict(list)
        for i in range(len(rows)):
            groups[find(i)].append(i)
        clusters = [g for g in groups.values() if len(g) > 1]
        in_dup = sum(len(c) for c in clusters)
        return clusters, in_dup, pair_count

    strict_clusters, strict_n, _ = build_clusters(DUP_THRESHOLD_STRICT)
    soft_clusters, soft_n, _ = build_clusters(DUP_THRESHOLD_SOFT)

    # "extra" petitions = duplicates beyond the first in each cluster
    strict_extra = sum(len(c) - 1 for c in strict_clusters)
    soft_extra = sum(len(c) - 1 for c in soft_clusters)

    top_clusters = sorted(strict_clusters, key=len, reverse=True)[:25]
    top_out = []
    for cluster in top_clusters:
        members = sorted(cluster, key=lambda i: rows[i]["pid"])
        top_out.append({
            "size": len(cluster),
            "title": rows[members[0]]["title"][:160],
            "pids": [rows[i]["pid"] for i in members][:12],
            "years": sorted({(rows[i].get("date_published") or "????")[:4]
                             for i in members}),
        })

    return {
        "strict": {
            "threshold": DUP_THRESHOLD_STRICT,
            "clusters": len(strict_clusters),
            "petitions_in_clusters": strict_n,
            "extra_duplicates": strict_extra,
            "pct_in_clusters": round(100 * strict_n / len(rows), 1),
            "pct_extra": round(100 * strict_extra / len(rows), 1),
        },
        "soft": {
            "threshold": DUP_THRESHOLD_SOFT,
            "clusters": len(soft_clusters),
            "petitions_in_clusters": soft_n,
            "extra_duplicates": soft_extra,
            "pct_in_clusters": round(100 * soft_n / len(rows), 1),
            "pct_extra": round(100 * soft_extra / len(rows), 1),
        },
        "top_clusters": top_out,
    }


TOPIC_KEYWORDS = [
    ("Транспорт", ["маршрут", "автобус", "тролейбус", "трамва", "метро",
                   "зупинк", "громадськ транспорт", "електричк", "фунікулер"]),
    ("Дороги та рух", ["дорог", "дорожн", "асфальт", "світлофор", "пішохідн",
                       "перехід", "проїзд", "шляхопровід", "міст ", "розв'язк",
                       "велодоріжк", "велосипедн", "тротуар", "швидкост"]),
    ("Паркування", ["парковк", "паркув", "парковок", "евакуатор", "стоянк"]),
    ("Забудова та МАФи", ["забудов", "будівництв", "маф", "кіоск", "незаконн будів",
                          "генплан", "висотк", "новобудов"]),
    ("Благоустрій та парки", ["парк", "сквер", "благоустр", "озеленен", "дерев",
                              "газон", "лавк", "майданчик", "фонтан", "алея"]),
    ("ЖКГ", ["опален", "водопостачан", "гаряч вод", "ліфт", "тариф", "жек",
             "комунальн", "тепломереж", "каналізац", "електропостачан"]),
    ("Сміття та чистота", ["сміття", "сміттєв", "відход", "прибиранн", "урн"]),
    ("Тварини", ["тварин", "собак", "котів", "коти ", "притулок", "відлов",
                 "безпритульн", "вигул"]),
    ("Перейменування", ["перейменув", "найменув", "назв вулиц", "декомуніз",
                        "дерусифік"]),
    ("Освіта", ["школ", "садок", "садочк", "дитсад", "гімназ", "ліце", "освіт",
                "учн", "вчител"]),
    ("Медицина", ["лікарн", "поліклінік", "медичн", "лікар", "амбулатор",
                  "здоров'я", "вакцин"]),
    ("Безпека та право", ["поліц", "злочин", "безпек", "патрул", "правопорядок",
                          "освітлен", "відеоспостереж", "наркотик"]),
    ("Війна та оборона", ["укритт", "оборон", "військов", "ветеран", "зсу",
                          "бомбосховищ", "тривог", "окупа", "захисник"]),
    ("Культура та пам'ять", ["пам'ятник", "пам'ятк", "музе", "культур", "меморіал",
                             "бібліотек", "театр", "вшанування"]),
    ("Екологія", ["еколог", "викид", "забрудн", "озер", "річк", "повітря",
                  "вирубк", "природ"]),
    ("Спорт", ["спорт", "стадіон", "басейн", "фізкультур", "тренажер"]),
]


_TOPIC_PATTERNS = [
    (topic, [
        re.compile(
            r"\b" + re.escape(key.strip())
            + (r"(?![а-щьюяґєіїa-z])" if key.endswith(" ") else "")
        )
        for key in keys
    ])
    for topic, keys in TOPIC_KEYWORDS
]


def keyword_topic(rec: dict) -> str:
    """Transparent keyword-based topic over title + text head.

    Keys are word-prefix stems anchored at word start (so "спорт" does not
    match "транспорт"); a trailing space in a key forbids word continuation
    (so "міст " does not match "містобудування").
    """
    hay = (rec["title"] + " " + (rec.get("text") or "")[:600]).lower()
    best, best_score = "Інше", 0
    for topic, patterns in _TOPIC_PATTERNS:
        score = sum(len(p.findall(hay)) for p in patterns)
        if score > best_score:
            best, best_score = topic, score
    return best


def response_days(rec: dict):
    """Days from publication to the authority's 'Відповідь' timeline event."""
    pub = parse_date(rec.get("date_published", ""))
    if not pub:
        return None
    for event in rec.get("timeline", []):
        if "Відповідь" in (event.get("label") or ""):
            try:
                resp = datetime.strptime(event["date"], "%d.%m.%Y")
            except ValueError:
                continue
            days = (resp - pub).days
            if 0 <= days <= 365 * 2:
                return days
    return None


def load_json(name: str):
    path = DATA_DIR / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def main() -> None:
    rows = load_petitions()
    pid_to_cat = load_category_map()
    official = load_json("official_stats.json")
    legality = load_json("legality.json")
    print(f"loaded {len(rows)} petitions, {len(pid_to_cat)} category labels")

    by_year = defaultdict(lambda: {"total": 0, "success": 0})
    by_month = Counter()
    status_counter = Counter()
    votes_hist = Counter()
    speed_records = []
    response_records = []
    authors = Counter()
    author_success = Counter()
    cat_stats = defaultdict(lambda: {"total": 0, "success": 0})

    table = []
    for rec in rows:
        pub = parse_date(rec.get("date_published", ""))
        year = pub.year if pub else None
        month_key = f"{pub.year}-{pub.month:02d}" if pub else None
        success = reached_threshold(rec)
        status = rec.get("status") or ("Триває збір підписів" if rec.get("days_left") else "—")
        votes = rec.get("votes") or 0

        status_counter[status] += 1
        if year:
            by_year[year]["total"] += 1
            if success:
                by_year[year]["success"] += 1
        if month_key:
            by_month[month_key] += 1

        # log-ish histogram buckets
        for cap, label in [(10, "0-10"), (50, "11-50"), (100, "51-100"),
                           (500, "101-500"), (1000, "501-1000"),
                           (3000, "1001-3000"), (5999, "3001-5999"),
                           (10**9, "6000+")]:
            if votes <= cap:
                votes_hist[label] += 1
                break

        speed = days_to_threshold(rec)
        if speed is not None:
            speed_records.append({
                "pid": rec["pid"], "days": speed, "year": year,
                "votes": votes, "title": rec["title"][:120],
            })

        resp_days = response_days(rec)
        if resp_days is not None:
            response_records.append({"pid": rec["pid"], "days": resp_days, "year": year})

        author = (rec.get("author") or "").strip()
        if author:
            authors[author] += 1
            if success:
                author_success[author] += 1

        category = keyword_topic(rec)
        official_cat = pid_to_cat.get(rec["pid"], "")
        cat_stats[category]["total"] += 1
        if success:
            cat_stats[category]["success"] += 1

        table.append({
            "pid": rec["pid"],
            "t": rec["title"][:140],
            "d": rec.get("date_published", ""),
            "v": votes,
            "th": rec.get("threshold") or 0,
            "s": status,
            "ok": 1 if success else 0,
            "sp": speed,
            "c": category,
            "co": official_cat,
        })

    duplicates = find_duplicates(rows)

    speed_days = [r["days"] for r in speed_records]
    speed_by_year = defaultdict(list)
    for r in speed_records:
        if r["year"]:
            speed_by_year[r["year"]].append(r["days"])

    resp_by_year = defaultdict(list)
    for r in response_records:
        if r["year"]:
            resp_by_year[r["year"]].append(r["days"])

    def quantiles(values):
        if not values:
            return None
        arr = np.array(values)
        return {
            "n": len(values),
            "median": float(np.median(arr)),
            "p25": float(np.percentile(arr, 25)),
            "p75": float(np.percentile(arr, 75)),
            "mean": round(float(arr.mean()), 1),
            "min": int(arr.min()),
            "max": int(arr.max()),
        }

    top_authors = [
        {"author": a, "total": n, "success": author_success.get(a, 0)}
        for a, n in authors.most_common(20)
    ]

    success_total = sum(1 for r in table if r["ok"])
    out = {
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "totals": {
            "petitions": len(rows),
            "success": success_total,
            "success_pct": round(100 * success_total / len(rows), 2),
            "active": sum(1 for r in rows if is_active(r)),
            "authors": len(authors),
            "signatures": int(sum(r.get("votes") or 0 for r in rows)),
        },
        "by_year": {str(y): v for y, v in sorted(by_year.items())},
        "by_month": dict(sorted(by_month.items())),
        "statuses": dict(status_counter.most_common()),
        "votes_hist": dict(votes_hist),
        "speed": {
            "overall": quantiles(speed_days),
            "by_year": {str(y): quantiles(v) for y, v in sorted(speed_by_year.items())},
            "fastest": sorted(speed_records, key=lambda r: r["days"])[:15],
            "hist": dict(Counter(
                ("0-3" if d <= 3 else "4-7" if d <= 7 else "8-14" if d <= 14
                 else "15-30" if d <= 30 else "31-60" if d <= 60 else "61+")
                for d in speed_days
            )),
        },
        "response": {
            "overall": quantiles([r["days"] for r in response_records]),
            "by_year": {str(y): quantiles(v) for y, v in sorted(resp_by_year.items())},
        },
        "duplicates": duplicates,
        "categories": [
            {"name": k, "total": v["total"], "success": v["success"]}
            for k, v in sorted(cat_stats.items(), key=lambda kv: -kv[1]["total"])
        ],
        "top_authors": top_authors,
        "official": official,
        "legality": legality,
        "petitions": table,
    }

    out_path = DATA_DIR / "dashboard_data.json"
    out_path.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    size_mb = out_path.stat().st_size / 1e6
    print(f"wrote {out_path} ({size_mb:.1f} MB)")
    print(json.dumps({k: out[k] for k in ("totals",)}, ensure_ascii=False, indent=1))
    print("duplicates:", json.dumps(
        {k: duplicates[k] for k in ("strict", "soft")}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
