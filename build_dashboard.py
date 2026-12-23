"""Assemble the self-contained index.html from template + data + Chart.js.

Output is index.html so GitHub Pages serves it at the site root.
"""

import json
from pathlib import Path

ROOT = Path(__file__).parent
TEMPLATE = ROOT / "template.html"
CHARTJS = ROOT / "assets" / "chart.umd.min.js"
DATA = ROOT / "data" / "dashboard_data.json"
OUT = ROOT / "index.html"


def main() -> None:
    template = TEMPLATE.read_text(encoding="utf-8")
    chartjs = CHARTJS.read_text(encoding="utf-8")
    # compact re-dump and make the payload safe inside a <script> element
    data = json.dumps(
        json.loads(DATA.read_text(encoding="utf-8")),
        ensure_ascii=False, separators=(",", ":"),
    ).replace("</", "<\\/")

    if "/*__CHARTJS__*/" not in template or "__DATA_JSON__" not in template:
        raise SystemExit("template placeholders missing")

    html = template.replace("/*__CHARTJS__*/", chartjs).replace("__DATA_JSON__", data)
    OUT.write_text(html, encoding="utf-8")
    print(f"wrote {OUT} ({OUT.stat().st_size/1e6:.1f} MB)")


if __name__ == "__main__":
    main()
