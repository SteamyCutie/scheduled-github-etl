from datetime import date

import polars as pl

SCHEMA = {
    "repo_id": pl.Int64,
    "full_name": pl.String,
    "html_url": pl.String,
    "stars": pl.Int64,
    "forks": pl.Int64,
    "language": pl.String,
    "license_spdx": pl.String,
    "archived": pl.Boolean,
    "disabled": pl.Boolean,
    "is_fork": pl.Boolean,
    "created_at": pl.String,
    "updated_at": pl.String,
    "pushed_at": pl.String,
}


def transform(records, day: date, active_days: int):
    if active_days < 0:
        raise ValueError("active_days must be nonnegative")
    rows = []
    for repo in records:
        rows.append(
            dict(
                repo_id=repo["id"],
                full_name=repo["full_name"],
                html_url=repo["html_url"],
                stars=repo["stargazers_count"],
                forks=repo["forks_count"],
                language=repo.get("language"),
                license_spdx=(repo.get("license") or {}).get("spdx_id"),
                archived=repo["archived"],
                disabled=repo["disabled"],
                is_fork=repo["fork"],
                created_at=repo["created_at"],
                updated_at=repo["updated_at"],
                pushed_at=repo["pushed_at"],
            )
        )
    frame = pl.DataFrame(rows, schema=SCHEMA).unique("repo_id", keep="last")
    frame = frame.with_columns(
        pl.col("full_name", "language", "license_spdx").str.strip_chars(),
        pl.col("created_at", "updated_at", "pushed_at").str.to_datetime(
            format="%Y-%m-%dT%H:%M:%SZ", time_zone="UTC"
        ),
        pl.lit(day).alias("snapshot_date"),
    )
    frame = frame.with_columns(
        (pl.col("snapshot_date") - pl.col("pushed_at").dt.date())
        .dt.total_days()
        .alias("days_since_push"),
        pl.when(pl.col("forks") > 0)
        .then(pl.col("stars") / pl.col("forks"))
        .otherwise(None)
        .round(3)
        .alias("stars_per_fork"),
    )
    active = frame.filter(
        ~pl.col("archived")
        & ~pl.col("disabled")
        & pl.col("days_since_push").is_between(0, active_days)
    ).sort("repo_id")
    return active.drop("archived", "disabled"), frame.height
