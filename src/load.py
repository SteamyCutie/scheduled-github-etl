"""Load typed Arrow data through dlt, then publish the complete day in one DuckDB transaction."""

from pathlib import Path
from tempfile import TemporaryDirectory

import dlt
import duckdb


def publish(frame, path, observed_at, seen, mode="append"):
    if mode not in ("append", "overwrite"):
        raise ValueError("Unknown load mode")
    path = Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    day = observed_at.date()
    with TemporaryDirectory() as work:
        stage = Path(work) / "stage.duckdb"
        if frame.height:
            pipeline = dlt.pipeline(
                pipeline_name="github_repositories",
                pipelines_dir=str(Path(work) / "state"),
                destination=dlt.destinations.duckdb(str(stage)),
                dataset_name="incoming",
            )
            info = pipeline.run(
                frame.to_arrow(),
                table_name="repos",
                write_disposition="replace",
                loader_file_format="parquet",
            )
            info.raise_on_failed_jobs()
        with duckdb.connect(str(path)) as db:
            db.register("layout", frame.head(0).to_arrow())
            if frame.height:
                # DuckDB ATTACH expects a string literal.
                quoted = str(stage).replace("'", "''")
                db.execute(f"ATTACH '{quoted}' AS stage (READ_ONLY)")
            db.execute("BEGIN")
            db.execute(
                "CREATE TABLE IF NOT EXISTS repo_snapshots AS SELECT * FROM layout LIMIT 0"
            )
            db.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS repo_day ON repo_snapshots(snapshot_date,repo_id)"
            )
            db.execute("""CREATE TABLE IF NOT EXISTS snapshot_runs
                          (snapshot_date DATE PRIMARY KEY, observed_at TIMESTAMPTZ, repos_seen BIGINT,
                           repos_active BIGINT)""")
            for table in ("repo_snapshots", "snapshot_runs"):
                if mode == "overwrite":
                    db.execute(f"DELETE FROM {table}")
                else:
                    db.execute(f"DELETE FROM {table} WHERE snapshot_date=?", [day])
            if frame.height:
                columns = ", ".join(frame.columns)
                db.execute(
                    f"INSERT INTO repo_snapshots BY NAME SELECT {columns} FROM stage.incoming.repos"
                )
            db.execute(
                "INSERT INTO snapshot_runs VALUES (?,?,?,?)",
                [day, observed_at, seen, frame.height],
            )
            db.execute("""CREATE OR REPLACE VIEW latest_repositories AS SELECT * FROM repo_snapshots
                          WHERE snapshot_date=(SELECT max(snapshot_date) FROM snapshot_runs)""")
            db.execute("COMMIT")
