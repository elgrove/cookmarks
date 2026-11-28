# Cookmarks Android

Native Kotlin + Jetpack Compose companion app: browse books, recipes and lists, favourite
and organise recipes, and read original EPUB/PDF books or extracted recipes with progress
synced to the desktop SPA. Talks to the same API as the SPA, hardcoded to the Tailscale address
`http://100.76.187.39:8789` (override per build with `-PcookmarksBaseUrl=...`).

## Requirements

- JDK 17
- Android SDK at the path in `local.properties` (`sdk.dir=/opt/android-sdk` on `main`),
  with platform + build-tools 36.

## Build

```bash
cd android
./gradlew :app:assembleDebug          # debug APK
./gradlew :app:testDebugUnitTest      # JVM tests (contract pins + logic)
./gradlew :app:assembleRelease        # signed release APK (needs keystore config below)
```

APKs land in `app/build/outputs/apk/{debug,release}/`.

## Release signing

The release build signs with a locally generated keystore, configured in
`local.properties` (gitignored) or the matching environment variables:

```properties
cookmarks.keystore=/home/aaron/.android/cookmarks-release.keystore
cookmarks.keystore.password=...
cookmarks.key.alias=cookmarks
cookmarks.key.password=...
```

Env fallbacks: `COOKMARKS_KEYSTORE`, `COOKMARKS_KEYSTORE_PASSWORD`, `COOKMARKS_KEY_ALIAS`,
`COOKMARKS_KEY_PASSWORD`. Generate the keystore once with:

```bash
keytool -genkeypair -keystore ~/.android/cookmarks-release.keystore -alias cookmarks \
  -keyalg RSA -keysize 2048 -validity 10000
```

With no keystore configured, `assembleRelease` produces an unsigned APK. Keep the same
keystore forever — the phone refuses to update an app whose signature changed.

## Publish to the phone

```bash
./gradlew :app:assembleRelease
```

Then publish `app/build/outputs/apk/release/app-release.apk` with the `publish-to-apkbin`
skill and install it on the Pixel from the download server.

## Emulator verification

The pattern that works on `main` (AVD `cookmarks`, Android 36 image):

```bash
sqlite3 ~/docker/cookmarks/data/db.sqlite3 ".backup '/tmp/cm.sqlite3'"   # prod DB copy
COOKMARKS_DB_PATH=/tmp/cm.sqlite3 uv run uvicorn app.main:app --port 9788  # from backend/
./gradlew :app:assembleDebug -PcookmarksBaseUrl=http://10.0.2.2:9788
emulator -avd cookmarks -no-window &
adb install app/build/outputs/apk/debug/app-debug.apk
adb exec-out screencap -p > screen.png
```

Cleartext HTTP is scoped by `res/xml/network_security_config.xml` to the Tailscale address
and the emulator host alias (`10.0.2.2`); a different `cookmarksBaseUrl` host needs adding
there too.

## Reading and downloads

The original-book reader bundles the desktop Foliate/PDF.js engine. Swipe pages for
both formats; tap to show or hide controls. Landscape uses two pages by default,
with a one-page setting. PDFs fit the viewport without pinch zoom. EPUB recipe
headings have favourite and list actions. Reader functions follow the desktop UI;
there are no manual bookmarks, highlights, notes or in-book search.

Open Downloads from the icon beside the Settings cog in Books. Download books
manually from their detail page, or let the app download the reading queue.
Settings includes automatic queue downloading (on by default) and connection choice
(Wi-Fi, mobile data, or both; Wi-Fi is the default). Queue removal and marking read
do not delete downloaded copies. Remove them explicitly through Downloads.

Downloads include the original file, extracted recipes, covers and recipe images.
Room stores account-specific metadata and pending changes; book files and images
use persistent app storage. Completed downloads remain available after a restart
without a connection. WorkManager syncs explicit list memberships, queue changes,
reading progress and read/reset actions when the server is reachable. Sync uses the
existing API and does not require a production server deployment. The original
reader and recipe viewer share the desktop recipe anchor and compatible locations;
PDFs preserve page locations without guessing recipe positions from page percentages.

Run `:app:testDebugUnitTest :app:lintDebug` for storage, sync, transport and contract
checks. The shared recipe matcher and mobile page gesture tests run in frontend
vitest. Visual verification on a device is separate from these checks.

The packaged engine also has a functional check with small EPUB/PDF fixtures, including
page turns, saved positions and EPUB recipe actions. It needs Chrome/Chromium and Python
`websockets`: `uv run --with websockets python scripts/check_reader.py app/build/outputs/apk/debug/app-debug.apk`
from `android/`. It does not take screenshots or assert layout.
