import pyarrow as pa
import pyarrow.parquet as pq
import shapely
from pyarrow.fs import LocalFileSystem, SubTreeFileSystem

from gtfs_zone_feed_fetch import divisions as divisions_module
from gtfs_zone_feed_fetch.divisions import (
    Division,
    Divisions,
    groups_holding,
    latest_overture_release,
    row_groups,
)
from gtfs_zone_feed_fetch.places import Located, division_tags, place_tags

JP = Division("jp", "country", "日本", "Japan", "JP", "", "")
TOKYO = Division("tokyo", "region", "東京都", "Tokyo", "JP", "JP-13", "jp")
ARAKAWA = Division("arakawa", "locality", "荒川区", "Arakawa", "JP", "JP-13", "tokyo")
BOSTON = Division("boston", "locality", "Boston", "", "US", "US-MA", "ma")


def table(rows):
    """A division table of (Division, polygon) rows, English names as given."""
    shapes = [shape for _, shape in rows]
    bounds = shapely.bounds(shapes)
    return pa.table(
        {
            **{
                field: [getattr(d, field) or None for d, _ in rows]
                for field in divisions_module.FIELDS
            },
            "xmin": bounds[:, 0],
            "ymin": bounds[:, 1],
            "xmax": bounds[:, 2],
            "ymax": bounds[:, 3],
            "geometry": shapely.to_wkb(shapes),
        }
    )


def write_divisions(path, rows):
    pq.write_table(table(rows), path, row_group_size=1)
    return Divisions(path)


def test_containing(tmp_path):
    divisions = write_divisions(
        tmp_path / "d.parquet",
        [
            (JP, shapely.box(129, 30, 146, 46)),
            (TOKYO, shapely.box(139, 35, 140, 36)),
            (ARAKAWA, shapely.box(139.7, 35.7, 139.8, 35.8)),
            # A second area of the same division.
            (ARAKAWA, shapely.box(139.74, 35.74, 139.76, 35.76)),
            (BOSTON, shapely.box(-71.2, 42.2, -71.0, 42.4)),
            # Its bbox holds the Boston station, its shape does not.
            (
                Division("ring", "locality", "Ring", "", "US", "", ""),
                shapely.box(-72, 42, -70, 43).difference(
                    shapely.box(-71.5, 42.1, -70.5, 42.9)
                ),
            ),
        ],
    )
    assert divisions.containing([(35.75, 139.75), (42.3, -71.1), (0, 0)]) == [
        (JP, TOKYO, ARAKAWA),
        (BOSTON,),
        (),
    ]
    assert divisions.containing([]) == []


def test_english_name_same_as_name_is_empty(tmp_path):
    same = Division("boston", "locality", "Boston", "Boston", "US", "US-MA", "ma")
    divisions = write_divisions(
        tmp_path / "d.parquet", [(same, shapely.box(-71.2, 42.2, -71.0, 42.4))]
    )
    assert divisions.containing([(42.3, -71.1)]) == [(BOSTON,)]


def test_row_groups_split_by_kind_and_bytes(monkeypatch):
    box = shapely.box(0, 0, 1, 1)
    size = len(shapely.to_wkb(box))
    monkeypatch.setattr(divisions_module, "GROUP_BYTES", 2 * size)
    rows = [(JP, box), (TOKYO, box), (TOKYO, box), (TOKYO, box), (ARAKAWA, box)]
    batches = table(rows).to_batches(max_chunksize=2)
    groups = list(row_groups(batches))
    assert [g.column("kind").to_pylist() for g in groups] == [
        ["country"],
        ["region", "region"],
        ["region"],
        ["locality"],
    ]
    assert list(row_groups([])) == []


def station(weight, *divisions):
    return Located(0, 0, weight, "", "Japan", "JP", divisions)


def test_municipalities_by_stop_times_with_english_names():
    sumida = Division("sumida", "locality", "墨田区", "Sumida", "JP", "JP-13", "tokyo")
    tags = place_tags(
        [
            station(1, JP, TOKYO, ARAKAWA),
            station(5, JP, TOKYO, sumida),
            station(2, JP, TOKYO, ARAKAWA),
        ]
    )
    assert tags["municipalities"] == ["墨田区", "Sumida", "荒川区", "Arakawa"]


def test_no_municipalities_without_localities():
    assert "municipalities" not in place_tags([station(1)])
    assert "municipalities" not in place_tags([station(1, JP, TOKYO)])


def test_division_tags_by_stop_times_then_kind():
    tags = division_tags([station(1, JP, TOKYO, ARAKAWA), station(2, JP, TOKYO)])
    assert tags == [
        {
            "id": "jp",
            "kind": "country",
            "name": "日本",
            "nameEn": "Japan",
            "country": "JP",
            "stopTimes": 3,
        },
        {
            "id": "tokyo",
            "kind": "region",
            "name": "東京都",
            "nameEn": "Tokyo",
            "country": "JP",
            "region": "JP-13",
            "parent": "jp",
            "stopTimes": 3,
        },
        {
            "id": "arakawa",
            "kind": "locality",
            "name": "荒川区",
            "nameEn": "Arakawa",
            "country": "JP",
            "region": "JP-13",
            "parent": "tokyo",
            "stopTimes": 1,
        },
    ]
    assert division_tags([station(1)]) == []


def test_only_row_groups_holding_a_station_are_read(tmp_path):
    divisions = write_divisions(
        tmp_path / "d.parquet",
        [
            (ARAKAWA, shapely.box(139.7, 35.7, 139.8, 35.8)),
            (BOSTON, shapely.box(-71.2, 42.2, -71.0, 42.4)),
        ],
    )
    source = pq.ParquetFile(divisions.path)
    tree = shapely.STRtree(shapely.points([139.75], [35.75]))
    assert groups_holding(source, tree) == [0]


def test_latest_overture_release_is_the_greatest_directory(tmp_path):
    release = tmp_path / "overturemaps-us-west-2" / "release"
    for name in ("2026-09-17.0", "2026-11-18.0", "2026-10-22.1"):
        (release / name).mkdir(parents=True)
    (release / "2027-readme.txt").write_text("")
    filesystem = SubTreeFileSystem(str(tmp_path), LocalFileSystem())
    assert latest_overture_release(filesystem) == "2026-11-18.0"
