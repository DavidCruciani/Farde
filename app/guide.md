![Sunrise over a mountain lake](/static/summit.svg)

Welcome to **Farde**, a shared library for your team and a private notebook for you. This guide belongs to you. Try editing it, or start a fresh page with **New document**.

## Create a document

Give your page a short, descriptive title. Write directly in the editor or use the file icon to bring in an existing `.md` file. Choose **Split** to see how your writing will look as you type.

> Press **Ctrl + S** or **⌘ + S** to save. A new document is private until you choose to share it.

## Write in Markdown

The toolbar inserts Markdown around your selection. You can also type the formatting yourself. Here are a few patterns worth remembering.

| To add | Type |
| --- | --- |
| A section | `## Preparing the release` |
| A subsection | `### Final checks` |
| Bold text | `**Important**` |
| A task | `- [ ] Review the draft` |
| A link | `[Open the library](/)` |

### Link to another page

Open a document and choose **Copy link**. Back in the editor, select some text, click the link icon and replace the example address with the link you copied. The reader needs permission to open that page.

### Add an image

Paste a screenshot, drop an image into the editor or use the image icon. Replace the filename between the square brackets with a short description for people using a screen reader.

To add photos from your phone, connect it to the same trusted local network as the Farde server. Select **Photo from phone** in the toolbar and scan the QR code. Tap **Take a photo** or **Choose from library** to select up to 20 photos. Review the thumbnails, remove any unwanted photos and send the selection. Farde inserts them at the cursor in the order shown. The code accepts one batch for five minutes over unencrypted local HTTP.

Farde accepts still PNG, JPEG and WebP files up to 8 MB and 20 megapixels. Uploaded images follow the document’s privacy settings. When you remove the last copy of a saved image from a note and save, you have 30 days to recover it in **History**. Restore a version containing the image before it expires to keep it. After that, a placeholder appears when you preview or restore that version.

## Organize your library

Use a slash in the category field to create a path like `Work / Runbooks` or `Personal / Travel`. Selecting **Work** in the sidebar includes everything in its subcategories.

Tags connect pages across categories. Type a tag and press **Enter** to add it. Click a tag in the sidebar to see the matching documents.

## Find a document

Press **Ctrl + K** or **⌘ + K**, type a word or phrase and press **Enter**. Search checks both titles and Markdown. Use the menu beside the search field to narrow results to one or the other.

Star a page to keep it in **Starred**. Within a long page, use **On this page** to jump to a heading. On a smaller screen, open the outline from the list icon at the top.

## Share and lock pages

- **Private** keeps the page and its uploads visible only to you.
- **Shared** lets all signed-in members read and edit the page.
- **Read-only** stops edits until you unlock the page, including your own edits.

As the owner, you can lock a page from its options menu. Only you can change access, unlock it or delete it.

### Invite a colleague

Administrators can open their account menu and choose **Manage members**. Create a link for a colleague’s email address and send it to them privately. They can use the link once within 48 hours.

## Review earlier versions

Choose **History** in the top bar or **Version history** in the document menu. Pick a version and use **Compare with** to see how the text, tags and other details changed. Choose **Preview** to read that version.

**Restore version** saves a new copy while keeping the current sharing settings. You can restore the version you just replaced if you change your mind. When a document is shared, other members can see only the versions saved as shared.

## Import and export Markdown

In the library, choose **Import**. Add Markdown files or paste a HedgeDoc link and select **Load note**. Check the preview and titles, then choose a category and tags for the batch. Importing creates a new private document for each item.

If a HedgeDoc note requires sign-in, download its Markdown while signed in and import that file. Images hosted elsewhere need to be uploaded separately.

For several documents, choose **Export** in the library. Select the pages and click **Download ZIP**. Keep **Include uploaded images** checked to read the pages and their images offline.

## Keep a copy

Open the document menu and choose **Download Markdown** to save the source. The downloaded file links to images in Farde. Back up the entire workspace instance directory, including the database and the `images/` and `image-history/` folders, to keep those images.
