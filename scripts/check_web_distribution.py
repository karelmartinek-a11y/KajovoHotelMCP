"""Check public artifacts and the CML entry boundary in the web runtime."""

import json
import re
from pathlib import Path


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    web = root / "apps/kajovo-hotel-web"
    public = web / "public"
    manifest = json.loads((public / "site.webmanifest").read_text())
    if manifest.get("related_applications") or not manifest["start_url"].startswith("/"):
        raise SystemExit("The portal manifest must point to a local web entry")
    copies = re.findall(r"^COPY\s+(.+?)\s+(/\S+)", (web / "Dockerfile").read_text(), re.M)
    assets = {target for _, target in copies if target.startswith("/usr/share/nginx/html")}
    if assets != {"/usr/share/nginx/html/cml-retire-worker.js"}:
        raise SystemExit("Unexpected static content in the CML redirect image")
    for source, _ in copies:
        if not (root / source).is_file():
            raise SystemExit(f"Missing Docker source file: {source}")
    if any(p.is_file() for p in (public / "downloads").rglob("*")):
        raise SystemExit("The retired distribution directory must stay empty")
    nginx = (web / "nginx.conf").read_text()
    for entry in ("location ^~ /downloads/ { return 410; }", "location /api/ {",
                  "location = /service-worker.js {", 'return 302 "https://kajovocml.hcasc.cz/#hotel";'):
        if entry not in nginx:
            raise SystemExit(f"Missing CML boundary: {entry}")
    print("Web distribution and CML entry verified")


if __name__ == "__main__":
    main()
