# <img src="app/static/farde.svg" alt="" width="40" height="40" align="middle"> Farde

Farde is a small Flask wiki for private notes and shared documentation.

![Farde’s Markdown reader showing the starter guide, nested categories, tags and a table of contents on the right](docs/farde-reader.png)

Farde adapts the application factory, account blueprint, login model and rate limiter from [P’tit Crolle](https://github.com/DavidCruciani/ptit-crolle). [Vitrine](https://github.com/ecrou-exact/vitrine) renders Markdown in the reader and preview, highlights code and provides the tag editor.

## Run locally

The installed copy already has a virtual environment. From this directory, run `./launch.sh` and open [Farde](http://127.0.0.1:7310/).

For a fresh copy, use Python 3.11 or later with SQLite 3.35.5 or later and JSON support. Development and tests used Python 3.14.

```sh
python3 -m venv env
env/bin/python -m pip install -r requirements.txt
./launch.sh
```

The first start creates the database and a random signing key. Open the app on the host computer to set the administrator name, email and password. First-time setup requires a loopback connection. Complete setup before connecting a reverse proxy or other users. There is no default password. Keep the optional starter guide to try the reader and editor.

Run `./launch.sh -t` for the tests. They use separate temporary databases. Run `./launch.sh -i` to initialize missing tables and exit.

## Documents

- Select **New document**. Write Markdown, drop a .md file into the editor or use **Import Markdown**. Use **Split** or **Preview** to check the result. Save with Ctrl+S or ⌘+S. Unsaved text stays in the open editor. A conflicting save leaves the editor open for copying your work.
- Put a path such as `Work / Runbooks / On call` in **Category**. A parent category includes its descendants. Changing the path moves the document. Categories and tags appear only when they have documents you can see. Tags are case-insensitive.
- Use Ctrl+K or ⌘+K to search across the library. Press Enter to search for a literal phrase, ignoring case. Select title, Markdown content or both. The search field inside a category, tag or collection stays within that selection.
- Use **On this page** to jump to headings. The current section follows the scroll position. On narrow screens the outline opens from the list icon on the top bar. You can bookmark section links.
- Upload, paste or drop a still PNG, JPEG or WebP up to 8 MB and 20 megapixels. The server decodes and re-encodes each image. Images belong to one document. Upload another copy to reuse one elsewhere. If you upload an image and remove it before saving, saving the draft discards that upload. The next upload cleans up abandoned uploads older than 24 hours.
- Vitrine displays raw HTML as text and permits same-origin images. **Download Markdown** saves the source with links to hosted images. It does not embed those images. Imported documents with external image paths need their images uploaded separately.

### Add photos from your phone

1. Connect the phone and the computer running Farde to the same trusted local network. In the editor, place the cursor and click the camera icon (**Photo from phone**).
2. Scan the QR code with your phone and open the link. Keep the editor dialog open. Tap **Take a photo** or **Choose from library** to select up to 20 photos.
3. Review the thumbnails. Tap **×** to remove a photo or **Change selection** to choose again. Tap **Send photo** or **Send 3 photos** for a selection of three.
4. Farde inserts the photos together at the cursor in the order shown, replacing any selected text. Review the result in **Split** or **Preview** and save the document as usual.

The phone needs no account. Each QR code accepts one batch and expires after five minutes. **Cancel** closes the transfer. The phone converts each image to JPEG and limits its longest side to 2560 pixels before sending. If any image fails validation, the entire batch is rejected. The usual upload and document access rules apply.

The wiki can stay on localhost. A separate HTTP listener opens on a temporary port on the server’s private IPv4 address and accepts requests only from that subnet. It serves the camera page and accepts the upload without exposing the wiki. The transfer is unencrypted, even if the main site uses HTTPS. Only use it on a trusted network and keep the code private.

If scanning fails, check that the phone can reach the displayed address. A firewall, guest Wi-Fi isolation or a VPN can prevent the connection. On a computer with multiple interfaces, set `FARDE_PHOTO_HOST` to the computer’s Wi-Fi or Ethernet address and restart Farde. For example, use `FARDE_PHOTO_HOST=192.168.1.25 ./launch.sh` if that address belongs to your computer.

## Import Markdown and HedgeDoc notes

Open **Import** in the library. You can combine two sources in one batch.

- **Markdown files** accepts multiple UTF-8 `.md` and `.markdown` files. Choose them or drop them into the box. The file button inside the single-document editor still inserts Markdown at the cursor.
- **HedgeDoc** accepts an editor, published, presentation or download link. Choose **Load note** to preview a copy of the current text. Farde uses the [HedgeDoc Markdown download API](https://docs.hedgedoc.org/dev/api/). It ignores view options and fragments, sends no cookies or credentials and does not follow redirects. If the note requires login, download the Markdown in HedgeDoc and import the file here.

Select an item to preview its Markdown or change its title. Farde suggests the first level-one heading, then falls back to the file name or note ID. Set an optional category and tags for the batch. **Import** creates one new private document with its own history for each item. There is no ongoing sync or overwrite. If a document fails validation, the entire batch stays unsaved.

Each batch supports up to 50 documents and 8 MB of UTF-8 Markdown, subject to the 9 MB encoded request limit. Each document can contain up to one million characters. Image links remain in the Markdown. External images and local image files are not fetched. Upload those images in the editor if needed.

By default, the server can fetch publicly accessible notes over HTTPS on port 443. For a trusted internal HedgeDoc installation, configure its exact origin and restart Farde. For example, run `FARDE_HEDGEDOC_ORIGINS=https://pad.internal.example ./launch.sh`. Include the scheme and any non-default port, without a path. This permits signed-in Farde users to request note downloads from that server. HTTPS certificates must be trusted by the host.

## Export several documents

Open **Export** from the library, a category, a tag or a filtered search. All matching pages are available, including those on other pages of results. Choose individual documents or **Select all**, then **Download ZIP**. Filtering the export list retains earlier selections. Use **Clear** to start over.

The archive contains the latest Markdown for each selected document in category folders. Duplicate file names receive numeric suffixes. **Include uploaded images** adds local image files and rewrites their Markdown links for offline reading. Uncheck it to keep the original Markdown unchanged. The ZIP excludes history, access settings, stars and tag metadata. Back up the full instance directory to preserve those. The export limit is 500 documents and 128 MB before compression.

## Version history

Open **History** on a document, or **Version history** in the document menu. Each saved change lists the editor’s name at the time, the date and time, and which fields changed. Saving identical text and settings does not create another version. Locking or unlocking does.

- Select a version to see its changes against the preceding visible version. For the oldest entry, the comparison defaults to the current version. Use **Compare with** to choose any other visible version. The comparison runs from older to newer.
- Vitrine shows the Markdown side by side or in one column, with changed words and lines highlighted. Changes to the title, category, tags, visibility and lock appear above the Markdown. Choose **Preview** to read the selected version with its images.
- On an unlocked document, any editor can restore a version they can see. Choose **Restore version** on an earlier entry and confirm. This creates a new entry with that title, Markdown, images, category and tags. Current ownership, visibility and lock settings stay in effect. To undo, restore the version that was current before the restore.
- Only the owner can see versions saved privately. Other members can see shared versions only while the document is shared, including shared versions from earlier periods of sharing. Restoring a private draft into a shared document requires the owner’s explicit confirmation.
- The first launch after upgrading records the last saved state of each existing document. Edits from before the upgrade cannot be reconstructed. Snapshots retain the full Markdown until you delete the document. Deleting a document also deletes its history and all attached images.
- When you save a document without the last reference to an image, Farde moves the file to `instance/image-history/` for **30 days**. Later edits do not extend the deadline. Restoring a version that uses the image brings it back to `instance/images/` and cancels expiry. Removing it again starts a new 30 days.
- Farde checks for expired images at startup and on non-static requests. Preview and restore show a placeholder for expired images. The original Markdown remains available in the version comparison. Images already kept only in history on upgrade get 30 days from the upgrade.

## Members and access

Open the account menu at the bottom of the sidebar and select **Manage members**. Enter the member’s email and send the generated invitation link privately. The link can be used once within 48 hours. Generating a new link replaces the previous one. Farde does not send emails. Members set their own passwords. Disabling an account invalidates its sessions.

| Document setting | Who can read | Who can edit |
| --- | --- | --- |
| Private (default) | Owner | Owner |
| Private and read-only | Owner | Nobody until unlocked |
| Shared | Signed-in members | Signed-in members |
| Shared and read-only | Signed-in members | Nobody until unlocked |

Only the document owner can change visibility, lock, unlock or delete. Unlock before deleting. Administrators manage accounts without additional document access in the app. Restrict access to the instance directory and backups separately.

## Storage and deployment

Existing Folio installations keep using `folio.sqlite` and their existing session cookie when the instance directory has no `farde.sqlite`. Leave the database and signing key in place. The original `FOLIO_*` environment variables still work. Each `FARDE_*` setting takes precedence over its old name.

Farde stores uploads in `instance/images/` as `<image-id>.png`, `<image-id>.jpg` or `<image-id>.webp`. The database keeps the image IDs, formats, uploaders and document links. Keep the directory private. Farde checks permissions on each request to `/images/<image-id>`. Never serve the directory directly through a web server.

**Backups** — Stop the app and copy the entire instance directory to protected storage, including the SQLite database, `images/`, `image-history/` and `secret.key`. Image expiry does not affect backup copies. Restore them together while the app is stopped. Keep custom configuration with your deployment.

**Upgrading** — Stop all workers and back up the instance directory first. Run `./launch.sh -i` before restarting. This also runs automatically at startup. Farde copies embedded images to disk and verifies every file before removing the old image data column. Existing URLs and revision links stay the same. If migration stops, the database retains the image data. Resolve any disk space, permission or file conflicts and rerun the command. Matching files can be reused.

| Environment variable | Default | Purpose |
| --- | --- | --- |
| `FARDE_INSTANCE` | Project’s `instance/` | Absolute storage directory |
| `FARDE_HOST` | `127.0.0.1` | Local development server bind address |
| `FARDE_PORT` | `7310` | Local development port |
| `FARDE_PHOTO_HOST` | Auto-detected | Private IPv4 address for temporary phone uploads |
| `FARDE_SECRET_KEY` | Generated file | Optional persistent signing key |
| `FARDE_HTTPS` | Off | Set to `1` for secure cookies and HTTPS invitation URLs |
| `FARDE_HEDGEDOC_ORIGINS` | Empty | Comma-separated trusted HedgeDoc origins for private networks, HTTP or non-standard ports |

The default server is local to this computer. For access from other machines, use a WSGI server behind your HTTPS reverse proxy. After local setup, a single-host example is

```sh
FARDE_HTTPS=1 env/bin/gunicorn --workers 2 --bind 127.0.0.1:7310 'app:create_app()'
```

Forward the public Host and HTTPS scheme from the trusted proxy and allow uploads up to 9 MB per request. Open Farde via the shared host name before generating invitations. A link using 127.0.0.1 only works on this computer. Restrict access to server logs, which may contain search terms and invitation paths. Login throttling runs per worker and connection address.

## Browser assets

The blue folder with the white F in `app/static/farde.svg` is the logo and the SVG favicon. After changing it, regenerate the PNG fallback with `rsvg-convert -w 32 -h 32 app/static/farde.svg -o app/static/favicon-32.png`.

The included static assets work without a CDN or Node at runtime. The bundle contains Vitrine 0.16.4, Lucide icons, IBM Plex Sans, JetBrains Mono and STIX Two Text. Licenses are under `app/static/vendor/`. Run `python3 scripts/vendor.py ../vitrine` to refresh Vitrine, icons and the two Fontsource families from a built local Vitrine checkout with its npm dependencies installed. STIX Two Text is distributed separately with its license.
