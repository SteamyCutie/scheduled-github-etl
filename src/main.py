import argparse
import os
import tomllib
from datetime import datetime, timezone
from pathlib import Path

from src.extract import GitHub
from src.load import publish
from src.transform import transform


def targets(variable, configured):
    if variable not in os.environ:
        return configured
    return [x.strip() for x in os.environ[variable].split(",") if x.strip()]


def main():
    p = argparse.ArgumentParser(
        description="Snapshot active public GitHub repositories"
    )
    p.add_argument("--config", type=Path, default=Path("config/config.toml"))
    p.add_argument("--database", type=Path)
    p.add_argument("--mode", choices=["append", "overwrite"], default="append")
    args = p.parse_args()
    with args.config.open("rb") as handle:
        cfg = tomllib.load(handle)
    settings = cfg["github"]
    orgs = targets("ETL_ORGS", settings["organizations"])
    repos = targets("ETL_REPOS", settings["repositories"])
    if not (orgs or repos):
        p.error("Configure at least one organization or repository")
    observed_at = datetime.now(timezone.utc)
    client = GitHub(os.getenv("GITHUB_TOKEN"))
    try:
        frame, seen = transform(
            client.repositories(orgs, repos),
            observed_at.date(),
            settings["active_days"],
        )
    finally:
        client.session.close()
    db = args.database or Path(cfg["warehouse"]["path"])
    publish(frame, db, observed_at, seen, args.mode)
    print(
        f"{observed_at.date()} UTC: published {frame.height} active repositories from {seen} distinct IDs to {db}"
    )


if __name__ == "__main__":
    main()
