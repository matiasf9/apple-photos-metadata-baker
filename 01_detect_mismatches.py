#!/usr/bin/env python3
import sys
import math
import argparse
import osxphotos
import photoscript

# Photos stores "no location" as -180.0 in the database (osxphotos treats it the same way).
NO_LOCATION_SENTINEL = -180.0

# Minimum change in the displayed date/time to count as a manual edit.
DATE_THRESHOLD_SECONDS = 60

# Coordinate difference tolerance in degrees (~200 m). Photos' stored location routinely sits
# up to ~130 m from the file's GPS through rounding/precision alone; a deliberate move is
# hundreds of metres or more.
LOCATION_TOLERANCE_DEGREES = 0.002


def classify_date_change(app_date, exif_date, threshold_seconds=DATE_THRESHOLD_SECONDS):
    """
    Compare the date Photos currently shows (app_date) with the original EXIF date
    Photos recorded at import (exif_date).

    Returns:
        "mismatch"     - both the displayed date/time and the actual moment moved: a real edit
        "tz_only"      - the displayed date/time is identical and only the recorded UTC offset
                         differs (Photos assigned a different timezone interpretation than the
                         original EXIF). Usually not a manual edit.
        "same_instant" - the actual moment is identical and only the *displayed* time differs
                         because Photos re-labelled the timezone (typically a +00:00 fallback:
                         file says 11:31 -07:00, Photos shows 18:31 +00:00). Not a manual edit,
                         and baking it would push the artifact into the file.
        None           - no meaningful change, or either date is unknown
    """
    if not app_date or not exif_date:
        return None
    # Wall-clock delta ignores tzinfo entirely (what the user sees); absolute delta compares
    # the actual moments. A manual edit moves both.
    wall_delta = abs((app_date.replace(tzinfo=None) - exif_date.replace(tzinfo=None)).total_seconds())
    absolute_delta = abs((app_date - exif_date).total_seconds())
    if wall_delta > threshold_seconds and absolute_delta > threshold_seconds:
        return "mismatch"
    if wall_delta > threshold_seconds:
        return "same_instant"
    if absolute_delta > threshold_seconds:
        return "tz_only"
    return None


def original_gps(photo):
    """
    Return the (latitude, longitude) the original file carried when it was imported, as
    recorded by Photos in its database (ZEXTENDEDATTRIBUTES, exposed by osxphotos as
    photo.exif_info). This is the same source osxphotos uses for photo.date_original, so
    it works even when the original file isn't downloaded from iCloud.

    Returns:
        (lat, lon)   - the original's location
        (None, None) - Photos recorded that the original had no location
        None         - unknown: Photos has no EXIF snapshot row for this asset at all, so
                       "no location" can't be told apart from "not recorded". Callers must
                       skip the comparison rather than treat it as a manually added location.
    """
    info = photo.exif_info
    if info is None:
        return None
    lat, lon = info.latitude, info.longitude
    if lat is None or lon is None:
        return (None, None)
    if lat == NO_LOCATION_SENTINEL or lon == NO_LOCATION_SENTINEL:
        return (None, None)
    return (float(lat), float(lon))


def is_location_mismatch(db_lat, db_lon, exif_lat, exif_lon):
    """
    Compare DB coordinates and original EXIF coordinates.
    Tolerance: LOCATION_TOLERANCE_DEGREES (~200 m), applied as a distance - the longitude
    tolerance is widened by 1/cos(latitude) so it covers the same metres at any latitude.
    """
    # Both are None -> No location in either, not a mismatch
    if db_lat is None and db_lon is None and exif_lat is None and exif_lon is None:
        return False
    # One is None and the other is not -> Mismatch
    if (db_lat is None or db_lon is None) != (exif_lat is None or exif_lon is None):
        return True
    # Both are set -> Check difference
    lon_tolerance = LOCATION_TOLERANCE_DEGREES / max(math.cos(math.radians(db_lat)), 0.01)
    if abs(db_lat - exif_lat) > LOCATION_TOLERANCE_DEGREES or abs(db_lon - exif_lon) > lon_tolerance:
        return True
    return False


def should_scan(photo):
    """
    Skip hidden and trashed photos, and items from iCloud Shared Albums: those aren't the
    user's own library originals (usually no local file at all), and Photos refuses to add
    them to a regular album - worse, a single one in an AppleScript `add` batch makes Photos
    silently drop the whole batch.
    """
    return not (photo.hidden or photo.intrash or photo.shared)


