import { z } from 'zod';

// Mirrors the BookSummary wire shape from GET /api/books (snake_case).
export const bookSummarySchema = z.object({
	id: z.string().uuid(),
	title: z.string(),
	author: z.string(),
	recipe_count: z.number().int().nonnegative(),
	// How far through the book the reader is, 0 to 1; null for one never opened.
	progress: z.number().min(0).max(1).nullable(),
	has_cover: z.boolean(),
	pubdate: z.string().nullable(),
	keywords: z.array(z.string())
});

export const booksResponseSchema = z.array(bookSummarySchema);

export type BookSummary = z.infer<typeof bookSummarySchema>;

/** Fetch and validate the books library. `fetchFn` is injectable for SSR/tests. */
export async function fetchBooks(fetchFn: typeof fetch = fetch): Promise<BookSummary[]> {
	const res = await fetchFn('/api/books');
	if (!res.ok) throw new Error(`GET /api/books → ${res.status}`);
	return booksResponseSchema.parse(await res.json());
}

// Mirrors the BookFilter wire shape from GET /api/books/filters (snake_case): the
// minimal id/title/author the recipes-search controls need, with no recipe-count
// aggregation behind it.
export const bookFilterSchema = z.object({
	id: z.string().uuid(),
	title: z.string(),
	author: z.string()
});

export const bookFiltersResponseSchema = z.array(bookFilterSchema);

export type BookFilter = z.infer<typeof bookFilterSchema>;

/** Fetch the lightweight book list for the recipes-search filter controls (id,
 *  title, author only). `fetchFn` is injectable for SSR/tests. */
export async function fetchBookFilters(fetchFn: typeof fetch = fetch): Promise<BookFilter[]> {
	const res = await fetchFn('/api/books/filters');
	if (!res.ok) throw new Error(`GET /api/books/filters → ${res.status}`);
	return bookFiltersResponseSchema.parse(await res.json());
}

// Mirrors the RecipeRow / BookDetail wire shapes from GET /api/books/{id} (snake_case).
export const recipeRowSchema = z.object({
	id: z.string().uuid(),
	name: z.string(),
	alternate_name: z.string().nullable(),
	summary: z.string().nullable(),
	keywords: z.array(z.string())
});

// How far through a book the reader is, and which way they were reading it. Progress is
// measured in recipes either way, so the two modes share one position; `location` is the
// EPUB reader's own page, so returning to the pages lands where they were left.
export const readingModeSchema = z.enum(['book', 'recipes']);

export const recipeRefSchema = z.object({ id: z.string().uuid(), name: z.string() });

export const readingStateSchema = z.object({
	mode: readingModeSchema,
	fraction: z.number().min(0).max(1),
	anchor: recipeRefSchema.nullable(),
	location: z.string().nullable(),
	finished: z.boolean()
});

export type ReadingMode = z.infer<typeof readingModeSchema>;
export type ReadingState = z.infer<typeof readingStateSchema>;

export const bookDetailSchema = z.object({
	id: z.string().uuid(),
	title: z.string(),
	author: z.string(),
	isbn: z.string().nullable(),
	pubdate: z.string().nullable(),
	description: z.string(),
	recipe_count: z.number().int().nonnegative(),
	has_cover: z.boolean(),
	has_epub: z.boolean(),
	has_pdf: z.boolean(),
	added: z.string().nullable(),
	keywords: z.array(z.string()),
	recipes: z.array(recipeRowSchema),
	queued: z.boolean(),
	reading: readingStateSchema.nullable(),
	// Where reading the recipes picks up: the furthest reached, or the book's first.
	resume_recipe: recipeRefSchema.nullable()
});

export type BookDetailResponse = z.infer<typeof bookDetailSchema>;

/** Fetch and validate a single book's detail. `fetchFn` is injectable for SSR/tests. */
export async function fetchBookDetail(
	id: string,
	fetchFn: typeof fetch = fetch
): Promise<BookDetailResponse> {
	const res = await fetchFn(`/api/books/${id}`);
	if (!res.ok) throw new Error(`GET /api/books/${id} → ${res.status}`);
	return bookDetailSchema.parse(await res.json());
}

/** A reader reporting where it has got to: the recipe reached, and (from the EPUB
 *  reader) the page it is on. */
export type ReadingReport = {
	mode: ReadingMode;
	recipe_id?: string | null;
	location?: string | null;
};

/** Record where a reader has got to — this is what puts a book in progress, and moves
 *  its shared position. `keepalive` so the last report survives the page being closed. */
