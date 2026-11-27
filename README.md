# Scheduled GitHub ETL

Track how active public repositories change from day to day. The default collection covers the `pola-rs` organization plus explicitly selected Polars, dlt, and DuckDB repositories. Download the [seed database](data/output.duckdb) to explore a live collection offline, or download the **warehouse** artifact from the [latest successful workflow](https://github.com/SteamyCutie/scheduled-github-etl/actions/workflows/schedule.yml) for updated history.

```mermaid
flowchart LR
    A[GitHub REST API] --> B[Paginated Python extractor]
    B --> C[Polars active repository filter]
    C --> D[dlt Arrow load]
    D --> E[DuckDB daily snapshots]
    E --> F[GitHub Actions artifact]
    F -->|Restore next run| E
```

## Run locally

From the repository root, use Python 3.11 or 3.12 in a virtual environment. Activate it with `source .venv/bin/activate` on Linux/macOS or `.\.venv\Scripts\Activate.ps1` in PowerShell after creating it.

```sh
python -m venv .venv
# Activate the environment, then run
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m src.main --database data/local.duckdb
```

Edit [config/config.toml](config/config.toml) to set organizations, individual repositories, the active window, and the default output path. The optional environment variables `ETL_ORGS` and `ETL_REPOS` override their respective lists with comma-separated names. An empty override clears that list. Set `GITHUB_TOKEN` in your shell for authenticated public API quota. The scheduled job uses its built-in token.

## What gets counted

Each collection follows GitHub's next-page links, reads explicit repositories, and deduplicates overlaps by numeric repository ID. Polars keeps repositories with a push within the configured inclusive UTC calendar-day window (180 days by default), excluding archived and disabled projects. A null or future push date is excluded. Rows include stars, forks, primary language, license identifier, creation/update/push timestamps, days since last push and stars per fork. Zero forks produce a null ratio. Individual repositories that become inaccessible fail the collection so an incomplete extract cannot silently replace a good snapshot.

The snapshot date comes from the UTC start of collection. The API returns current values across a sequence of requests, so a snapshot is an observation window. Historical dates cannot be reconstructed from this endpoint. Extraction keeps the selected metadata in memory, making the organization list the primary sizing control.

## Storage and scheduling

The default `--mode append` preserves earlier dates and replaces **all rows for the observed day**. A same-day rerun can therefore remove a repository that became inactive. `--mode overwrite` replaces the entire warehouse history with the current collection. Use a separate `--database` path to try it. dlt loads nonempty frames through Arrow/Parquet into temporary staging. A single DuckDB transaction publishes both the snapshot and the run counts. An empty day still receives a run record.

| Object | Grain |
| --- | --- |
| `repo_snapshots` | One active repository per UTC date, unique on date and repository ID |
| `snapshot_runs` | One completed collection per date, with observed time and distinct seen/active counts |
| `latest_repositories` | Rows for the most recent completed date, including an empty result on an empty day |

[GitHub Actions](.github/workflows/schedule.yml) runs daily at **05:17 UTC** or manually from the Actions tab on the default branch. Each run tests the pipeline, restores the last successful warehouse, collects live data, and uploads the database with 90-day artifact retention. The first run starts from the checked-in seed. If the prior artifact expires or disappears, restoration fails to protect the historical record. Keep a separate backup for long-term recovery. The workflow serializes warehouse writers and does not push database changes to the branch.

## Explore the database

Open the downloaded file with `duckdb data/output.duckdb`, or use `duckdb.connect("data/output.duckdb", read_only=True)` in Python.

```sql
SELECT snapshot_date, repos_seen, repos_active
FROM snapshot_runs ORDER BY snapshot_date DESC;

SELECT full_name, stars, forks, stars_per_fork, days_since_push
FROM latest_repositories ORDER BY stars DESC LIMIT 10;

SELECT snapshot_date, stars, stars - lag(stars) OVER (ORDER BY snapshot_date) AS star_change
FROM repo_snapshots WHERE full_name = 'duckdb/duckdb' ORDER BY snapshot_date;
```

The star change spans consecutive observed dates for that repository. Gaps can reflect missed collections, configuration changes, or the activity filter.

Implementation references include the [GitHub repositories API](https://docs.github.com/en/rest/repos/repos), [GitHub rate limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api), and [dlt DuckDB destination](https://dlthub.com/docs/dlt-ecosystem/destinations/duckdb).
