# Lessons learned

Each of these problems broke a real run of this pipeline on a large library. Each section says
how the code handles it now, and how you'd notice if it happened again.

## Apple Photos

**A "What's New" sheet blocks all scripting.** After a macOS update, Photos may show a
welcome sheet on launch. Every AppleScript call waits behind it with no error and no timeout:
imports, album adds and exports all look hung, with Photos at 0% CPU. Dismiss the sheet. If
calls still hang, quit Photos and open it again.

**AppleScript `add` drops whole batches silently.** If Photos dislikes one item, the whole
batch returns success and nothing is added. Steps 1, 4 and 5 re-read the album after every
batch and retry missing items one by one.

**Photos' duplicate check fights re-imports.** A baked file has the same pixels as its
original, so Photos either shows a blocking "duplicate" sheet or rejects the batch with
"Unknown error". Step 4 imports with the duplicate check off and does its own de-duplication
by original filename and size. Filenames are compared after Unicode normalization, because
Photos may hand back NFC where the file on disk is NFD.

**Photos won't import its own 3GP clips** (H.263/AMR). Step 2b converts them to `.mov`.

**A video's time zone comes from `Keys:CreationDate`.** `QuickTime:CreateDate` is UTC only.
Without the Keys tag, Photos shows the video in the Mac's current time zone.

**Stale XMP dates outrank EXIF.** If a file carries an old `XMP:DateTimeOriginal`, Photos
uses it over the freshly baked EXIF date. Step 2 deletes those tags; Step 3 checks they're gone.

**Edited photos.** The copy is the rendered edit (crop, filter, trim). The untouched
original exists only in the library and the backup, and Step 7 checks that it is backed up.

**Library-only data** (albums, favorites, keywords, titles, captions) isn't in the file.
Step 5 copies it. Named faces can't be assigned by script; Photos re-recognizes known people.

**Deleting is a two-key action.** Delete removes a photo from the album only; ⌘⌫ moves it to
Recently Deleted. Recently Deleted keeps items for 30 days and syncs through iCloud, so
deleting on one device deletes everywhere.

## osxphotos and photoscript

**osxphotos must match the macOS version.** An old osxphotos on a newer macOS fails with
`no such table ...`. Upgrade it (and photoscript, whose pin must be compatible).

**Deleted albums still match.** `PhotosDB.photos(albums=[name])` also returns members of
albums you already deleted. Use `PhotosDB.album_info` when you need *live* albums (Step 8). It's
useful the other way in Step 9, which reads membership after the cleanup.

**`exiftool_flags` are split on whitespace.** A value like `"2009:01:01 12:00:00-04:00"` passed
through osxphotos' `exiftool_flags` becomes two arguments. Write such tags with a direct
`exiftool` call.

**`--download-missing` may fetch only the edit.** For an edited photo stored only in iCloud,
osxphotos sometimes brings back the edited rendering but not the original. Step 6 asks Photos
for those originals directly (`photoscript.Photo(uuid).export(original=True)`).

## Pipeline design

**Pipeline albums must never be carried over.** Copying "is in the delete album" from an
original to its copy stages the copy for deletion too. Step 5 excludes every pipeline album
and `photoscript_*` temp album, and Step 8 refuses to proceed if a keeper is staged.

**Re-generated files leave superseded copies.** Re-running 2b + Step 4 for a few items imports
new copies; the old ones stay in the Fixed album. Step 8 finds copies that no longer pair with an
original and puts them in the discard album.

**One folder per photo.** Libraries contain many unrelated files with the same name
(`IMG_0001.JPG` from several cameras). Exporting into `export_temp/<uuid>/` keeps them apart and
makes pairing originals with copies exact (filename and size inside that folder).

## Video re-encoding

**Variable frame rate.** Phone 3GP clips have irregular frame timing. By default ffmpeg's
MOV muxer forces a guessed constant rate, which drops and shifts frames, and the audio drifts
by up to a second. Step 2b uses `-fps_mode passthrough -enc_time_base:v demux` to keep every
frame at its original time.

**How to tell.** Comparing frame counts alone isn't enough, so Step 7 also computes SSIM with
frames matched by timestamp. A broken re-encode scores around 0.5; a good one scores 0.98
or more. Step 7 also checks that the gap between audio start and video start stays the same.

**MPEG-1 start offsets.** MPEG program streams often start at a non-zero time. After remuxing,
both audio and video start at 0 together, so sync is kept, and one extra frame may appear.
Step 7 allows a frame count difference of 1.
