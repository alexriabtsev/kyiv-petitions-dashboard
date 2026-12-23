# Петиції Києва — аналітичний дашборд

Повний аналіз електронних петицій Київради (petition.kyivcity.gov.ua) за 2015–2026
роки: 9 263 петиції, 7 млн підписів.

**Онлайн:** https://alexriabtsev.github.io/kyiv-petitions-dashboard/

**Локально:** [index.html](index.html) — самодостатній файл, відкривається
в будь-якому браузері.

## Як оновити дані

```bash
python3 -m venv .venv
.venv/bin/pip install requests lxml numpy scikit-learn

.venv/bin/python scraper.py            # ~4 хв: детальні сторінки всіх петицій
.venv/bin/python scrape_categories.py  # ~10 с: офіційні категорії (пошук)
.venv/bin/python scrape_stats.py       # ~5 с: офіційна статистика (API)
.venv/bin/python extract_responses.py  # тексти хроніки/відмов з кешу (без мережі)
.venv/bin/python analyze_legality.py   # дедлайни + корпус відмов -> data/legality.json
.venv/bin/python analyze.py            # метрики + дублі -> data/dashboard_data.json
.venv/bin/python build_dashboard.py    # збирання index.html (self-contained)
```

Скрейпер resumable: повторний запуск дотягує лише нові ID.

## Структура

| Файл | Призначення |
|---|---|
| `scraper.py` | Скрейп детальних сторінок → `data/petitions.jsonl` + `data/raw/*.html.gz` |
| `scrape_categories.py` | Мапа pid→категорія через сесійний пошук → `data/categories.json` |
| `scrape_stats.py` | Офіційна статистика (користувачі, підписи, напрямки) → `data/official_stats.json` |
| `extract_responses.py` | Тексти хроніки/обґрунтувань відмов з кешу HTML → `data/responses.jsonl` |
| `analyze_legality.py` | Дотримання дедлайну ст. 23¹ + корпус відмов → `data/legality.json` |
| `analyze.py` | Метрики, дублі (TF-IDF), теми → `data/dashboard_data.json` |
| `template.html` | Шаблон дашборда (плейсхолдери для даних і Chart.js) |
| `build_dashboard.py` | Інжекція даних → `index.html` |

Опубліковано через GitHub Pages (гілка `main`, корінь репозиторію).
Деталі рішень: [CHANGELOG.md](CHANGELOG.md) і
[docs/superpowers/specs/](docs/superpowers/specs/).
