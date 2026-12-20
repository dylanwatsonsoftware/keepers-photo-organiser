# Local photo review

Review downloaded Google Photos ZIPs on your computer and export labels for future
recommendation experiments. The tool runs a local browser page and stores imported
photos, thumbnails and review decisions in `.keepers-review/` at the repository root.
That directory is ignored by Git.

## Start

From the repository root, using Python 3.10 or later on macOS or Linux

```bash
python3 -m venv tools/photo-review/.venv
tools/photo-review/.venv/bin/python -m pip install -r tools/photo-review/requirements.txt
tools/photo-review/.venv/bin/python tools/photo-review/review.py
```

Open the address printed in the terminal. Use `--port 8766` to change the port or
`--data /path/to/folder` to choose a different dataset directory. Stop the server
with Control+C. Restarting with the same data directory restores your decisions.

## Review

1. On [Google Photos](https://photos.google.com/), select a stretch of photos around
   a favourite and use the menu to download it. Repeat for a few events.
2. Drop the ZIPs onto the review page or choose them using the file picker.
   The importer copies supported images and skips byte identical duplicates.
3. Mark the photos you historically favourited. Direct downloads may omit favourite
   status, so these marks are entered manually. Unmarked photos have unknown status.
4. Browse similar groups and select **Compare** on two photos. Choose **Prefer this
   photo** to save your choice. Use **All photos** for manual comparison when capture
   times are missing. A saved choice can be changed by comparing the same pair again.
5. Choose **Export labels** to download a JSON manifest.

The manifest contains photo IDs, original names, capture times where available,
visual hashes, favourite marks, groups and explicit pair choices. Each photo's
`file` is relative to the dataset's `photos/` directory. Keep the dataset directory
with the manifest when using it for training.

Grouping uses EXIF capture times within two minutes and a simple visual hash.
Groups are suggestions and may include unrelated shots or miss similar ones.
Images without capture times remain available for manual comparison. JPEG, PNG,
WebP, TIFF and BMP are supported. HEIC and videos are skipped.

The tool prepares labels for experiments. It does not train a model yet. Keep
the dataset and exported manifest private because they contain personal photos
or information about them.

## Verify

```bash
tools/photo-review/.venv/bin/python -m unittest discover -s tools/photo-review
node --check tools/photo-review/app.js
```