export async function reportReading(
	id: string,
	report: ReadingReport,
	fetchFn: typeof fetch = fetch
): Promise<void> {
	const res = await fetchFn(`/api/books/${id}/reading`, {
		method: 'PUT',
		headers: { 'content-type': 'application/json' },
		body: JSON.stringify(report),
		keepalive: true
	});
	if (!res.ok) throw new Error(`PUT /api/books/${id}/reading → ${res.status}`);
}

// Mirrors BookReadState from POST/DELETE /api/books/{id}/seen (snake_case): the book's
// reading after a bulk change, taken from the server rather than guessed.
export const bookReadStateSchema = z.object({
	recipe_count: z.number().int().nonnegative(),
	reading: readingStateSchema.nullable()
});

export type BookReadState = z.infer<typeof bookReadStateSchema>;

/** Declare the book read: it finishes, whichever way it was being read. */
export async function markBookRead(
	id: string,
	fetchFn: typeof fetch = fetch
): Promise<BookReadState> {
	const res = await fetchFn(`/api/books/${id}/seen`, { method: 'POST' });
	if (!res.ok) throw new Error(`POST /api/books/${id}/seen → ${res.status}`);
	return bookReadStateSchema.parse(await res.json());
}

/** Forget the reader's progress through a book, returning it to unstarted. */
export async function resetBookProgress(
	id: string,
	fetchFn: typeof fetch = fetch
): Promise<BookReadState> {
	const res = await fetchFn(`/api/books/${id}/seen`, { method: 'DELETE' });
	if (!res.ok) throw new Error(`DELETE /api/books/${id}/seen → ${res.status}`);
	return bookReadStateSchema.parse(await res.json());
}

/** Delete a book from Cookmarks. Deletion always records the book's Calibre id in
 *  the exclusion list, so a later import cannot restore it. */
export async function deleteBook(
	id: string,
	fetchFn: typeof fetch = fetch
): Promise<void> {
	const res = await fetchFn(`/api/books/${id}`, { method: 'DELETE' });
	if (!res.ok) throw new Error(`DELETE /api/books/${id} → ${res.status}`);
}

// The admin metadata edit (PATCH /api/books/{id}): every field optional, only
// provided fields change. Mirrors BookUpdate (snake_case); the response is the
// canonical BookDetail.
export interface BookMetadataUpdate {
	title?: string;
	author?: string;
	isbn?: string | null;
	pubdate?: string | null;
	description?: string | null;
	keywords?: string[];
}

/** Edit a book's metadata (admin only) and return the canonical detail. `fetchFn`
 *  is injectable for SSR/tests. */
export async function updateBook(
	id: string,
	update: BookMetadataUpdate,
	fetchFn: typeof fetch = fetch
): Promise<BookDetailResponse> {
	const res = await fetchFn(`/api/books/${id}`, {
		method: 'PATCH',
		headers: { 'content-type': 'application/json' },
		body: JSON.stringify(update)
	});
	if (!res.ok) {
		let detail = '';
		try {
			const body = await res.json();
			const raw = body?.detail;
			// FastAPI validation failures arrive as an array of {msg, ...} — surface
			// the first message rather than serialised JSON.
			detail =
				typeof raw === 'string'
					? raw
					: Array.isArray(raw) && typeof raw[0]?.msg === 'string'
						? raw[0].msg
						: '';
		} catch {
			detail = '';
		}
		throw new Error(detail || `PATCH /api/books/${id} → ${res.status}`);
	}
	return bookDetailSchema.parse(await res.json());
}

/** URL of a book's own file — EPUB or PDF, whichever the library holds (served by
 *  GET /api/books/{id}/file). */
export const bookFileUrl = (id: string): string => `/api/books/${id}/file`;

// Mirrors RecipeIndexEntry from GET /api/books/{id}/recipe-index (snake_case): every recipe in
// the book (id · name · favourite state), used by the in-book reader to match headings to recipes.
export const recipeIndexEntrySchema = z.object({
	id: z.string().uuid(),
	name: z.string(),
	is_favourite: z.boolean(),
	// Where the recipe was last found in the book's pages, so a targeted open skips
	// the scan; null when never resolved, or resolved to nothing.
	epub_cfi: z.string().nullable()
});

export const recipeIndexResponseSchema = z.array(recipeIndexEntrySchema);

export type RecipeIndexEntry = z.infer<typeof recipeIndexEntrySchema>;

/** Fetch every recipe (id · name · favourite) for a book, in book order. */
export async function fetchRecipeIndex(
	bookId: string,
	fetchFn: typeof fetch = fetch
): Promise<RecipeIndexEntry[]> {
	const res = await fetchFn(`/api/books/${bookId}/recipe-index`);
	if (!res.ok) throw new Error(`GET /api/books/${bookId}/recipe-index → ${res.status}`);
	return recipeIndexResponseSchema.parse(await res.json());
}
