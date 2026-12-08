"""The Overture divisions containing a feed's stations, for its place tags.

The data is Overture Maps' `division_area` land rows of the `KINDS`
subtypes, derived from OpenStreetMap, in a parquet file written by `build`:
one row per area with its division's id, kind, primary and English names,
country and region codes, parent id, bbox and WKB geometry. Rows are in
`KINDS` order, each kind sorted along a Hilbert curve, and a row group holds about
`GROUP_BYTES` of geometry, so a group of countries has few rows and a group
of localities covers a small area. Only row groups whose bounds hold a
station are read, one at a time, and only geometries whose bbox holds a
station are parsed, so on a remote filesystem (S3) a feed reads a small part
of the file.
"""

from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import shapely
from pyarrow.fs import FileSelector, FileSystem, FileType, S3FileSystem

ATTRIBUTION = "Places: Overture Maps Foundation, from OpenStreetMap contributors (ODbL)"

# Overture's public bucket: one prefix per release under `release/`.
OVERTURE_BUCKET = "overturemaps-us-west-2"
OVERTURE_REGION = "us-west-2"
# Overture subtypes kept, largest first; the file is sorted in this order.
KINDS = ("country", "dependency", "region", "county", "locality")
# Geometry bytes per row group, about what 2,000 localities take. A bbox
# filter skips whole groups by their min / max stats.
GROUP_BYTES = 10_000_000
# Rows per batch read from duckdb while writing, a few MB of geometry.
BATCH = 1_000
# duckdb threads in `build`: each sort thread holds its own buffers, and at
# 16 the locality sort does not fit a 2 GB memory limit.
THREADS = 2
WORLD = "{'min_x': -180, 'min_y': -90, 'max_x': 180, 'max_y': 90}::BOX_2D"

BOUNDS = ("xmin", "ymin", "xmax", "ymax")
FIELDS = ("id", "kind", "name", "name_en", "country", "region", "parent")
COLUMNS = [*FIELDS, *BOUNDS, "geometry"]


@dataclass(frozen=True, slots=True)
class Division:
    # Overture's division id, the same for every area of a division.
    id: str
    # One of `KINDS`.
    kind: str
    name: str
    # Overture's English name; empty when it has none or it is `name`.
    name_en: str
    # ISO 3166-1 alpha-2.
    country: str
    # ISO 3166-2; empty for a country or dependency.
    region: str
    # The nearest division above it of one of `KINDS`; empty for a country.
    parent: str


class Divisions:
    """Lookups in the division file at `path`, on `filesystem` when given."""

    def __init__(self, path: Path | str, filesystem: FileSystem | None = None) -> None:
        self.path = str(path)
        self.filesystem = filesystem

    @classmethod
    def s3(
        cls, path: str, endpoint: str, access_key: str, secret_key: str, region: str
    ) -> "Divisions":
        """The file at `path` (`<bucket>/<key>`) on an S3 endpoint, with the
        bucket in the path (Garage)."""
        filesystem = S3FileSystem(
            access_key=access_key,
            secret_key=secret_key,
            region=region,
            endpoint_override=endpoint,
            scheme="http" if endpoint.startswith("http://") else "https",
            force_virtual_addressing=False,
        )
        return cls(path, filesystem)

    def containing(
        self, points: Sequence[tuple[float, float]]
    ) -> list[tuple[Division, ...]]:
        """The divisions each (lat, lon) point is in or on the edge of, each
        once, in file order (largest kind first)."""
        if not points:
            return []
        found: list[dict[str, Division]] = [{} for _ in points]
        lats = np.array([p[0] for p in points])
        lons = np.array([p[1] for p in points])
        tree = shapely.STRtree(shapely.points(lons, lats))
        with pq.ParquetFile(
            self.filesystem.open_input_file(self.path) if self.filesystem else self.path
        ) as source:
            for group in groups_holding(source, tree):
                # One thread: each Arrow thread's malloc arena reserves
                # address space, and a group is small.
                table = source.read_row_group(group, columns=COLUMNS, use_threads=False)
                held = rows_holding(table, tree, lats, lons)
                divisions = read_divisions(table, [row for row, _ in held])
                for division, (_, inside) in zip(divisions, held, strict=True):
                    for point in inside.tolist():
                        found[point].setdefault(division.id, division)
        return [tuple(f.values()) for f in found]


def read_divisions(table: pa.Table, rows: list[int]) -> list[Division]:
    """The divisions of `table`'s `rows`, in order."""
    picked = table.select(list(FIELDS)).take(pa.array(rows, pa.int64())).to_pylist()
    return [
        Division(
            **{f: value or "" for f, value in d.items()}
            | {"name_en": "" if d["name_en"] == d["name"] else d["name_en"] or ""}
        )
        for d in picked
    ]


def groups_holding(source: pq.ParquetFile, tree: shapely.STRtree) -> list[int]:
    """The row groups whose bounds, from their column statistics, hold a point
    of `tree`."""
    meta = source.metadata
    index = {meta.schema.column(i).name: i for i in range(meta.num_columns)}
    bounds = []
    for group in range(meta.num_row_groups):
        columns = meta.row_group(group)
        stats = {c: columns.column(index[c]).statistics for c in BOUNDS}
        bounds.append(
            (stats["xmin"].min, stats["ymin"].min, stats["xmax"].max, stats["ymax"].max)
        )
    # One box at a time: a country group's box can hold every point, and all
    # pairs at once would be groups times points.
    return [
        group for group, box in enumerate(bounds) if len(tree.query(shapely.box(*box)))
    ]