def add_to_album_verified(uuids, add, members, chunk_size=50, log=print):
    """
    Add photos to an album and make sure they actually arrived.

    Photos.app's AppleScript `add` silently drops the entire batch when any item in it can't
    be added, and photoscript reports success regardless. So: skip what's already there, add
    in chunks, re-read the album after each chunk, and retry any chunk that didn't fully land
    one photo at a time so the good ones still get in.

    Args:
        uuids: photo UUIDs to add
        add: callable(list_of_uuids) that adds them to the album
        members: callable() returning the set of UUIDs currently in the album
        chunk_size: batch size for the AppleScript call

    Returns: list of UUIDs that could not be added even individually.
    """
    present = members()
    todo = [u for u in uuids if u not in present]
    already = len(uuids) - len(todo)
    if already:
        log(f"{already} photo(s) already in the album, adding the remaining {len(todo)}...")
    not_added = []
    done = 0
    for idx in range(0, len(todo), chunk_size):
        chunk = todo[idx : idx + chunk_size]
        add(chunk)
        present = members()
        missing = [u for u in chunk if u not in present]
        if missing:
            log(f"    Photos dropped {len(missing)}/{len(chunk)} of a batch; retrying those one by one...")
            for u in missing:
                add([u])
            present = members()
            not_added += [u for u in missing if u not in present]
        done += len(chunk)
        log(f"Added {done}/{len(todo)} photos to album...")
    return not_added


