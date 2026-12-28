import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import {
	bookDetailSchema,
	bookFiltersResponseSchema,
	bookFilterSchema,
	bookReadStateSchema,
	booksResponseSchema,
	bookSummarySchema,
	recipeIndexEntrySchema,
	recipeIndexResponseSchema
} from './books';
import { homeSchema } from './home';
import { queuedBookSchema, queueStateSchema } from './reading-queue';
import {
	keywordSummarySchema,
	recipeDetailSchema,
	recipeSearchResultsSchema,
	recipeViewStateSchema,
	searchRecipes,
	searchSemantic,
	semanticSearchResultsSchema,
	similarRecipesSchema
} from './recipes';
import {
	bulkListResultSchema,
	listDetailSchema,
	listMembershipSchema,
	listSummarySchema
} from './lists';
import { taskRunSchema, reviewQuestionSchema } from './task-runs';
import { configSchema, aiReadinessSchema } from './config';
import { taskRunAckSchema } from './tasks';
import { authMeSchema, userSchema } from './auth';
import { conversationDetailSchema, conversationsResponseSchema, conversationSummarySchema } from './assistant';

// Frontend half of the API wire contract (see /contract/README.md): the Zod
// schemas must accept the shared example the backend pins itself to, and reject
// a drifted copy — so a one-sided rename fails CI, not just at runtime.
// cwd is the frontend root under both `npm run verify` and CI; the contract dir
// sits one level up at the repo root.
const load = (name: string) =>
	JSON.parse(readFileSync(resolve(process.cwd(), '..', 'contract', name), 'utf8'));

