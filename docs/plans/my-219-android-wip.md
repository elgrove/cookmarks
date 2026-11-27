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
- The original book and extracted recipes advance one linked book progress value,
  as on desktop.

## Remaining work

This build is for design iteration. It does not complete the 46-screen design or the ticket.

- Full EPUB/PDF reading, contents and reading settings are not implemented.
  The book action is labelled Read recipes or Continue recipes to show what it opens.
- Choose the reader engine, download storage and sync conflict rules. Define progress
  for books without extracted recipes and the mapping between PDF pages and recipes.
- Home currently opens book details. Direct resume must respect the chosen reading mode.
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

## Next planning step

Review this APK, settle the reader and offline decisions, then complete the implementation
plan on MY-219. Keep the ticket in Backlog until the full plan is agreed.
