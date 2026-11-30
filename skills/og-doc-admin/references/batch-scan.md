# Batch scanning (splitting a scan into documents)

- **What it is:** a scan of many documents is uploaded once and split by ocr-service.
  - Separator sheets always separate.
  - Blank pages separate by mode: `simplex` (a blank page), `duplex` (a blank sheet; blank back
    sides are only removed), `separator` (blank pages are only removed).
  - The parts go into the same folder as „<Titel> – Teil n". The scan goes to the trash, and stays
    restorable there.
- **Who:** anyone who may upload into the folder. In the web UI: the checkbox „Stapelscan in einzelne
  Dokumente trennen" in the upload dialog. It is only offered for PDF/TIFF, and only where untyped
  documents may go (the parts get no type).
- **Commands:**
  - `dms batch-scan separator-sheet -o trennblatt.pdf` saves the sheet to print. It can be copied and
    reused.
  - `dms batch-scan upload <file> --folder <id> --mode duplex` uploads, waits and lists the parts with
    their pages. Add `--no-wait` to return at once.
  - `dms batch-scan status <document-id>` shows the result of an earlier split.
- **When a split looks wrong:**
  - **Pages split too often in a duplex scan:** the batch ran as `simplex`; use `duplex`.
  - **Two documents ended up in one part:** a "blank" separating page carried dirt, a hair or a stamp,
    and counts as written. Use separator sheets (`--mode separator` relies on them only).
  - **„Nichts zu trennen":** no separator and no separating blank page was found; the scan stays as
    uploaded.
  - **Repair:** restore the scan from the trash and upload it again with the right mode. Delete wrong
    parts only after asking.
