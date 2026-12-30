#!/usr/bin/env bash
#
# Build (or reset) the dev Calibre library — a three-book copy of the real one.
#
# Dev must never write to the prod library, but ingest experiments need a library
# that can be written to and thrown away. This clones the eval books out of the
# prod library and prunes the rest from the database, so `calibre_id`s and paths survive
# exactly and backend/evals/eval.toml still resolves its EPUBs.
#
#   scripts/dev_library.sh [--source PATH] [--dest PATH]
#
# Re-run it any time to reset the dev library to those three books.
#
# The books are hardlinks, so the clone costs seconds and almost no disk. metadata.db and
# .calnotes are real copies: Calibre writes to them, and a shared inode would reach back
# into the prod library.
set -euo pipefail

SOURCE=${COOKMARKS_PROD_LIBRARY:-/home/aaron/docker/cookmarks/library}
# .scratch/ of the main checkout, whichever worktree this runs from: all worktrees share
# one library, and removing a worktree leaves it alone. It must not be mirrored by file
# sync, so a synced checkout needs .scratch in its sync ignore list.
GIT_DIR_COMMON=$(git -C "$(dirname "${BASH_SOURCE[0]}")" rev-parse --path-format=absolute --git-common-dir)
DEST=${COOKMARKS_DEV_LIBRARY:-$(dirname "$GIT_DIR_COMMON")/.scratch/dev-library}
KEEP_IDS=${COOKMARKS_DEV_LIBRARY_IDS:-"751 502 227"}   # craveable · curry-guy · nothing-fancy

while [ $# -gt 0 ]; do
	case "$1" in
		--source) SOURCE=$2; shift 2 ;;
		--dest) DEST=$2; shift 2 ;;
		*) echo "unknown argument: $1" >&2; exit 2 ;;
	esac
done

command -v calibredb >/dev/null || {
	echo "calibredb not found — install Calibre (see CLAUDE.md)" >&2
	exit 1
}
[ -f "$SOURCE/metadata.db" ] || { echo "no Calibre library at $SOURCE" >&2; exit 1; }

echo "Cloning ${KEEP_IDS// /, } from $SOURCE -> $DEST"
rm -rf "$DEST"
mkdir -p "$DEST"
cp "$SOURCE/metadata.db" "$DEST/metadata.db"
for extra in metadata_db_prefs_backup.json .calnotes; do
	[ ! -e "$SOURCE/$extra" ] || cp -a "$SOURCE/$extra" "$DEST/$extra"
done
sqlite3 -readonly "$SOURCE/metadata.db" "SELECT path FROM books WHERE id IN (${KEEP_IDS// /,});" |
	while read -r book; do
		mkdir -p "$DEST/$book"
		# Linux refuses hardlinks to another user's files, and root owns the books that the
		# container added. Copy such a book instead.
		cp -al "$SOURCE/$book/." "$DEST/$book/" 2>/dev/null ||
			cp -a --remove-destination "$SOURCE/$book/." "$DEST/$book/"
	done

# Calibre's search takes no comma list of ids, and a bad query exits non-zero — which
# once made this prune a silent no-op. Build the disjunction, and let a failure stop us.
keep_query=""
for id in $KEEP_IDS; do
	keep_query="${keep_query:+$keep_query or }id:$id"
done

errors=$(mktemp)
if ! victims=$(calibredb search --with-library "$DEST" "not ($keep_query)" 2>"$errors"); then
	grep -q 'No books matching' "$errors" || { cat "$errors" >&2; rm -f "$errors"; exit 1; }
	victims=""
fi
rm -f "$errors"

if [ -n "$victims" ]; then
	echo "$victims" | tr ',' '\n' | xargs -n 50 | tr ' ' ',' | while read -r chunk; do
		calibredb remove --permanent --with-library "$DEST" "$chunk" >/dev/null
	done
fi

left=$(sqlite3 -readonly "$DEST/metadata.db" 'SELECT count(*) FROM books;')
wanted=$(echo "$KEEP_IDS" | wc -w)
if [ "$left" -ne "$wanted" ]; then
	echo "prune failed: $left book(s) left, expected $wanted" >&2
	exit 1
fi

echo "Dev library ready: $left book(s) at $DEST"
echo "Point dev at it:  COOKMARKS_CALIBRE_LIBRARY_PATH=$DEST  (backend/.env)"
