# MY-219 Android WIP

## Build and installation

Branch: `my-219-android-mockups`. The Android debug build is called **Cookmarks WIP**.
Its application ID is `com.cookmarks.app.wip`. The release application ID remains
`com.cookmarks.app`. Both apps can be installed on one device. Each has its own
session and cache. Both use the configured server, so account changes are shared.

Build: `ANDROID_HOME=/opt/android-sdk ./android/gradlew -p android :app:assembleDebug :app:testDebugUnitTest`.

## Available for review

- Home, Books and Recipes are the three main tabs.
- Home uses `/api/home` for unfinished books, Book of the day, the queue and recently
  viewed recipes. Book rows open the book details.
- Books has grid/list views and an in-progress filter. The grid adapts to the available
  width with up to four columns and a minimum book width of 160 dp. List view has one column.
- Recipe lists are reached from Recipes. The reading queue is reached from Books and Home.
- Recipe search explains AI search above its controls. Both search modes show keyword
  controls. AI keyword selection filters the bounded semantic result set locally.
- Books and search do not offer the random deck. Home opens the existing random deck.
- Deck swipe distance is capped at 72 dp, independent of tablet width.
- Book controls sit beside the extracted-recipe action. Recipe index numbers are removed.
- Recipe content has fewer divider lines. Yield text and actions have separate rows.
- Original EPUB/PDF reading, reading-mode choice, offline downloads and persistent sync
  are available. Books has a Downloads icon beside Settings; Home uses the same cog.

## Reader requirements

- The desktop web UI is the reference for reader functions. Keep automatic resume;
  manual bookmarks, highlights, notes and in-book search are outside the desktop feature set.
- Offer a choice between the original EPUB/PDF book and its extracted recipes.
- Both formats use swipe page turns. Landscape defaults to two pages, with a setting
  to choose one page. PDF pages fit the screen; pinch zoom is out of scope.
- Hide reader controls while reading. A tap shows or hides the toolbar, with contents,
  text size, theme and progress.
- Add favourite and list actions beside recognised recipe headings in EPUBs.
- Offline downloads and sync are the exception to desktop feature parity. Download
  the original book, extracted recipes and images for use on planes and the Underground.
  Downloaded content opens without a server connection, including after an app restart.
  Favourites, list changes and reading progress are saved locally and sync when connected.
  App restarts and interrupted connections must not lose pending changes.
- Support manual book downloads and automatic downloads for books in the reading queue.
  Automatic queue downloads have a device setting, enabled by default. Manual downloads
  remain available when automatic queue downloads are disabled.
- Download connection settings offer Wi-Fi only, mobile data only, or both, with
  Wi-Fi only as the default.
- Keep downloaded books until they are manually removed, including after they leave
  the reading queue or are marked as read.
- Open download management from a Downloads icon immediately to the left of the
  Settings icon in the Books page header. Give the icon the accessible label Downloads.
- Use the same Settings cog and accessible label on every settings entry, including
  Home. Replace the Home Account text action with the cog. Keep account and download
  settings reachable through the same settings destination.
- The original book and extracted recipes advance one linked book progress value,
  as on desktop.

## Implementation architecture

- Keep one Android app for phones and tablets. Continue in the WIP branch and package
  while this interface is under review; do not create a separate tablet build.
- Bundle the desktop Foliate/PDF.js reader engine inside an Android WebView. Share the
  recipe matching and EPUB location logic with desktop. Keep navigation, download
  management and settings in the native Android interface. Opening downloaded books
  must not depend on loading the web app or reader assets from the server.
- Give the native WebView a full-screen layout and an explicit HTML page height.
  Read EPUB and PDF source files in 256 KiB blocks from local storage or HTTP ranges,
  with a 2 MiB source cache. Do not copy a whole EPUB into a WebView Blob. Use local
  chunk URLs so WebView does not apply a range offset twice. Check that a page loaded
  and fall back to the first readable page when a saved position is invalid.
- Supply the JavaScript encoding and collection helpers required by PDF.js on Android.
  Apply the same compatibility code to its main module and worker in the generated
  Android assets. Keep the shared desktop vendor files unchanged.
- Put Favourite and List actions in a compact row below matched recipe titles. Use
  small outlined icons, mono labels, 30 px button faces and 44 px touch targets.
  Keep the original heading siblings in place so shared EPUB locations stay stable.
