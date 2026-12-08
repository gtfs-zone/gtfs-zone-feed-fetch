# gtfs-zone-feed-fetch

Shared Python library for the gtfs.zone pipelines (feed-catalog,
timetable-sites, crimes): one fetch per schedule and the facts every consumer
reads from it.

- `fetch`: a conditional GET streamed to a temp file, hashed on the way.
- `sniff`: what a body is from its first bytes.
- `store`: the schedule bucket's layout (`gtfs/<sha256>.zip`,
  `gtfs/<sha256>.facts.json`, `gtfs/<sha256>.fingerprint.parquet`,
  `gtfs/index.json`) and `lookup` of a URL in
  the index.
- `urls`: `normalize_url`, the key the index is keyed by.
- `zipfacts`: what a zip's central directory says.
- `facts`: feed_info, service range, agencies, counts, languages, location and
  place tags of a zip, in one streaming pass (`scan`) or from a parsed feed
  (`Summary`).
- `fingerprint`: per agency the cells of a global 150 m grid its trips stop
  in and the edges between consecutive cells, from `scan_archive` (or with
  the facts from `scan_fingerprinted`), as a parquet file, and `containment`
  of one agency's edges in another's.
- `divisions`: the Overture countries, dependencies, regions, counties and
  localities containing each station, from a file written by `build` (the
  `divisions` extra, or `scripts/divisions.py`), for the place tags.
- `pool`: run a function over many items in memory-capped worker processes.

```toml
[tool.uv.sources]
gtfs-zone-feed-fetch = { git = "https://github.com/gtfs-zone/gtfs-zone-feed-fetch.git", tag = "v0.1.0" }
```

```bash
scripts/check.sh   # lint, format, dependencies and tests
```

Licensed under AGPL-3.0-or-later.