def main():
    parser = argparse.ArgumentParser(description="Detect metadata mismatches in Apple Photos library.")
    parser.add_argument("--dry-run", action="store_true", help="Only scan and report mismatches, do not tag or modify albums.")
    parser.add_argument("--db", type=str, help="Path to a specific Apple Photos library folder (.photoslibrary).")
    parser.add_argument(
        "--include-timezone-only",
        action="store_true",
        help=(
            "Also flag photos where only the timezone interpretation changed: either the displayed "
            "date/time is identical and just the recorded UTC offset differs, or the actual moment is "
            "identical and only the displayed time differs (e.g. Photos fell back to +00:00). These are "
            "not manual edits, so they're excluded by default."
        ),
    )
    args = parser.parse_args()

    print("Loading Apple Photos database...")
    try:
        if args.db:
            photosdb = osxphotos.PhotosDB(args.db)
        else:
            photosdb = osxphotos.PhotosDB()
    except Exception as e:
        print(f"Error loading Photos database: {e}", file=sys.stderr)
        sys.exit(1)

    photos_all = photosdb.photos()
    print(f"Loaded {len(photos_all)} photos from database.")

    # Everything we compare against comes from the Photos database itself (the original EXIF
    # values Photos snapshotted at import), so photos whose originals aren't downloaded from
    # iCloud can still be scanned. Step 2 is where the file on disk matters.
    photos_to_scan = [p for p in photos_all if should_scan(p)]
    shared_count = sum(1 for p in photos_all if p.shared and not (p.hidden or p.intrash))
    if shared_count:
        print(f"Note: {shared_count} iCloud Shared Album item(s) skipped - not your library originals, and Photos can't put them in a regular album.")
    not_downloaded_count = sum(1 for p in photos_to_scan if not p.path)
    if not_downloaded_count:
        print(
            f"Note: {not_downloaded_count} photo(s) don't have their original downloaded locally from "
            "iCloud. They are still scanned here, but Step 2 can only export them with --force-download "
            "(or after switching to 'Download Originals to this Mac')."
        )

    print(f"Scanning {len(photos_to_scan)} photos...")

    mismatches = []
    scan_errors = 0
    tz_only_count = 0
    same_instant_count = 0
    unknown_original_gps = 0
    reason_counts = {"date changed": 0, "timezone only": 0, "same instant": 0, "location added": 0, "location removed": 0, "location moved": 0}

    for i, photo in enumerate(photos_to_scan):
        try:
            # 1. Compare Date/Time
            # photo.date is the database date (with manual changes)
            # photo.date_original is the original EXIF date Photos recorded at import time
            app_date = photo.date
            exif_date = photo.date_original
            date_change = classify_date_change(app_date, exif_date)
            if date_change in ("tz_only", "same_instant"):
                if date_change == "tz_only":
                    tz_only_count += 1
                else:
                    same_instant_count += 1
                if not args.include_timezone_only:
                    date_change = None

            # 2. Compare Location (GPS)
            db_lat, db_lon = photo.latitude, photo.longitude
            original = original_gps(photo)
            if original is None:
                # No EXIF snapshot for this asset: can't know whether a location was added.
                unknown_original_gps += 1
                exif_lat = exif_lon = None
                loc_mismatch = False
            else:
                exif_lat, exif_lon = original
                loc_mismatch = is_location_mismatch(db_lat, db_lon, exif_lat, exif_lon)

            if date_change or loc_mismatch:
                mismatches.append(photo)
                reason = []
                if date_change:
                    delta = abs((app_date - exif_date).total_seconds())
                    if date_change == "tz_only":
                        reason_counts["timezone only"] += 1
                        reason.append(f"Timezone-only offset change: {delta:.0f}s ({app_date} vs {exif_date})")
                    elif date_change == "same_instant":
                        reason_counts["same instant"] += 1
                        reason.append(f"Same moment, timezone re-labelled: ({app_date} vs {exif_date})")
                    else:
                        reason_counts["date changed"] += 1
                        reason.append(f"Date delta: {delta:.0f}s ({app_date} vs {exif_date})")
                if loc_mismatch:
                    if exif_lat is None:
                        reason_counts["location added"] += 1
                    elif db_lat is None:
                        reason_counts["location removed"] += 1
                    else:
                        reason_counts["location moved"] += 1
                    reason.append(f"Location mismatch: DB({db_lat}, {db_lon}) vs EXIF({exif_lat}, {exif_lon})")

                print(f"[{len(mismatches)}] Mismatch: {photo.filename} (UUID: {photo.uuid})")
                print(f"    Reason: {', '.join(reason)}")
        except Exception as e:
            scan_errors += 1
            print(f"Warning: Failed to compare {photo.filename} (UUID: {photo.uuid}): {e}", file=sys.stderr)

        if (i + 1) % 5000 == 0:
            print(f"Scanned {i + 1}/{len(photos_to_scan)} photos...")

    if scan_errors:
        print(f"\nWarning: {scan_errors} photo(s) could not be compared and were skipped (see warnings above).", file=sys.stderr)

    if (tz_only_count or same_instant_count) and not args.include_timezone_only:
        print(
            f"\nNote: {tz_only_count} photo(s) had identical displayed date/time with a different recorded "
            f"timezone offset, and {same_instant_count} photo(s) were the identical moment shown with a "
            "different timezone label (typically Photos falling back to +00:00) - both excluded as not "
            "manual edits. Re-run with --include-timezone-only to flag them too."
        )

    if unknown_original_gps:
        print(
            f"\nNote: {unknown_original_gps} photo(s) have no original-EXIF snapshot in the Photos database, "
            "so a manually added/changed location on them can't be detected (date changes still are)."
        )

    print(f"\nScan complete. Found {len(mismatches)} mismatched photos.")
    print("  By reason: " + ", ".join(f"{label}: {count}" for label, count in reason_counts.items()))
    print("  Sanity check: a very large 'location added' count usually means originals without GPS, not manual edits.")

    if args.dry_run:
        print("Dry-run mode: skipping album creation and photo tagging.")
        return

    if not mismatches:
        print("No mismatched photos found. Nothing to do!")
        return

    # Add to "Mismatched_Metadata" album
    print("Connecting to Photos.app via AppleScript...")
    try:
        photoslib = photoscript.PhotosLibrary()
        photoslib.activate()

        # Check if the album exists, or create it
        album_names = [a.name for a in photoslib.albums()]
        if "Mismatched_Metadata" in album_names:
            album = photoslib.album("Mismatched_Metadata")
            print("Using existing album 'Mismatched_Metadata'.")
        else:
            album = photoslib.create_album("Mismatched_Metadata")
            print("Created new album 'Mismatched_Metadata'.")

        print("Adding mismatched photos to the album...")
        by_uuid = {p.uuid: p for p in mismatches}
        not_added = add_to_album_verified(
            list(by_uuid),
            add=lambda uuids: album.add([photoscript.Photo(u) for u in uuids]),
            members=lambda: {p.uuid for p in album.photos()},
        )
    except Exception as e:
        print(f"Error communicating with Photos.app: {e}", file=sys.stderr)
        sys.exit(1)

    tagged = len(mismatches) - len(not_added)
    print(f"Tagged {tagged}/{len(mismatches)} photos in Photos.app album 'Mismatched_Metadata'.")
    if not_added:
        print(f"\nERROR: Photos refused to add {len(not_added)} photo(s) to the album even individually:", file=sys.stderr)
        for u in not_added:
            print(f"  {by_uuid[u].original_filename} (UUID: {u})", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()
