#!/usr/bin/env python3
"""Generate the dashboards locally from a site file (the add-on's generator, for testing by hand).

    python3 gen.py sites/<site>.json out/        ->  out/<url_path>.json per language
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "addon/remote_support/agent"))
import dashgen  # noqa: E402


def main():
    site = json.loads(Path(sys.argv[1]).read_text())
    out = Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    for lang in site["languages"]:
        (out / f"{site['url_path'][lang]}.json").write_text(json.dumps(dashgen.build(site, lang), ensure_ascii=False, indent=1))
        print(lang, "->", out / f"{site['url_path'][lang]}.json")


if __name__ == "__main__":
    main()
