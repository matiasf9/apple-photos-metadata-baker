#!/usr/bin/env python3
import os
import sys
import argparse
import datetime
import subprocess
import json
import tempfile
from pathlib import Path
import osxphotos
import photoscript

def get_all_original_gps(filepaths):
    """
    Query GPS coordinates for a list of filepaths in a single batch using exiftool -@.
    Returns a dictionary mapping normalized absolute path string to (latitude, longitude) signed floats.
    """
    gps_data = {}
    if not filepaths:
        return gps_data

    # Write paths to a temporary file (exiftool -@ option)
    with tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False) as temp_file:
        for path in filepaths:
            temp_file.write(f"{path}\n")
        temp_file_path = temp_file.name

    try:
        # Run exiftool in batch mode
        cmd = [
            'exiftool', '-n', '-j',
            '-GPSLatitude', '-GPSLongitude',
            '-GPSLatitudeRef', '-GPSLongitudeRef',
            '-@', temp_file_path
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=True)
        data = json.loads(res.stdout)
        
        for item in data:
            source_file = item.get('SourceFile')
            if not source_file:
                continue
            
            source_file_abs = os.path.abspath(source_file)
            
            lat = item.get('GPSLatitude')
            lon = item.get('GPSLongitude')
            
            if lat is not None:
                lat = float(lat)
            if lon is not None:
                lon = float(lon)
            
            gps_data[source_file_abs] = (lat, lon)
    except Exception as e:
        print(f"Warning: Failed to run batch exiftool query: {e}", file=sys.stderr)
    finally:
        try:
            os.remove(temp_file_path)
        except Exception:
            pass

    return gps_data

def is_location_mismatch(db_lat, db_lon, exif_lat, exif_lon):
    """
    Compare DB coordinates and original EXIF coordinates.
    Threshold: 0.0001 degrees (approx 11m).
    """
    # Both are None -> No location in either, not a mismatch
    if db_lat is None and db_lon is None and exif_lat is None and exif_lon is None:
        return False
    # One is None and the other is not -> Mismatch
    if (db_lat is None or db_lon is None) != (exif_lat is None or exif_lon is None):
        return True
    # Both are set -> Check difference
    if abs(db_lat - exif_lat) > 0.0001 or abs(db_lon - exif_lon) > 0.0001:
        return True
    return False

def main():
    parser = argparse.ArgumentParser(description="Detect metadata mismatches in Apple Photos library.")
    parser.add_argument("--dry-run", action="store_true", help="Only scan and report mismatches, do not tag or modify albums.")
    parser.add_argument("--db", type=str, help="Path to a specific Apple Photos library folder (.photoslibrary).")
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

    # Filter photos that have local original files
    photos_to_scan = []
    filepaths_to_query = []
    for photo in photos_all:
        if not photo.path or photo.hidden or photo.intrash:
            continue
        photos_to_scan.append(photo)
        filepaths_to_query.append(os.path.abspath(photo.path))

    print(f"Scanning EXIF data for {len(photos_to_scan)} local photos...")
    # Pre-fetch all original GPS coordinates in a single batch
    original_gps_data = get_all_original_gps(filepaths_to_query)

    mismatches = []
    
    for i, photo in enumerate(photos_to_scan):
        # 1. Compare Date/Time
        # photo.date is the database date (with manual changes)
        # photo.date_original is the original date at import time
        date_mismatch = False
        app_date = photo.date
        exif_date = photo.date_original
        time_delta = 0.0
        
        if app_date and exif_date:
            time_delta = abs((app_date - exif_date).total_seconds())
            if time_delta > 60:  # 1-minute threshold
                date_mismatch = True

        # 2. Compare Location (GPS)
        db_lat = photo.latitude
        db_lon = photo.longitude
        
        # Look up pre-fetched GPS data
        photo_path_abs = os.path.abspath(photo.path)
        exif_lat, exif_lon = original_gps_data.get(photo_path_abs, (None, None))
        
        loc_mismatch = is_location_mismatch(db_lat, db_lon, exif_lat, exif_lon)

        if date_mismatch or loc_mismatch:
            mismatches.append(photo)
            reason = []
            if date_mismatch:
                reason.append(f"Date delta: {time_delta:.0f}s ({app_date} vs {exif_date})")
            if loc_mismatch:
                reason.append(f"Location mismatch: DB({db_lat}, {db_lon}) vs EXIF({exif_lat}, {exif_lon})")
            
            print(f"[{len(mismatches)}] Mismatch: {photo.filename} (UUID: {photo.uuid})")
            print(f"    Reason: {', '.join(reason)}")

        if (i + 1) % 5000 == 0:
            print(f"Scanned {i + 1}/{len(photos_to_scan)} photos...")

    print(f"\nScan complete. Found {len(mismatches)} mismatched photos.")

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
        # photoscript expects Photo objects by UUID
        ps_photos = []
        for p in mismatches:
            try:
                ps_photo = photoscript.Photo(p.uuid)
                ps_photos.append(ps_photo)
            except Exception as ex:
                print(f"Warning: Could not reference photo {p.filename} (UUID: {p.uuid}): {ex}")

        # Add them in chunks to avoid AppleScript timeout/limitations
        chunk_size = 50
        for idx in range(0, len(ps_photos), chunk_size):
            chunk = ps_photos[idx : idx + chunk_size]
            album.add(chunk)
            print(f"Added {idx + len(chunk)}/{len(ps_photos)} photos to album...")

        print(f"Successfully tagged {len(ps_photos)} photos in Photos.app album 'Mismatched_Metadata'.")
    except Exception as e:
        print(f"Error communicating with Photos.app: {e}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()
