// Shared with the bundled Android reader.
import type { RecipeIndexEntry } from '$lib/api/books';
import * as core from './match-core.js';
export type RecipeMatch = { id: string; name: string; isFavourite: boolean };
export type RecipeNameIndex = Map<string, RecipeMatch>;
export const normaliseTitle: (raw: string) => string = core.normaliseTitle;
export const buildRecipeIndex: (recipes: RecipeIndexEntry[]) => RecipeNameIndex = core.buildRecipeIndex;
export const matchHeading: (heading: string, index: RecipeNameIndex) => RecipeMatch | null = core.matchHeading;