describe('api wire contract', () => {
	it('accepts the books example and the list wrapper', () => {
		const example = load('books.example.json');
		expect(() => bookSummarySchema.parse(example)).not.toThrow();
		expect(() => booksResponseSchema.parse([example])).not.toThrow();
	});

	it('rejects a books example with a drifted field name', () => {
		const example = load('books.example.json');
		const { recipe_count, ...rest } = example;
		const drifted = { ...rest, recipeCount: recipe_count };
		expect(() => bookSummarySchema.parse(drifted)).toThrow();
	});

	it('accepts the book filters example and the list wrapper', () => {
		const example = load('bookfilters.example.json');
		expect(() => bookFilterSchema.parse(example)).not.toThrow();
		expect(() => bookFiltersResponseSchema.parse([example])).not.toThrow();
	});

	it('accepts the book detail example', () => {
		expect(() => bookDetailSchema.parse(load('bookdetail.example.json'))).not.toThrow();
	});

	it('rejects a book detail example with a drifted field name', () => {
		const example = load('bookdetail.example.json');
		const { recipe_count, ...rest } = example;
		const drifted = { ...rest, recipeCount: recipe_count };
		expect(() => bookDetailSchema.parse(drifted)).toThrow();
	});

	it('accepts the book read-state example', () => {
		expect(() => bookReadStateSchema.parse(load('bookreadstate.example.json'))).not.toThrow();
	});

	it('rejects a book read-state example with a drifted field name', () => {
		const example = load('bookreadstate.example.json');
		const { recipe_count, ...rest } = example;
		const drifted = { ...rest, recipeCount: recipe_count };
		expect(() => bookReadStateSchema.parse(drifted)).toThrow();
	});

	it('accepts the recipe-index example and the list wrapper', () => {
		const example = load('recipeindex.example.json');
		expect(() => recipeIndexEntrySchema.parse(example)).not.toThrow();
		expect(() => recipeIndexResponseSchema.parse([example])).not.toThrow();
	});

	it('rejects a recipe-index example with a drifted field name', () => {
		const example = load('recipeindex.example.json');
		const { is_favourite, ...rest } = example;
		const drifted = { ...rest, isFavourite: is_favourite };
		expect(() => recipeIndexEntrySchema.parse(drifted)).toThrow();
	});

	it('rejects a book filters example with a drifted field name', () => {
		const example = load('bookfilters.example.json');
		const { title, ...rest } = example;
		const drifted = { ...rest, bookTitle: title };
		expect(() => bookFilterSchema.parse(drifted)).toThrow();
	});

	it('accepts the home example', () => {
		expect(() => homeSchema.parse(load('home.example.json'))).not.toThrow();
	});

	it('accepts the reading-queue example', () => {
		expect(() => queuedBookSchema.parse(load('readingqueue.example.json'))).not.toThrow();
	});

	it('rejects a reading-queue example with a drifted field name', () => {
		const example = load('readingqueue.example.json');
		const { recipe_count, ...rest } = example;
		const drifted = { ...rest, recipeCount: recipe_count };
		expect(() => queuedBookSchema.parse(drifted)).toThrow();
	});

	it('accepts the queue-state example', () => {
		expect(() => queueStateSchema.parse(load('queuestate.example.json'))).not.toThrow();
	});

	it('accepts the recipe example', () => {
		expect(() => recipeDetailSchema.parse(load('recipe.example.json'))).not.toThrow();
	});

	it('rejects a recipe example with a drifted field name', () => {
		const example = load('recipe.example.json');
		const { has_image, ...rest } = example;
		const drifted = { ...rest, hasImage: has_image };
		expect(() => recipeDetailSchema.parse(drifted)).toThrow();
	});

	it('accepts the recipe-view example', () => {
		expect(() => recipeViewStateSchema.parse(load('recipeview.example.json'))).not.toThrow();
	});

	it('rejects a recipe-view example with a drifted field name', () => {
		const example = load('recipeview.example.json');
		const { view_count, ...rest } = example;
		const drifted = { ...rest, viewCount: view_count };
		expect(() => recipeViewStateSchema.parse(drifted)).toThrow();
	});

	it('accepts the recipes search example', () => {
		expect(() => recipeSearchResultsSchema.parse(load('recipes.example.json'))).not.toThrow();
	});

	it('rejects a recipes example with a drifted field name', () => {
		const example = load('recipes.example.json');
		const { book_title, ...rest } = example.items[0];
		const drifted = { ...example, items: [{ ...rest, bookTitle: book_title }] };
		expect(() => recipeSearchResultsSchema.parse(drifted)).toThrow();
	});

	it('accepts the keywords example', () => {
		expect(() => keywordSummarySchema.parse(load('keywords.example.json'))).not.toThrow();
	});

	it('accepts the similar-recipes example', () => {
		expect(() => similarRecipesSchema.parse(load('similar.example.json'))).not.toThrow();
	});

	it('rejects a similar-recipes example with a drifted field name', () => {
		const example = load('similar.example.json');
		const { book_author, ...rest } = example.items[0];
		const drifted = { ...example, items: [{ ...rest, bookAuthor: book_author }] };
		expect(() => similarRecipesSchema.parse(drifted)).toThrow();
	});

	it('accepts the semantic search example', () => {
		expect(() =>
			semanticSearchResultsSchema.parse(load('semanticsearch.example.json'))
		).not.toThrow();
	});

	it('keeps both subtitle fields on every recipe shape', () => {
		const semantic = semanticSearchResultsSchema.parse(load('semanticsearch.example.json'));
		expect(semantic.items[0].summary).toBe('Black lentil and kidney bean stew');
		const shapes = [
			recipeDetailSchema.parse(load('recipe.example.json')),
			bookDetailSchema.parse(load('bookdetail.example.json')).recipes[0],
			listDetailSchema.parse(load('listdetail.example.json')).recipes[0],
			recipeSearchResultsSchema.parse(load('recipes.example.json')).items[0].other_versions[0],
			similarRecipesSchema.parse(load('similar.example.json')).items[0]
		];
		for (const shape of shapes) {
			expect(shape).toHaveProperty('summary');
			expect(shape).toHaveProperty('alternate_name');
		}
	});

	it('asks both searches to group versions', async () => {
		const urls: string[] = [];
		const respond = (file: string) => async (url: RequestInfo | URL) => {
			urls.push(String(url));
			return new Response(JSON.stringify(load(file)));
		};
		await searchRecipes({ q: 'dal' }, respond('recipes.example.json'));
		await searchSemantic('dal', 30, respond('semanticsearch.example.json'));
		expect(urls.every((url) => url.includes('group_versions=true'))).toBe(true);
	});

	it('rejects a semantic search example with a drifted field name', () => {
		const example = load('semanticsearch.example.json');
		const { distance, ...rest } = example.items[0];
		const drifted = { ...example, items: [{ ...rest, score: distance }] };
		expect(() => semanticSearchResultsSchema.parse(drifted)).toThrow();
	});

	it('accepts the list summary example and the list wrapper', () => {
		const example = load('listsummary.example.json');
		expect(() => listSummarySchema.parse(example)).not.toThrow();
	});

	it('rejects a list summary example with a drifted field name', () => {
		const example = load('listsummary.example.json');
		const { recipe_count, ...rest } = example;
		const drifted = { ...rest, recipeCount: recipe_count };
		expect(() => listSummarySchema.parse(drifted)).toThrow();
	});

	it('accepts the list detail example', () => {
		expect(() => listDetailSchema.parse(load('listdetail.example.json'))).not.toThrow();
	});

	it('accepts the list membership example', () => {
		expect(() => listMembershipSchema.parse(load('listmembership.example.json'))).not.toThrow();
	});

	it('rejects a list membership example with a drifted field name', () => {
		const example = load('listmembership.example.json');
		const { contains, ...rest } = example;
		const drifted = { ...rest, inList: contains };
		expect(() => listMembershipSchema.parse(drifted)).toThrow();
	});

	it('accepts the bulk list result example', () => {
		expect(() => bulkListResultSchema.parse(load('bulklistresult.example.json'))).not.toThrow();
	});

	it('rejects a bulk list result example with a drifted field name', () => {
		const example = load('bulklistresult.example.json');
		const { recipe_count, ...rest } = example;
		const drifted = { ...rest, recipeCount: recipe_count };
		expect(() => bulkListResultSchema.parse(drifted)).toThrow();
	});

	it('accepts the task-run example', () => {
		expect(() => taskRunSchema.parse(load('taskrun.example.json'))).not.toThrow();
	});

	it('rejects a task-run example with a drifted field name', () => {
		const example = load('taskrun.example.json');
		const { task_type, ...rest } = example;
		const drifted = { ...rest, taskType: task_type };
		expect(() => taskRunSchema.parse(drifted)).toThrow();
	});

	it('rejects a task-run example with a drifted book_title', () => {
		const example = load('taskrun.example.json');
		const { book_title, ...rest } = example;
		const drifted = { ...rest, bookTitle: book_title };
		expect(() => taskRunSchema.parse(drifted)).toThrow();
	});

	it('accepts the review-question example', () => {
		expect(() => reviewQuestionSchema.parse(load('reviewquestion.example.json'))).not.toThrow();
	});

	it('rejects a review-question example with a drifted field name', () => {
		const example = load('reviewquestion.example.json');
		const { label, ...rest } = example.choices[0];
		const drifted = { ...example, choices: [{ ...rest, text: label }] };
		expect(() => reviewQuestionSchema.parse(drifted)).toThrow();
	});

	it('accepts a task run paused at review with a pending question', () => {
		const example = {
			...load('taskrun.example.json'),
			status: 'review',
			pending_question: load('reviewquestion.example.json')
		};
		expect(() => taskRunSchema.parse(example)).not.toThrow();
	});

	it('accepts the config example', () => {
		expect(() => configSchema.parse(load('config.example.json'))).not.toThrow();
	});

	it('rejects a config example with a drifted field name', () => {
		const example = load('config.example.json');
		const { extraction_rate_limit_per_minute, ...rest } = example;
		const drifted = { ...rest, extractionRateLimitPerMinute: extraction_rate_limit_per_minute };
		expect(() => configSchema.parse(drifted)).toThrow();
	});

	it('accepts the AI readiness example', () => {
		expect(() => aiReadinessSchema.parse(load('ai-readiness.example.json'))).not.toThrow();
	});

	it('rejects an AI readiness example with a drifted field name', () => {
		const example = load('ai-readiness.example.json');
		const { extraction_available, ...rest } = example;
		const drifted = { ...rest, extractionAvailable: extraction_available };
		expect(() => aiReadinessSchema.parse(drifted)).toThrow();
	});

	it('accepts the task-run-ack example', () => {
		expect(() => taskRunAckSchema.parse(load('taskrunack.example.json'))).not.toThrow();
	});

	it('rejects a task-run-ack example with a drifted field name', () => {
		const example = load('taskrunack.example.json');
		const { queued, ...rest } = example;
		const drifted = { ...rest, books_queued: queued };
		expect(() => taskRunAckSchema.parse(drifted)).toThrow();
	});

	it('accepts the auth-me example', () => {
		expect(() => authMeSchema.parse(load('authme.example.json'))).not.toThrow();
	});

	it('rejects an auth-me example with a drifted field name', () => {
		const example = load('authme.example.json');
		const { auth_mode, ...rest } = example;
		const drifted = { ...rest, authMode: auth_mode };
		expect(() => authMeSchema.parse(drifted)).toThrow();
	});

	it('accepts the user example', () => {
		expect(() => userSchema.parse(load('user.example.json'))).not.toThrow();
	});

	it('rejects a user example with a drifted field name', () => {
		const example = load('user.example.json');
		const { is_admin, ...rest } = example;
		const drifted = { ...rest, isAdmin: is_admin };
		expect(() => userSchema.parse(drifted)).toThrow();
	});

	it('accepts the assistant conversations example and the list wrapper', () => {
		const example = load('assistantconversations.example.json');
		expect(() => conversationSummarySchema.parse(example)).not.toThrow();
		expect(() => conversationsResponseSchema.parse([example])).not.toThrow();
	});

	it('rejects an assistant conversation example with a drifted field name', () => {
		const example = load('assistantconversations.example.json');
		const { updated_at, ...rest } = example;
		expect(() => conversationSummarySchema.parse({ ...rest, updatedAt: updated_at })).toThrow();
	});

	it('accepts the assistant conversation detail example, tool parts included', () => {
		const example = load('assistantconversation.example.json');
		const parsed = conversationDetailSchema.parse(example);
		expect(parsed.messages[1].parts[0].type).toBe('tool-search_recipes');
	});
});