def rows_holding(
    table: pa.Table, tree: shapely.STRtree, lats: np.ndarray, lons: np.ndarray
) -> list[tuple[int, np.ndarray]]:
    """(row, points of `tree` in or on the edge of the row's geometry) for each
    row holding one. A row is parsed only when its bbox holds a point, and
    queried alone: a country's bbox can hold every point."""
    boxes = shapely.box(*(table.column(c).to_numpy() for c in BOUNDS))
    geometry = table.column("geometry")
    held = []
    for row, box in enumerate(boxes):
        points = tree.query(box)
        if not len(points):
            continue
        shape = shapely.from_wkb(geometry[row].as_py())
        # Prepared, a polygon tests each point without walking every edge.
        shapely.prepare(shape)
        inside = points[shapely.intersects_xy(shape, lons[points], lats[points])]
        if len(inside):
            held.append((row, inside))
    return held


def latest_overture_release(filesystem: FileSystem | None = None) -> str:
    """The greatest release name under Overture's `release/` prefix (names are
    dates, `2026-11-18.0`), read anonymously unless `filesystem` is given."""
    filesystem = filesystem or S3FileSystem(anonymous=True, region=OVERTURE_REGION)
    infos = filesystem.get_file_info(FileSelector(f"{OVERTURE_BUCKET}/release"))
    return max(i.base_name for i in infos if i.type == FileType.Directory)


def overture_source(release: str) -> str:
    """A release's divisions theme, holding `type=division` and
    `type=division_area`."""
    return f"s3://{OVERTURE_BUCKET}/release/{release}/theme=divisions"


def row_groups(batches: Iterable[pa.RecordBatch]) -> Iterator[pa.Table]:
    """Sorted `batches` cut into tables of one kind each, closed once they
    hold `GROUP_BYTES` of geometry."""
    pending: list[pa.Table] = []
    size = 0
    kind = None
    for batch in batches:
        table = pa.Table.from_batches([batch])
        lengths = pc.binary_length(table.column("geometry")).to_pylist()
        kinds = table.column("kind").to_pylist()
        start = 0
        for i in range(len(table)):
            if (kinds[i] != kind or size >= GROUP_BYTES) and (pending or i > start):
                pending.append(table.slice(start, i - start))
                yield pa.concat_tables(pending)
                pending, size, start = [], 0, i
            kind = kinds[i]
            size += lengths[i] or 0
        pending.append(table.slice(start))
    if sum(len(t) for t in pending):
        yield pa.concat_tables(pending)


def named(batch: pa.RecordBatch, names: pa.Table) -> pa.RecordBatch:
    """`batch` of areas with its divisions' name, English name and parent
    from `names`, in `COLUMNS` order; null where `names` lacks the id."""
    at = pc.index_in(batch.column("id"), value_set=names.column("id"))
    columns = {c: batch.column(c) for c in batch.schema.names}
    for c in ("name", "name_en", "parent"):
        columns[c] = names.column(c).take(at).combine_chunks()
    return pa.record_batch([columns[c] for c in COLUMNS], names=COLUMNS)


def build(
    source: str,
    out: Path | str,
    workdir: Path | str | None = None,
    memory_limit: str | None = None,
) -> int:
    """Write the division file to `out` from an Overture divisions theme at
    `source` (local or `s3://`, see `overture_source`) and return its row
    count. duckdb (the `divisions` extra) keeps its extensions and spill files
    in `workdir` and stays under `memory_limit` (duckdb syntax, `4GB`) when
    given."""
    import duckdb

    con = duckdb.connect()
    if memory_limit is not None:
        con.execute(f"SET memory_limit = '{memory_limit}'")
    if workdir is not None:
        con.execute(f"SET extension_directory = '{Path(workdir) / 'duckdb'}'")
        con.execute(f"SET temp_directory = '{Path(workdir) / 'duckdb-tmp'}'")
    con.execute(f"SET threads = {THREADS}")
    for extension in ("httpfs", "spatial"):
        con.install_extension(extension)
        con.load_extension(extension)
    con.execute(f"SET s3_region = '{OVERTURE_REGION}'")
    kinds = ", ".join(f"'{k}'" for k in KINDS)
    # Names and parents are looked up in Arrow: a join in duckdb leaves the
    # sorts too little of its memory.
    names = con.sql(f"""
        SELECT id, names.primary AS name, names.common['en'] AS name_en,
            list_filter(
                hierarchies[1],
                lambda h: h.subtype IN ({kinds}) AND h.division_id != id
            )[-1].division_id AS parent
        FROM read_parquet('{source}/type=division/*.parquet')
        WHERE subtype IN ({kinds})
    """).to_arrow_table()
    rows = 0
    writer = None
    try:
        # One sorted query per kind: one sort over every kind's geometry
        # does not fit duckdb's memory limit.
        for kind in KINDS:
            query = f"""
                SELECT division_id AS id, subtype AS kind, country, region,
                    bbox.xmin AS xmin, bbox.ymin AS ymin,
                    bbox.xmax AS xmax, bbox.ymax AS ymax,
                    ST_AsWKB(geometry::GEOMETRY) AS geometry
                FROM read_parquet('{source}/type=division_area/*.parquet')
                WHERE subtype = '{kind}' AND class = 'land'
                ORDER BY ST_Hilbert(ST_Centroid(geometry::GEOMETRY), {WORLD})
            """
            # Streamed in batches of `BATCH` rows; `execute` would hold the
            # whole result.
            reader = con.sql(query).to_arrow_reader(BATCH)
            for group in row_groups(named(batch, names) for batch in reader):
                if writer is None:
                    writer = pq.ParquetWriter(out, group.schema, compression="zstd")
                writer.write_table(group, row_group_size=len(group))
                rows += len(group)
    finally:
        if writer is not None:
            writer.close()
    return rows