- Use a Room database for account-specific metadata, recipes, lists, download status
  and pending changes. Store downloaded book files and images in persistent app storage,
  outside the temporary cache. Keep offline content separate between accounts.
- Read available content from local storage immediately. Save offline actions and
  their pending sync records in one local transaction. Use WorkManager for downloads
  and sync that survive process termination. Retry when the server becomes reachable;
  internet access alone does not prove a Tailscale connection to the server.
- Apply the selected Wi-Fi/mobile/both download policy to the actual device connection,
  including when Tailscale is active. Sync queue membership before scheduling new
  automatic downloads, including queue additions made on desktop.
- Download the original file, recipe data and images as one managed book download.
  Mark it ready only when all required content is stored. Show progress, cancellation,
  retry and manual removal. Preserve completed downloads across queue and read-state changes.
- Sync explicit favourite and list membership states with operation IDs, rather than
  replaying toggle requests. Server retries must not apply an action twice. Add shared
  API support where required without changing existing desktop controls.
- Preserve the desktop shared recipe anchor and compatible book locations. Reading
  backwards does not reduce the furthest progress. Prevent delayed offline sync from
  overwriting newer progress or an explicit server-side progress reset. Preserve exact
  PDF page locations; link them to recipes only where a verified mapping exists.
- Keep reader controls limited to desktop functions, with the agreed mobile layout,
  gestures and offline support. Do not introduce manual bookmarks or in-book search.

## Verification for the reader and downloads

- Open downloaded EPUBs, PDFs and extracted recipes after restarting in flight mode.
- Check offline favourites, list changes and linked reading progress, then reconnect
  and confirm the same state on desktop. Repeat sync to check duplicate protection.
- Check interrupted downloads, failed sync, account changes, connection settings and
  queue downloads with automatic downloading both enabled and disabled.
- Check manual removal and confirm queue removal or marking read retains the download.
- Validate PDF locations and recipe mapping against real library files before relying
  on them for linked progress. Do not infer recipe matches from page percentages.
- Run Android build and unit tests plus backend/contract checks for changed APIs.
  Device visual verification remains a separate explicit request.
- Run `:app:connectedDebugAndroidTest` on an emulator for the native reader screen.
  Check a full-height page area, page movement and recovery from a stale saved position.
  The `android/scripts/check_reader.py` check also opens packaged EPUB and PDF fixtures.

## Remaining work

This build is for design iteration. It does not complete the 46-screen design or the ticket.

- Review the reader, downloads and sync on a device. PDF page locations are preserved;
  recipe links require a verified source mapping, as on desktop.
- Home opens book details, where the reader offers the choice of reading mode.
- Home's deck still uses the current unfiltered endpoint. Add Main/Side/Starter filtering
  on the server and on every refill before treating the Home deck as complete.
- Assistant screens and the sparkle entry are not implemented. Coordinate MY-161/MY-217.
- Advanced filter rules, list rename/delete/bulk actions and full admin parity remain open.
- Consolidate the two pager implementations and preserve paged search context (MY-154).
- Check loading, empty, error, long-title, large-font, dark-theme and keyboard states.
- Verify authenticated screens on a device. A successful build is not visual verification.

## Design rules for all remaining screens

Use one title per screen. Remove eyebrows, decorative section numbers, redundant
breadcrumbs and repeated helper text. Keep useful source context in recipe pagers.
Keep method step numbers. Do not add decorative numbers to ingredients or book lists.
Use one divider where needed and compact spacing between book rows. Keep all touch
targets at least 48 dp. Group actions so they cannot extend beyond the screen width.

Readers must use the full available space. Remove the permanent page toolbar and
saved-position text. PDF pages must fill the available width. Report save failures
without keeping a success message on screen. Keep Remove/Favourite hints on the deck.

These rules replace the corresponding decorative patterns in the local DESIGN.md.
That file is ignored by Git and is absent from fresh worktrees. This tracked document
keeps the Android review rules available to the next implementer.

## Implementation scope

Build the reader, offline downloads, sync and settings/download entry changes described
here. The other remaining work belongs to the broader MY-219 design and is outside this
implementation scope. This plan does not mark the full ticket complete.
