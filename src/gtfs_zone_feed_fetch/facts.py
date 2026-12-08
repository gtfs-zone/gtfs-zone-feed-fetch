"""What a GTFS zip contains: feed_info, service range, agencies, counts,
languages and where it runs.

`feed_facts` turns a `Summary` into the facts document. A caller that has
already parsed the feed fills the summary from it; `scan` fills it from the
whole zip in one streaming pass, keeping a count per stop, and per trip its
agency and its interned stop pattern for the agency fingerprints."""

import hashlib
import io
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from gtfs_zone_feed_fetch.cleaned import Cleaned
from gtfs_zone_feed_fetch.divisions import Divisions
from gtfs_zone_feed_fetch.fingerprint import FeedFingerprint, Fingerprinter
from gtfs_zone_feed_fetch.languages import FeedLanguages, feed_languages
from gtfs_zone_feed_fetch.places import (
    Located,
    division_tags,
    feed_location,
    feed_place,
    locate,
    place_tags,
    station_weights,
)
from gtfs_zone_feed_fetch.reader import (
    Agency,
    Archive,
    FeedInfo,
    MissingFiles,
    ZipSource,
    open_zip,
    parse_int,
    read_agencies,
    read_calendar_dates,
    read_calendars,
    read_feed_info,
    read_stops,
)
from gtfs_zone_feed_fetch.service import service_range

# Bumped when `scan` or `feed_facts` would give a different document for the
# same zip, so stored facts are computed again. 4: municipality tags when
# `scan` is given localities. 5: `divisions` when `scan` is given divisions.
FACTS_VERSION = 5


@dataclass(frozen=True, slots=True)
class Summary:
    agencies: tuple[Agency, ...]
    feed_info: FeedInfo | None
    routes: int
    route_types: frozenset[int]
    stops: int
    trips: int
    start: date | None
    end: date | None
    # None when feed_lang is mul with no other language to go by.
    languages: FeedLanguages | None


def zip_digest(source: ZipSource) -> tuple[int, str]:
    """Size and sha256 of zip bytes or a seekable binary file."""
    if isinstance(source, bytes):
        return len(source), hashlib.sha256(source).hexdigest()
    source.seek(0)
    digest = hashlib.file_digest(source, "sha256").hexdigest()
    return source.seek(0, io.SEEK_END), digest


def feed_facts(
    size: int,
    sha256: str,
    summary: Summary,
    filtered: bool,
    stations: list[Located],
    cleaned_hash: str = "",
) -> dict[str, Any]:
    """Size, hash, feed_info, service range, agencies, counts, languages and
    location, with `stations` the feed's located stations. `filtered` marks
    counts taken after a route filter; `cleaned_hash` is written when given."""
    start, end = summary.start, summary.end
    facts: dict[str, Any] = {
        "bytes": size,
        "sha256": sha256,
        "service": {
            "start": start and start.isoformat(),
            "end": end and end.isoformat(),
        },
        "agencies": [
            {"name": agency.name, "url": agency.url, "timezone": agency.timezone}
            for agency in summary.agencies
        ],
        "counts": {
            "routes": summary.routes,
            "stops": summary.stops,
            "trips": summary.trips,
        },
        "routeTypes": sorted(summary.route_types),
        "filtered": filtered,
    }
    if cleaned_hash:
        facts["cleanedHash"] = cleaned_hash
    if languages := summary.languages:
        facts["languages"] = {
            "default": languages.default,
            "offered": list(languages.offered),
            "readings": list(languages.readings),
        }
    if info := summary.feed_info:
        facts["feedInfo"] = {
            "publisher": info.publisher_name,
            "publisherUrl": info.publisher_url,
            "version": info.version,
            "start": info.start and info.start.isoformat(),
            "end": info.end and info.end.isoformat(),
        }
    if location := feed_location(stations):
        facts["location"] = location
        facts["placeTags"] = place_tags(stations)
        if tags := division_tags(stations):
            facts["divisions"] = tags
    if place := feed_place(stations):
        facts["place"] = {
            "countryCode": place.country_code,
            "country": place.country,
            "region": place.region,
        }
    return facts


def scan_archive(
    archive: Archive, divisions: Divisions | None = None
) -> tuple[Summary, list[Located], FeedFingerprint]:
    """The summary, located stations and agency fingerprints of every route,
    trip and stop time, reading stop_times once."""
    if missing := archive.missing():
        raise MissingFiles(f"GTFS zip is missing {', '.join(missing)}")

    stops = read_stops(archive)
    agencies = read_agencies(archive)
    prints = Fingerprinter(stops, agencies)

    routes = 0
    route_types: set[int] = set()
    for route_type, route_id, agency_id in archive.values(
        "routes", ("route_type", "route_id", "agency_id")
    ):
        routes += 1
        prints.add_route(route_id, agency_id)
        try:
            value = parse_int(route_type)
        except ValueError:
            continue
        if value is not None:
            route_types.add(value)

    trips = 0
    service_ids: set[str] = set()
    for service_id, trip_id, route_id in archive.values(
        "trips", ("service_id", "trip_id", "route_id")
    ):
        trips += 1
        service_ids.add(service_id)
        prints.add_trip(trip_id, route_id)

    stop_times: Counter[str] = Counter(
        prints.trace(
            archive.values("stop_times", ("trip_id", "stop_id", "stop_sequence"))
        )
    )
    fingerprint = prints.finish()
    # Its per-trip state is done with; the heap it frees serves `locate`, which
    # runs near a capped worker's address space limit on the largest feeds.
    del prints
    feed_info = read_feed_info(archive)
    start, end = service_range(
        read_calendars(archive, service_ids),
        read_calendar_dates(archive, service_ids),
    )
    try:
        languages = feed_languages(
            feed_info.lang if feed_info else "",
            [agency.lang for agency in agencies.values()],
            (code.strip() for (code,) in archive.values("translations", ("language",))),
        )
    except ValueError:
        languages = None

    summary = Summary(
        agencies=tuple(agencies.values()),
        feed_info=feed_info,
        routes=routes,
        route_types=frozenset(route_types),
        stops=len(stops),
        trips=trips,
        start=start,
        end=end,
        languages=languages,
    )
    weights = station_weights(stops, stop_times)
    del stops, stop_times
    stations = locate(weights, divisions)
    return summary, stations, fingerprint


def scan(path: Path, divisions: Divisions | None = None) -> dict[str, Any]:
    """The facts of the whole zip at `path`, with its cleaned hash, and with
    municipality and division tags when `divisions` is given. Raises
    MissingFiles, or the error of a member that cannot be read."""
    return scan_fingerprinted(path, divisions)[0]


def scan_fingerprinted(
    path: Path, divisions: Divisions | None = None
) -> tuple[dict[str, Any], FeedFingerprint]:
    """`scan`'s facts and the zip's agency fingerprints, from the same pass."""
    with path.open("rb") as handle:
        size, sha256 = zip_digest(handle)
        with open_zip(handle) as raw:
            archive = Archive(raw, Cleaned())
            summary, stations, fingerprint = scan_archive(archive, divisions)
            cleaned_hash = archive.cleaned_hash()
    facts = feed_facts(size, sha256, summary, False, stations, cleaned_hash)
    return facts, fingerprint
