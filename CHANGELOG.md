# Changelog

## [0.9.1](https://github.com/gtfs-zone/gtfs-zone-feed-fetch/compare/v0.9.0...v0.9.1) (2026-12-22)


### Documentation

* describe sign-off and the release PR ([0450270](https://github.com/gtfs-zone/gtfs-zone-feed-fetch/commit/04502708840b59231cba52d3e7579d2e015f52cf))


### Build System

* pin the Python the images run ([d72c0ce](https://github.com/gtfs-zone/gtfs-zone-feed-fetch/commit/d72c0cea126a690df3c596cd84c32ee7ec6e0925))


### CI Improvements

* call the shared check and security workflows ([cdaecd0](https://github.com/gtfs-zone/gtfs-zone-feed-fetch/commit/cdaecd0deb9e3444f9319e5f02beb7cfc6240346))
* follow the shared OpenRail-compatible practices ([825a397](https://github.com/gtfs-zone/gtfs-zone-feed-fetch/commit/825a3973999bc646eb502368c20cb1907649081c))
* release with release-please ([14c9f18](https://github.com/gtfs-zone/gtfs-zone-feed-fetch/commit/14c9f1836bf7c9ccac8dafc8b244cc59584f42f2))

## v0.9.0 (2026-12-08)

### BREAKING CHANGE

- `gtfs_zone_feed_fetch.localities` is replaced by
`gtfs_zone_feed_fetch.divisions`, and the extra is renamed `divisions`.

### Feat

- place tags from Overture divisions

## v0.8.1 (2026-11-25)

### Fix

- **pool**: capped workers use Arrow's system memory pool, locality row groups read on one thread

## v0.8.0 (2026-11-25)

### Feat

- **fingerprint**: parquet file per zip at gtfs/<sha256>.fingerprint.parquet, scan_fingerprinted returns facts and fingerprint from one pass
- **fingerprint**: per-agency cell and edge sets on a 150 m grid from scan_archive, containment with one-cell tolerance

## v0.7.0 (2026-11-23)

### Feat

- **store**: urls.normalize_url, the index key, and store.lookup / stored_zip for readers of the index

## v0.6.0 (2026-11-22)

### Feat

- **facts**: FACTS_VERSION 4, facts recomputed with municipality tags

## v0.5.0 (2026-11-22)

### Feat

- **facts**: cleanedHash in scan, an order-independent hash of every GTFS table but feed_info; FACTS_VERSION 3

## v0.4.0 (2026-11-22)

### Feat

- **localities**: build takes a duckdb memory_limit

## v0.3.0 (2026-11-22)

### Feat

- **localities**: build and latest_overture_release in the library, duckdb as the localities extra, S3 scheme from the endpoint

## v0.2.0 (2026-11-22)

### Feat

- **localities**: Localities.s3 for a file in an S3 bucket
- **localities**: read only the row groups whose bounds hold a station, from a local file or a pyarrow filesystem
- **places**: municipality place tags from Overture localities containing each station

## v0.1.1 (2026-11-19)

### Fix

- **languages**: codes not understood are listed in unknown instead of failing

## v0.1.0 (2026-11-19)

### Feat

- fetch, store layout, zip facts and streaming feed facts shared by the gtfs.zone pipelines
