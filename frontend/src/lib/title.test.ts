import { describe, expect, it } from 'vitest';
import { cleanTitle, pageTitle, recipeSubtitle, titleSubtitle } from './title';

describe('pageTitle', () => {
	it('puts the page before the brand', () => {
		expect(pageTitle('Recipes')).toBe('Recipes · Cookmarks');
	});

	it('is bare on the home page', () => {
		expect(pageTitle()).toBe('Cookmarks');
		expect(pageTitle('  ')).toBe('Cookmarks');
	});
});

describe('cleanTitle', () => {
	it('drops the Calibre subtitle', () => {
		expect(cleanTitle('Persiana: Recipes from…')).toBe('Persiana');
		expect(cleanTitle('Persiana')).toBe('Persiana');
	});

});

describe('titleSubtitle', () => {
	it('keeps the subtitle, softening further colons', () => {
		expect(titleSubtitle('A: B: C')).toBe('B — C');
		expect(titleSubtitle('Persiana')).toBe('');
	});
});

describe('recipeSubtitle', () => {
	it('prefers the summary, then the alternate name, then nothing', () => {
		expect(recipeSubtitle('Bulgur pilaf', 'Bulgur with Tomato')).toBe('Bulgur pilaf');
		expect(recipeSubtitle(null, 'Bulgur with Tomato')).toBe('Bulgur with Tomato');
		expect(recipeSubtitle(null, null)).toBe('');
	});

	it('treats blank text as nothing', () => {
		expect(recipeSubtitle('  ', 'Bulgur with Tomato')).toBe('Bulgur with Tomato');
		expect(recipeSubtitle('', ' ')).toBe('');
	});
});
