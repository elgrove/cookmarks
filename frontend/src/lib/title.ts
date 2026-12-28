/** Page first so it survives tab truncation: "Recipes · Cookmarks". */
export function pageTitle(section?: string | null): string {
	const trimmed = section?.trim();
	return trimmed ? `${trimmed} · Cookmarks` : 'Cookmarks';
}

/** Calibre titles pack a subtitle behind a colon (e.g. "Persiana: Recipes from…").
 *  The clean title is the part before the first colon. */
export function cleanTitle(title: string): string {
	const i = title.indexOf(':');
	return i === -1 ? title : title.slice(0, i).trim();
}

/** The remainder after the first colon, with any further colons softened to em-dashes. */
export function titleSubtitle(title: string): string {
	const i = title.indexOf(':');
	return i === -1
		? ''
		: title
				.slice(i + 1)
				.replace(/\s*:\s*/g, ' — ')
				.trim();
}

/** The one line shown under a recipe's title: its summary, else its translated title,
 *  else nothing. Blank text counts as nothing. */
export function recipeSubtitle(
	summary: string | null | undefined,
	alternateName: string | null | undefined
): string {
	return summary?.trim() || alternateName?.trim() || '';
}
