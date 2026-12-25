"""
Build the pure-static GitHub Pages bundle into ./site

  python3 tools/build_site.py

- copies static/ assets (index.html, app.js, style.css, api-shim.js, favicons)
- rewrites absolute /static/... paths to relative (works under /<repo>/ subpath)
- injects api-shim.js (client-side replacement of the FastAPI /api/* endpoints)
- copies data/scored_market.json (minified) to site/data/
"""

import json
import os
import shutil

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(ROOT, "static")
SITE = os.path.join(ROOT, "site")
ASSETS = ["app.js", "style.css", "api-shim.js", "favicon.svg", "favicon.png", "apple-touch-icon.png"]


def main() -> None:
    if os.path.isdir(SITE):
        shutil.rmtree(SITE)
    os.makedirs(os.path.join(SITE, "data"))

    for name in ASSETS:
        shutil.copy2(os.path.join(STATIC, name), os.path.join(SITE, name))

    with open(os.path.join(STATIC, "index.html"), encoding="utf-8") as f:
        html = f.read()
    html = html.replace('"/static/', '"')
    shim_tag = '<script src="api-shim.js"></script>\n  <script src="app.js"></script>'
    assert '<script src="app.js"></script>' in html, "app.js script tag not found"
    html = html.replace('<script src="app.js"></script>', shim_tag, 1)
    with open(os.path.join(SITE, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)

    with open(os.path.join(ROOT, "data", "scored_market.json"), encoding="utf-8") as f:
        payload = json.load(f)
    with open(os.path.join(SITE, "data", "scored_market.json"), "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))

    # GitHub Pages: skip Jekyll processing
    open(os.path.join(SITE, ".nojekyll"), "w").close()
    size = os.path.getsize(os.path.join(SITE, "data", "scored_market.json"))
    print(f"site/ built: {len(payload.get('stocks', []))} stocks, data {size/1e6:.1f} MB, latest_ym={payload.get('latest_ym')}")


if __name__ == "__main__":
    main()
