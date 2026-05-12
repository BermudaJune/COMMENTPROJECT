from __future__ import annotations

import argparse
import subprocess
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Setup MediaCrawler dependency")
    parser.add_argument(
        "--target",
        default="third_party/MediaCrawler",
        help="Relative path where MediaCrawler should be cloned",
    )
    parser.add_argument(
        "--method",
        choices=["submodule", "clone"],
        default="submodule",
        help="Install method",
    )
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parents[1]
    target = Path(args.target)
    if not target.is_absolute():
        target = project_root / target
    target.parent.mkdir(parents=True, exist_ok=True)

    if (target / "main.py").exists():
        print(f"[ok] MediaCrawler already exists at: {target}")
        return

    repo_url = "https://github.com/NanmiCoder/MediaCrawler.git"
    rel_target = str(target.relative_to(project_root.parent))
    if args.method == "submodule":
        cmd = ["git", "submodule", "add", repo_url, rel_target]
    else:
        cmd = ["git", "clone", repo_url, str(target)]
    print("[run]", " ".join(cmd))
    subprocess.run(cmd, check=True, cwd=str(project_root.parent))
    print(f"[done] MediaCrawler installed to: {target}")


if __name__ == "__main__":
    main()
