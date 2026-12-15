from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

from build_etf_local_fallback import build_payload, write_payload
from build_dashboard_status import RUN_TZ, build_health, load_json


ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
RETIRED = ("trend_engine*", "growth_factor*", "dividend_factor*")


def copy_path(name: str) -> None:
    source = ROOT / name
    target = DIST / name
    if source.is_dir():
        shutil.copytree(source, target, ignore=shutil.ignore_patterns(*RETIRED))
    else:
        shutil.copy2(source, target)


def copy_outputs() -> None:
    output_target = DIST / "outputs"
    output_target.mkdir(parents=True, exist_ok=True)
    for pattern in ("*.csv", "*.json", "*.js"):
        for source in sorted((ROOT / "outputs").glob(pattern)):
            if source.name == "industry_local_data.js" or any(source.match(retired) for retired in RETIRED):
                continue
            shutil.copy2(source, output_target / source.name)
    write_payload(output_target / "etf_local_data.js", build_payload(ROOT / "outputs"))
    # Leader-dip updates arrive independently of the Windows collector.
    original = load_json("dashboard_status.json", output_target)
    health = build_health(datetime.now(RUN_TZ), load_json("industry_flow.json", output_target), output_target)
    health["checked_at"] = health["updated_at"]
    health["updated_at"] = original.get("updated_at")
    serialized = json.dumps(health, ensure_ascii=False, indent=2)
    (output_target / "dashboard_status.json").write_text(serialized + "\n", encoding="utf-8")
    (output_target / "dashboard_status.js").write_text("window.DASHBOARD_STATUS = " + serialized + ";\n", encoding="utf-8")


def main() -> int:
    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir(parents=True)

    for name in ["index.html", "web"]:
        copy_path(name)
    copy_outputs()
    (DIST / ".nojekyll").touch()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
