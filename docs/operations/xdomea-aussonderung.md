# Aussonderung to the archive and Abgaben via xdomea („Aussonderung an das Archiv")

For operators and records managers who connect OG Doc to the competent public archive, and who hand
records over to another authority. Background:
[ADR 0285](../adr/0285-xdomea-completion-aussonderung-abgabe-conformity-scoping.md). Which messages and
versions OG Doc supports is stated in the conformity statement
[`docs/xdomea-conformity.md`](../xdomea-conformity.md), and as JSON at `GET /xdomea/conformity`
(`dms xdomea conformity`).

**Two uses:**
- **Aussonderung** (xdomea 0501–0507): records past their retention are offered to the archive. They
  are deleted only once the archive has decided, and kept items only after it has confirmed the import.
- **Abgabe** (0401–0403): records are handed over to another authority. OG Doc records each Abgabe and
  the recipient's confirmations. Nothing is deleted.

Everything can be done in the admin UI („Compliance → Aussonderung an das Archiv") or with the CLI
(`dms aussonderung …`, `dms abgabe …`).

**Roles:**
- the Aussonderung needs „Löschadministration" (`admin.deletion`), since offering records decides when
  they are deleted;
- the Abgabe export needs archival write rights; the Abgabe list needs `archival.read`.

## 1. What the operator provides

| Item | Where it goes |
|---|---|
| `DMS_AUSSONDERUNG_WORK_DIR` — a persistent directory for every message sent and received | archival-service; compose: volume `archival-aussonderung`. **Back it up**: it holds the evidence of what was offered, evaluated and handed over |
| `DMS_XDOMEA_EXCHANGE_DIR` — optional, a folder shared with the archive (SMB/NFS mount, SFTP drop) | archival-service; compose: volume `xdomea-exchange`. Without it only download/upload is offered |
| The archive's name and short name, and the own authority's name and short name | the configuration; they appear in every message header |
| From the archive: the xdomea version (4.0.0 or 3.1.0) and the procedure (full or simplified) | the configuration |

**The exchange folder** has two subfolders, created by OG Doc:
- `ausgang/`: OG Doc writes its messages here, atomically (written under a temporary name, then renamed).
  The archive picks them up.
- `eingang/`: the archive drops its answers here. OG Doc reads them every archival tick
  (`DMS_ARCHIVAL_POLL_INTERVAL_SECONDS`, default hourly) or on „Austauschordner jetzt lesen".
  - Processed files move to `eingang/verarbeitet/`.
  - Refused files move to `eingang/fehler/`, with a `.fehler.txt` that gives the reason.

File names follow the specification: `<uuid>_<message type>.xml`; a 0503 or 0401 with files is a
`.zip`.

## 2. Setting up the Aussonderung

1. **Object types first.** Types whose records are never offered (e.g. internal circulars) get
   „nicht anbietungspflichtig" (`aussonderung_exempt`) in the type editor. A type can also carry an
   evaluation proposal (A or V) for the archive.
2. **Retention:** what is offered is what is past its retention. Without retention dates nothing becomes
   due.
3. **Configuration** („Archiv und Verfahren", or `dms aussonderung config set FILE`):
   - archive and own authority;
   - version and procedure as agreed with the archive;
   - transport: download/upload, or the exchange folder;
   - optionally a schedule: every N days a run with everything due.
4. **Switching it on changes the retention loops.** From that moment, folders and documents past their
   retention are no longer trashed or deleted by OG Doc. They wait for a run. Switching it off restores
   the old behaviour. Circulation folders are offered instead of being destroyed.

## 3. A run

1. **„Fällig"** (`dms aussonderung due`) lists what would be offered:
   - the topmost due folders, each as an **Akte** with its subfolders (Vorgänge) and documents with all
     their versions;
   - single due documents outside those;
   - circulation folders at their destruction date.
2. **Lauf anlegen** for a selection or everything (`dms aussonderung create [--select folder:<id> …]`).
   - Every object gets a **system hold**: a legal hold „Aussonderung <run>". Nothing can delete it or move it
     to the trash until the run is done.
   - **Full procedure:** the offer (0501) goes out.
   - **Simplified:** the transfer (0503) goes out at once, with every file.
3. **Getting the message to the archive:** with the exchange folder this happens by itself. Otherwise
   download it (run detail, or `dms aussonderung download <message> --out FILE`) and send it the agreed
   way.
4. **The archive's answers** arrive through the exchange folder or are uploaded („Antwort hochladen",
   `dms aussonderung upload FILE`):
   - **0504 / 0507:** receipts;
   - **0502 (evaluation):** per object A (archivwürdig), V (vernichten) or B (noch zu bewerten). OG Doc
     answers with 0505. V objects are deleted at the next step; A objects go out in one 0503; B objects
     stay on hold and are shown;
   - **0506 (import confirmation):** per object, imported with the archive's reference (Archivkennung),
     or not imported with the archive's reason. Imported objects are deleted at the next step; the
     others stay on hold.
5. **The next step** runs every archival tick, or at once with „Nächster Schritt" (`dms aussonderung
   advance <run>`).
6. **Open items:** an object left B or „nicht übernommen" keeps the run open. Clarify it with the
   archive.
   - **Releasing** it lifts the hold („Freigeben", `dms aussonderung release <run> <item>`); it returns
     to the normal retention handling and will be due again.
   - **A new run** can offer it again.
7. **Cancel** is possible until the transfer has gone out; every hold is lifted.

**The deletion register** records each deletion with its trigger and reason:
- `aussonderung_destroyed`: „Vom Archiv … als nicht archivwürdig bewertet";
- `aussonderung_archived`: „An Archiv … übergeben, Archivkennung …", naming the confirming message.

**What is never done:**
- nothing is deleted before the archive's answer;
- nothing kept by the archive is deleted before its import confirmation;
- objects added to an offered folder after the offer make the deletion of that folder refuse, and the
  item shows it, instead of deleting something that was never offered.

## 4. Answers that fit nothing

An answer is refused and kept aside as „nicht zuordenbar" when:
- its process id matches no open run;
- in 4.0.0, its reference (`UUIDUrsprungsnachricht`) matches no message OG Doc sent;
- it arrives out of order, e.g. a 0506 before the transfer.

Such answers have no effect. They are listed on the page and with `dms aussonderung messages --status
unmatched`. The archive should resend the right message.

## 5. Abgabe to another authority

1. **Export** a document or a circulation folder: `dms abgabe export document|case <id> --to "<authority>"
   --out FILE [--version 3.1.0]`, or `POST /xdomea/export/…`.
   - The sender in the message is the own authority from the Aussonderung configuration, or „OG Doc".
   - With the exchange folder as transport, the 0401 also lands in `ausgang/`.
2. **The recipient's receipt and import confirmation** (0403, 0402) are uploaded or come through
   `eingang/` like the archive's answers. They are matched to the Abgabe, which then shows „empfangen",
   „übernommen" or „nicht übernommen" per object (`dms abgabe list`).
3. **Deleting after an Abgabe** stays a deliberate decision of the records manager. OG Doc deletes
   nothing on a 0402.
4. **Receiving an Abgabe** (`POST /xdomea/import`): OG Doc builds its own 0403 and 0402 at once, in the
   sender's version. Download them from the Abgabe list (`dms abgabe download <message> --out FILE`) and
   send them back; with the exchange folder they also land in `ausgang/`.

## 6. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| A file sits in `eingang/fehler/` | Read its `.fehler.txt`: not xdomea, the schema check failed for its version, or not matched. Ask the archive to resend |
| A run stays „angeboten" | The archive hasn't answered, or its answer is in `eingang/fehler/` or listed as not matched. With download/upload: was the answer uploaded? |
| An item shows a deletion error | Usually a document was added to the folder after the offer. Clarify, then release the item or start a new run |
| Nothing is due although retention has expired | The object type is „nicht anbietungspflichtig", the object is pseudonymised at expiry, it is held, or it lies in a teamspace root |
| „Kein Austauschordner eingerichtet" | `DMS_XDOMEA_EXCHANGE_DIR` is not set at archival-service |
| Due folders disappear without a run | The Aussonderung is switched off, so the old retention handling deletes them |

## 7. Test environment (development only)

The compose profile `archive` starts a test archive, `xdomea-archive-sim`, on the shared exchange folder:

```
docker compose --profile archive up -d xdomea-archive-sim
```

**How it answers:**
- it reads `ausgang/` every 5 seconds and answers in the version of the incoming message:
  - 0504 + 0502 to an offer;
  - 0507 + 0506 to a transfer, with Archivkennung `SIM-<n>`;
  - 0403 + 0402 to an Abgabe;
- handled files move to `ausgang/abgeholt/`.

**The rules** are in `infra/xdomea-archive-sim/rules.json`:
- a title starting with `V:` is evaluated V, one starting with `B:` is left B;
- a title starting with `FEHLER:` is reported as not imported;
- everything else is A.

It keeps what it received in the volume `xdomea-archive-sim`. Never run it in a real installation.
