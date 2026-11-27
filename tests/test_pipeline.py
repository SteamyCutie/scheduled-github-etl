import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import Mock

import duckdb
import requests

from src.extract import GitHub
from src.load import publish
from src.transform import transform


def repo(i=1, **changes):
    stamp = "2025-06-01T01:00:00Z"
    return dict(
        {
            "id": i,
            "full_name": f"org/r{i}",
            "html_url": f"https://github.com/org/r{i}",
            "stargazers_count": 3,
            "forks_count": 0,
            "archived": False,
            "disabled": False,
            "fork": False,
            "pushed_at": stamp,
            "created_at": stamp,
            "updated_at": stamp,
        },
        **changes,
    )


class PipelineTests(unittest.TestCase):
    def test_active_boundary_and_nulls(self):
        rows = [
            repo(),
            repo(2, archived=True),
            repo(3, disabled=True),
            repo(4, pushed_at=None),
            repo(5, pushed_at="2025-07-01T12:00:00Z"),
            repo(6, pushed_at="2025-05-31T23:59:59Z"),
            repo(7),
            repo(7, forks_count=2),
        ]
        frame, seen = transform(rows, date(2025, 6, 3), 2)
        self.assertEqual(seen, 7)
        self.assertEqual(frame["repo_id"].to_list(), [1, 7])
        self.assertEqual(frame["days_since_push"].to_list(), [2, 2])
        self.assertEqual(frame["stars_per_fork"].to_list(), [None, 1.5])
        self.assertIsNone(frame["license_spdx"][0])

    def test_pagination_and_backoff(self):
        sleep = Mock()
        client = GitHub(pause=sleep)
        next_page = "https://api.github.com/orgs/org/repos?page=2"
        limited = Mock(status_code=429, headers={"Retry-After": "2"})
        first = Mock(status_code=200, links={"next": {"url": next_page}})
        first.json.return_value = [{"private": False, "id": 1}]
        second = Mock(status_code=200, links={})
        second.json.return_value = [{"private": False, "id": 2}]
        client.session.get = Mock(side_effect=[limited, first, second])
        self.assertEqual([r["id"] for r in client.repositories(["org"], [])], [1, 2])
        sleep.assert_called_once_with(2)
        self.assertEqual(client.session.get.call_args.args[0], next_page)

    def test_api_error_propagates(self):
        client = GitHub()
        response = Mock(status_code=404)
        response.raise_for_status.side_effect = requests.HTTPError("not found")
        client.session.get = Mock(return_value=response)
        with self.assertRaises(requests.HTTPError):
            list(client.repositories([], ["org/missing"]))

    def test_snapshot_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "warehouse.duckdb"

            def load(day, rows, mode="append"):
                instant = datetime(2025, 6, day, tzinfo=timezone.utc)
                frame, seen = transform(rows, instant.date(), 10)
                publish(frame, path, instant, seen, mode)

            def query(sql):
                with duckdb.connect(str(path), read_only=True) as db:
                    return db.execute(sql).fetchall()

            load(1, [repo(), repo(2)])
            load(1, [repo(stargazers_count=9)])
            self.assertEqual(
                query("select repo_id, stars from latest_repositories"), [(1, 9)]
            )
            load(2, [repo()])
            load(2, [])
            self.assertEqual(query("select * from latest_repositories"), [])
            self.assertEqual(
                query("select repos_active from snapshot_runs order by snapshot_date"),
                [(1,), (0,)],
            )
            self.assertEqual(query("select count(*) from repo_snapshots"), [(1,)])
            load(3, [repo(3)], "overwrite")
            self.assertEqual(query("select repo_id from repo_snapshots"), [(3,)])
            self.assertEqual(query("select count(*) from snapshot_runs"), [(1,)])
