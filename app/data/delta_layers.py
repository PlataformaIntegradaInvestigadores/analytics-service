"""Private local Delta snapshots. A catalog release always pins a table version."""

from pathlib import Path
from urllib.parse import unquote, urlsplit
from urllib.request import url2pathname

import pyarrow as pa
import pyarrow.parquet as pq
from deltalake import CommitProperties, DeltaTable, write_deltalake
from deltalake.exceptions import DeltaError

from app.core.provenance import sha256_file
from app.domain.common import AnalyticsError, fingerprint


def _open(path, version):
    try:
        return DeltaTable(str(path), version=version)
    except (DeltaError, OSError, ValueError) as exc:
        raise AnalyticsError("layer_integrity", "Delta version unavailable") from exc


def _files_digest(table, path):
    files = {}
    for uri in table.file_uris():
        if uri.startswith("file:"):
            filename = Path(url2pathname(urlsplit(uri).path))
        else:
            filename = Path(unquote(uri))
        filename = filename.resolve()
        if not filename.is_relative_to(path) or not filename.is_file():
            raise AnalyticsError("layer_integrity", "Delta data file unavailable")
        files[filename.relative_to(path).as_posix()] = sha256_file(filename)
    return fingerprint(files)


def read_snapshot(path, spec, *, columns=None):
    table = _open(path, spec["version"])
    if _files_digest(table, path) != spec["files_sha256"]:
        raise AnalyticsError("layer_integrity", "Delta data files differ from release")
    schema = pa.schema(table.schema().to_arrow())
    try:
        result = table.to_pyarrow_table(columns=columns, engine="datafusion")
    except (DeltaError, OSError, ValueError) as exc:
        raise AnalyticsError(
            "layer_integrity", "Cannot read pinned Delta data"
        ) from exc
    # Delta represents ordinary UTF-8 as Arrow large_string/string_view on some engines.
    declared = pa.schema([(k, pa.type_for_alias(v)) for k, v in spec["schema"].items()])
    if set(schema.names) != set(declared.names) or result.num_rows != spec["rows"]:
        raise AnalyticsError("layer_integrity", "Delta schema or row count differs")
    # JSON manifests canonicalize dictionary keys. Use the Delta column order.
    expected = pa.schema([declared.field(k) for k in schema.names])
    normalized = pa.schema(
        [
            (
                f.name,
                (
                    pa.string()
                    if pa.types.is_large_string(f.type)
                    or pa.types.is_string_view(f.type)
                    else f.type
                ),
            )
            for f in schema
        ]
    )
    if normalized != expected:
        raise AnalyticsError("layer_integrity", "Delta column types differ")
    selected = schema.names if columns is None else columns
    return result.select(selected).cast(
        pa.schema([expected.field(k) for k in selected])
    )


def publish_snapshot(path, parquet, spec, previous=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    if (
        previous
        and previous.get("extension") == ".delta"
        and previous["object_sha256"] == spec["object_sha256"]
    ):
        read_snapshot(path, previous)
        return {**previous, "layer": spec["layer"]}
    latest = _open(path, None) if (path / "_delta_log").is_dir() else None
    source = pq.read_table(parquet)
    if (
        latest is None
        or next(iter(latest.history(1))).get("sourceParquetSHA256")
        != spec["object_sha256"]
    ):
        write_deltalake(
            str(path) if latest is None else latest,
            source,
            mode="error" if latest is None else "overwrite",
            configuration=(
                {"delta.enableExpiredLogCleanup": "false"} if latest is None else None
            ),
            commit_properties=CommitProperties(
                custom_metadata={"sourceParquetSHA256": spec["object_sha256"]}
            ),
        )
        latest = _open(path, None)
    snapshot = {
        **spec,
        "extension": ".delta",
        "version": latest.version(),
        "files_sha256": _files_digest(latest, path),
    }
    actual = read_snapshot(path, snapshot)
    if not actual.equals(source):
        order = [(k, "ascending") for k in source.column_names]
        if not actual.sort_by(order).equals(source.sort_by(order)):
            raise AnalyticsError("layer_integrity", "Delta values differ from input")
    return snapshot
