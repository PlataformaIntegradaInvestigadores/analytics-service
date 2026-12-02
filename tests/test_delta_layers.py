"""Exercise the storage contract independently of platform integration."""

from concurrent.futures import ThreadPoolExecutor

import pyarrow as pa
import pytest

from app.data.layers import LayerStore
from app.domain.common import AnalyticsError


def tables(years):
    return {
        "gold_years": {
            "layer": "gold",
            "schema": pa.schema([("year", pa.int64())]),
            "batches": [[{"year": y} for y in years]],
        }
    }


def test_compatibility_conflict_history_and_empty_snapshot(tmp_path):
    legacy = LayerStore(tmp_path, create=True)
    first = legacy.publish(tables([2020]), {}, {})
    store = LayerStore(tmp_path, table_format="delta")

    def publish(years, parent):
        return store.publish(tables(years), {}, {}, expected_parent=parent)

    delta = publish([2021], first["release_id"])
    assert delta["tables"]["gold_years"]["version"] == 0
    assert store.read_table(first, "gold_years") == [{"year": 2020}]
    assert publish([2021], first["release_id"]) == delta

    def attempt(year):
        try:
            return publish([year], delta["release_id"])["release_id"]
        except AnalyticsError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as workers:
        outcomes = list(workers.map(attempt, [2022, 2023]))
    assert outcomes.count("concurrent_release") == 1
    head = store.release()
    assert head["release_id"] in outcomes
    assert store.read_table(delta, "gold_years") == [{"year": 2021}]
    empty = publish([], head["release_id"])
    assert not store.read_table(empty, "gold_years")
    assert store.verify()["status"] == "passed"
    assert publish([], empty["release_id"]) == empty


def test_incomplete_multitable_write_and_data_corruption(tmp_path):
    store = LayerStore(tmp_path, create=True, table_format="delta")
    first = store.publish(tables([2020]), {}, {})

    def interrupted():
        raise OSError("interrupted input")
        yield

    next_tables = tables([2021])
    next_tables["silver_other"] = {
        **next_tables["gold_years"],
        "batches": interrupted(),
    }
    with pytest.raises(OSError, match="interrupted"):
        store.publish(next_tables, {}, {}, expected_parent=first["release_id"])
    assert store.release() == first and store.read_table(first, "gold_years") == [
        {"year": 2020}
    ]
    assert (
        store.publish(tables([2020]), {}, {}, expected_parent=first["release_id"])
        == first
    )
    second = store.publish(tables([2021]), {}, {}, expected_parent=first["release_id"])
    assert store.verify(second["release_id"])["tables_verified"] == 1
    from deltalake import DeltaTable

    current = DeltaTable(
        str(tmp_path / "tables" / "gold_years"),
        version=second["tables"]["gold_years"]["version"],
    )
    basename = current.file_uris()[0].rsplit("/", 1)[-1]
    (tmp_path / "tables" / "gold_years" / basename).write_bytes(b"damaged")
    with pytest.raises(AnalyticsError, match="Delta data files differ"):
        store.verify()
    assert store.verify(first["release_id"])["status"] == "passed"
