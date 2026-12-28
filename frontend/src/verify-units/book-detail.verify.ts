import BookDetail, { type BookDetailData } from '$lib/components/BookDetail.svelte';
import { keywordHref } from '$lib/api/recipes';
import type { VerifiableUnit } from '$lib/verify/types';
import { z } from 'zod';

type Props = {
	book: BookDetailData;
	onExtract?: () => Promise<void> | void;
	onDelete?: () => void;
	onUpdate?: (update: {
		title?: string;
		author?: string;
		isbn?: string | null;
		pubdate?: string | null;
		description?: string | null;
		keywords?: string[];
	}) => Promise<BookDetailData | void>;
	onMarkBookRead?: () => void;
	onResetProgress?: () => void;
	onToggleQueue?: () => void;
	extractionAvailable?: boolean;
	ocrAvailable?: boolean;
};

const DELETE_BTN = '.delete-btn';
const CONFIRM_DELETE = '.confirm-delete';
const EDIT_OPEN = '.edit-open';
const EDIT_SAVE = '.edit-save';
const EDIT_TITLE = '.edit-title';
const MARK_READ = '.mark-read';
const QUEUE_TOGGLE = '.queue-toggle';
const RESET_BTN = '.reset-btn';
const CONFIRM_RESET = '.confirm-reset';

const recipeSchema = z.object({
	id: z.string(),
	name: z.string(),
	alternateName: z.string().nullable(),
	summary: z.string().nullable(),
	keywords: z.array(z.string())
});

const bookSchema = z.object({
	id: z.string(),
	title: z.string(),
	author: z.string(),
	isbn: z.string().nullable(),
	pubdate: z.string().nullable(),
	description: z.string(),
	recipeCount: z.number().int().nonnegative(),
	hasCover: z.boolean(),
	hasEpub: z.boolean(),
	hasPdf: z.boolean(),
	added: z.string().nullable(),
	keywords: z.array(z.string()),
	recipes: z.array(recipeSchema),
	queued: z.boolean(),
	reading: z
		.object({
			mode: z.enum(['book', 'recipes']),
			fraction: z.number().min(0).max(1),
			finished: z.boolean()
		})
		.nullable(),
	resumeRecipe: z.object({ id: z.string(), name: z.string() }).nullable()
});

function recipes(n: number): BookDetailData['recipes'] {
	const names = [
		"Rosetta's Trofie with Basil Sauce",
		"Maurizio's Pesto alla Genovese",
		"Cornelia's Pansotti with Walnut Pesto",
		"Angela's Busiate with Trapanese Pesto",
		"Margherita's Cavati with Spring Vegetables",
		"Giuseppina's Pici with Garlic Tomato Sauce",
		"Laura's Pizzoccheri from Valtellina",
		"Ada's Taglioli and Bean Soup",
		"Maria's Chickpea and Pasta Soup",
		"Olga's Canederli"
	];
	const kw = [['Pasta', 'Sauce', 'Quick'], ['Pesto', 'Vegetarian'], ['Ravioli'], ['Soup', 'Beans']];
	return Array.from({ length: n }, (_, i) => ({
		id: `r${i}`,
		name: names[i % names.length],
		alternateName: i % 3 === 1 ? 'Genoese Pesto' : null,
		summary: i % 3 === 0 ? 'Short pasta twists with pounded basil' : null,
		keywords: kw[i % kw.length]
	}));
}

const pastaGrannies: BookDetailData = {
	id: 'a0054f3d-3f99-4502-aa48-dc933c13fab8',
	title: "Pasta Grannies: The Official Cookbook: The Secrets of Italy's Best Home Cooks",
	author: 'Vicky Bennison',
	isbn: '9781784883096',
	pubdate: '2019-10-17',
	description:
		'Learn how to make pasta like Italian nonnas do. Inspired by the hugely popular YouTube channel of the same name, Pasta Grannies is a collection of time-perfected Italian recipes from the people who have spent a lifetime cooking for love, not a living: Italian grandmothers. Featuring easy, accessible recipes from all over Italy, you will be transported into the very heart of the Italian home.',
	recipeCount: 49,
	hasCover: true,
	hasEpub: true,
	hasPdf: false,
	added: '2025-05-22T20:56:10Z',
	keywords: ['Italian', 'Pasta', 'Regional', 'Traditional'],
	recipes: recipes(10),
	queued: false,
	reading: null,
	resumeRecipe: { id: 'r4', name: "Margherita's Cavati with Spring Vegetables" }
};

const unit: VerifiableUnit<Props> = {
	id: 'book-detail',
	title: 'Book detail',
	description:
		'A single book: masthead + description, a sticky cover/metadata/actions sidebar, and a numbered index of a random sample of its recipes.',
	kind: 'component',
	component: BookDetail,
	propsSchema: z.object({ book: bookSchema }),
	fixtures: [
		{
			id: 'populated',
			description: 'a book with a cover and 10 sampled recipes (of 49)',
			props: { book: pastaGrannies }
		},
		{
			id: 'no-cover',
			description: 'a book without a cover falls back to the §7 title plate',
			props: { book: { ...pastaGrannies, hasCover: false } }
		},
		{
			id: 'no-recipes',
			description: 'a book with nothing extracted: empty state, no count circle, no tags',
			props: {
				book: {
					...pastaGrannies,
					recipeCount: 0,
					recipes: [],
					resumeRecipe: null,
					hasCover: false,
					keywords: []
				}
			}
		},
		{
			id: 'unopened',
			description: 'a book never opened offers both ways in and reports no progress at all',
			props: { book: pastaGrannies }
		},
		{
			id: 'finished',
			description: 'a book declared read reads 100% and offers to start it over, not continue',
			props: {
				book: {
					...pastaGrannies,
					reading: { mode: 'book', fraction: 1, finished: true }
				},
				onResetProgress: () => {}
			}
		},
		{
			id: 'reading-the-book',
			description: 'a book part-way through the reader leads with continuing its pages',
			props: {
				book: { ...pastaGrannies, reading: { mode: 'book', fraction: 0.42, finished: false } }
			}
		},
		{
			id: 'reading-the-recipes',
			description: 'a book being read recipe by recipe leads with continuing the recipes',
			props: {
				book: {
					...pastaGrannies,
					reading: { mode: 'recipes', fraction: 0.24, finished: false }
				}
			}
		},
		{
			id: 'reading-finished',
			description: 'probe: a book read to the end is startable again, not endlessly "continuing"',
			probe: true,
			props: {
				book: { ...pastaGrannies, reading: { mode: 'book', fraction: 1, finished: true } }
			}
		},
		{
			id: 'read-actions',
			description: 'a book part-way through offers the book-level read actions',
			props: {
				book: {
					...pastaGrannies,
					reading: { mode: 'recipes', fraction: 0.24, finished: false }
				},
				onMarkBookRead: () => {},
				onResetProgress: () => {}
			}
		},
		{
			id: 'mark-book-read',
			description: 'the book-level action fires immediately — marking read destroys nothing',
			props: { book: pastaGrannies, onMarkBookRead: () => {} },
			act: ({ click }) => click(MARK_READ)
		},
		{
			id: 'reset-confirm',
			description: 'resetting progress opens a confirm step rather than discarding on one click',
			props: {
				book: {
					...pastaGrannies,
					reading: { mode: 'book', fraction: 0.42, finished: false }
				},
				onResetProgress: () => {}
			},
			act: ({ click }) => click(RESET_BTN)
		},
		{
			id: 'reset-progress',
			description: 'confirming the reset fires the handler and closes the panel',
			props: {
				book: {
					...pastaGrannies,
					reading: { mode: 'book', fraction: 0.42, finished: false }
				},
				onResetProgress: () => {}
			},
			act: ({ click }) => {
				click(RESET_BTN);
				click(CONFIRM_RESET);
			}
		},
		{
			id: 'read-actions-unopened-book',
			description:
				'probe: a book never opened offers "mark book read" but has no progress to reset',
			probe: true,
			props: {
				book: pastaGrannies,
				onMarkBookRead: () => {},
				onResetProgress: () => {}
			}
		},
		{
			id: 'unextracted-progress',
			description: 'probe: nothing extracted → no recipes to read, and no way in through them',
			probe: true,
			props: {
				book: {
					...pastaGrannies,
					recipeCount: 0,
					recipes: [],
					keywords: [],
					resumeRecipe: null
				}
			}
		},
		{
			id: 'no-subtitle',
			description: 'a plain title (no colon) renders without a subtitle line',
			props: {
				book: {
					...pastaGrannies,
					title: 'Persiana',
					isbn: null,
					added: null,
					recipes: recipes(3),
					recipeCount: 3
				}
			}
		},
		{
			id: 'no-epub',
			description: 'a book with no readable file at all offers no reader action',
			props: {
				book: { ...pastaGrannies, hasEpub: false },
				onExtract: () => Promise.resolve()
			}
		},
		{
			id: 'pdf-only',
			description: 'a PDF cookbook supports reading and recipe extraction',
			props: {
				book: {
					...pastaGrannies,
					hasEpub: false,
					hasPdf: true,
					recipeCount: 0,
					recipes: [],
					reading: null,
					resumeRecipe: null
				},
				onExtract: () => Promise.resolve()
			}
		},
		{
			id: 'no-ai-setup',
			description: 'no provider key configured — extraction is disabled with the setup reason',
			props: {
				book: { ...pastaGrannies, recipeCount: 0, recipes: [] },
				onExtract: () => Promise.resolve(),
				extractionAvailable: false
			}
		},
		{
			id: 'pdf-no-gemini',
			description: 'probe: a PDF-only book without Gemini OCR explains the Gemini requirement',
			probe: true,
			props: {
				book: {
					...pastaGrannies,
					hasEpub: false,
					hasPdf: true,
					recipeCount: 0,
					recipes: [],
					reading: null,
					resumeRecipe: null
				},
				onExtract: () => Promise.resolve(),
				ocrAvailable: false
			}
		},
		{
			id: 'long-title',
			description: 'probe: an overlong title + many book and recipe keywords must not break layout',
			probe: true,
			props: {
				book: {
					...pastaGrannies,
					title:
						'A Very Long Cookbook Title That Goes On: With An Equally Unreasonable Subtitle That Should Wrap Gracefully Across Several Lines Without Breaking',
					keywords: [
						'Italian',
						'Pasta',
						'Regional',
						'Traditional',
						'Vegetarian',
						'Slow Cooking',
						'Mediterranean',
						'Comfort Food',
						'Family',
						'Rustic'
					],
					recipes: [
						{
							id: 'rx',
							name: 'A recipe with an unusually long descriptive name that keeps going and going past one line',
							alternateName: null,
							summary:
								'Slow-cooked black lentils and kidney beans finished with butter, cream and fenugreek',
							keywords: ['Pasta', 'Vegetarian', 'Quick', 'Sauce', 'Tuscany', 'Soup', 'Beans', 'Pesto']
						}
					],
					recipeCount: 49
				}
			}
		},
		{
			id: 'queue-add',
			description: 'an unqueued book offers "Queue to read"; clicking fires the toggle',
			props: { book: pastaGrannies, onToggleQueue: () => {} },
			act: ({ click }) => click(QUEUE_TOGGLE)
		},
		{
			id: 'queue-remove',
			description: 'a queued book offers "Remove from queue"; clicking fires the toggle',
			props: { book: { ...pastaGrannies, queued: true }, onToggleQueue: () => {} },
			act: ({ click }) => click(QUEUE_TOGGLE)
		},
		{
			id: 'delete-confirm',
			description: 'the delete action opens an explicit confirm step',
			props: { book: pastaGrannies, onDelete: () => {} },
			act: ({ click }) => click(DELETE_BTN)
		},
		{
			id: 'delete-plain',
			description: 'confirming deletes the book and closes the panel',
			props: { book: pastaGrannies, onDelete: () => {} },
			act: ({ click }) => {
				click(DELETE_BTN);
				click(CONFIRM_DELETE);
			}
		},
		{
			id: 'edit-hidden',
			description: 'without an update callback no Edit action renders',
			props: { book: pastaGrannies, onDelete: () => {} }
		},
		{
			id: 'edit-shown',
			description: 'with an update callback the Edit action renders',
			props: { book: pastaGrannies, onDelete: () => {}, onUpdate: async () => {} }
		},
		{
			id: 'edit-saves-canonical',
			description: 'saving metadata paints the returned canonical title without navigation',
			props: {
				book: pastaGrannies,
				onDelete: () => {},
				onUpdate: async () => ({
					...pastaGrannies,
					title: 'Pasta Grannies (Revised)',
					author: 'Vicky Bennison'
				})
			},
			act: async ({ click, type, wait }) => {
				click(EDIT_OPEN);
				type(EDIT_TITLE, 'Pasta Grannies (Revised)');
				click(EDIT_SAVE);
				await wait(0);
			}
		},
		{
			id: 'delete-confirm-empty-book',
			description: 'probe: confirming on a zero-recipe book omits the recipe-loss warning',
			probe: true,
			props: {
				book: {
					...pastaGrannies,
					recipeCount: 0,
					recipes: [],
					keywords: [],
					resumeRecipe: null
				},
				onDelete: () => {}
			},
			act: ({ click }) => click(DELETE_BTN)
		},
		{
			id: 'contract-lie',
			description: 'expectFail: a deliberately-failing invariant proves the harness reports truthfully',
			expectFail: true,
			props: { book: pastaGrannies }
		}
	],
	invariants: [
		{
			id: 'queue-add-wires',
			description: 'the unqueued button is labelled to queue and echoes the queue intent',
			onlyFixtures: ['queue-add'],
			check: ({ contract, root }) => {
				if (contract.queued !== 'false') return `queued=${contract.queued}`;
				const btn = root.querySelector(QUEUE_TOGGLE);
				if (!btn) return 'no queue toggle rendered';
				if (!(btn.textContent ?? '').includes('Queue to read'))
					return `label="${(btn.textContent ?? '').trim()}"`;
				return contract['queue-action'] === 'queue' || `queue-action=${contract['queue-action']}`;
			}
		},
		{
			id: 'queue-remove-wires',
			description: 'the queued button is labelled to remove and echoes the unqueue intent',
			onlyFixtures: ['queue-remove'],
			check: ({ contract, root }) => {
				if (contract.queued !== 'true') return `queued=${contract.queued}`;
				const btn = root.querySelector(QUEUE_TOGGLE);
				if (!btn) return 'no queue toggle rendered';
				if (!(btn.textContent ?? '').includes('Remove from queue'))
					return `label="${(btn.textContent ?? '').trim()}"`;
				return (
					contract['queue-action'] === 'unqueue' || `queue-action=${contract['queue-action']}`
				);
			}
		},
		{
			id: 'contract-id',
			description: 'the data-verify-id contract reports the book id',
			check: ({ contract, props }) =>
				contract.id === props.book.id || `contract id=${contract.id}, props id=${props.book.id}`
		},
		{
			id: 'recipe-count',
			description: 'the contract recipe-count matches the total',
			check: ({ contract, props }) =>
				Number(contract['recipe-count']) === props.book.recipeCount ||
				`count=${contract['recipe-count']} expected ${props.book.recipeCount}`
		},
		{
			id: 'read-percentage',
			description:
				'read % is how far through the book reading has got, and absent entirely for a book never opened',
			check: ({ contract, root, props }) => {
				const { reading } = props.book;
				const shown = contract['read-pct'] ?? '';
				const row = [...root.querySelectorAll('dl.meta div')].find(
					(d) => d.querySelector('dt')?.textContent?.trim() === 'Read'
				);
				if (!reading) {
					if (shown !== '') return `read-pct=${shown} for a book never opened`;
					return row === undefined || 'a read row is rendered for a book never opened';
				}
				const want = Math.round(100 * reading.fraction);
				if (Number(shown) !== want) return `read-pct=${shown} expected ${want}`;
				if (!row) return 'no read row rendered';
				return (
					(row.textContent ?? '').includes(`${want}%`) ||
					`read row text="${(row.textContent ?? '').trim()}"`
				);
			}
		},
		{
			id: 'book-keywords',
			description: 'book-level keyword chips render — one per keyword — and match the contract count',
			check: ({ contract, root, props }) => {
				const want = props.book.keywords.length;
				if (Number(contract.keywords) !== want)
					return `contract keywords=${contract.keywords} expected ${want}`;
				const chips = root.querySelectorAll('.book-tags li').length;
				return chips === want || `rendered ${chips} book-keyword chips, expected ${want}`;
			}
		},
		{
			id: 'keyword-links',
			description: 'book-level and recipe-index keyword chips link to the keyword-filtered recipes list',
			onlyFixtures: ['populated'],
			check: ({ root, props }) => {
				const tags = [...root.querySelectorAll('.book-tags a.chip')];
				if (tags.length !== props.book.keywords.length)
					return `${tags.length} book-keyword links, expected ${props.book.keywords.length}`;
				for (let i = 0; i < tags.length; i++) {
					const want = keywordHref(props.book.keywords[i]);
					if (tags[i].getAttribute('href') !== want)
						return `book tag ${i} href=${tags[i].getAttribute('href')} expected ${want}`;
				}
				const first = props.book.recipes.find((r) => r.keywords.length);
				const chip = root.querySelector('.index a.chip');
				if (first && !chip) return 'no recipe-index keyword link rendered';
				if (first && chip) {
					const want = keywordHref(first.keywords[0]);
					if (chip.getAttribute('href') !== want)
						return `recipe chip href=${chip.getAttribute('href')} expected ${want}`;
				}
				return true;
			}
		},
		{
			id: 'rows-match-shown',
			description: 'rendered recipe rows equal the shown contract and never exceed 10',
			check: ({ contract, root }) => {
				const rows = root.querySelectorAll('.index li').length;
				if (rows > 10) return `rendered ${rows} rows, exceeds 10`;
				return Number(contract.shown) === rows || `shown=${contract.shown} rows=${rows}`;
			}
		},
		{
			id: 'recipe-subtitles',
			description:
				'an index row shows the summary, else the alternate name; with neither there is no element',
			onlyFixtures: ['populated'],
			check: ({ root }) => {
				const shown = [...root.querySelectorAll('.index li')].map(
					(li) => li.querySelector('.rsub')?.textContent ?? null
				);
				const want = ['Short pasta twists with pounded basil', 'Genoese Pesto', null];
				return (
					shown.every((text, i) => text === want[i % 3]) || `subtitles=${JSON.stringify(shown)}`
				);
			}
		},
		{
			id: 'main-title',
			description: 'the pre-colon main title is rendered as the display heading',
			onlyFixtures: ['populated', 'no-cover', 'no-subtitle'],
			check: ({ root, props }) => {
				const main = props.book.title.split(':')[0].trim();
				const h1 = root.querySelector('.display')?.textContent?.trim() ?? '';
				return h1 === main || `display="${h1}" expected "${main}"`;
			}
		},
		{
			id: 'empty-state',
			description: 'a zero-recipe book flags empty, shows no count circle, and the calm message',
			onlyFixtures: ['no-recipes'],
			check: ({ contract, root }) => {
				if (contract.empty !== 'true') return `empty=${contract.empty}`;
				if (root.querySelector('.count-badge')) return 'count circle shown for 0 recipes';
				return (
					(root.textContent ?? '').includes('No recipes extracted yet') || 'empty message missing'
				);
			}
		},
		{
			id: 'count-circle-when-extracted',
			description: 'an extracted book shows exactly one count circle bearing the total',
			onlyFixtures: ['populated'],
			check: ({ root, props }) => {
				const badge = root.querySelector('.count-badge')?.textContent?.trim();
				return badge === String(props.book.recipeCount) || `badge=${badge}`;
			}
		},
		{
			id: 'no-subtitle-hidden',
			description: 'a colon-free title renders no subtitle element',
			onlyFixtures: ['no-subtitle'],
			check: ({ root }) =>
				root.querySelector('.subtitle') === null || 'subtitle rendered for a plain title'
		},
		{
			id: 'read-epub-link',
			description: 'a book with an EPUB leads with a "Read book" action linking to its reader',
			onlyFixtures: ['populated', 'no-cover', 'no-subtitle', 'long-title'],
			check: ({ root, contract, props }) => {
				if (contract['has-epub'] !== 'true') return `has-epub contract=${contract['has-epub']}`;
				const href = root.querySelector('a.read-epub')?.getAttribute('href');
				const want = `/books/${props.book.id}/read`;
				return href === want || `read-epub href=${href} expected ${want}`;
			}
		},
		{
			id: 'both-reading-modes-offered',
			description:
				'a book is offered both ways to read it — its pages and its recipes — each pointing at its own entry',
			onlyFixtures: ['populated', 'reading-the-book', 'reading-the-recipes'],
			check: ({ root, props }) => {
				const book = props.book;
				const pages = root.querySelector('a.read-epub');
				const recipes = root.querySelector('a.read-recipes');
				if (!pages) return 'no way to read the book itself';
				if (!recipes) return 'no way to read the recipes';
				if (pages.getAttribute('href') !== `/books/${book.id}/read`)
					return `pages href=${pages.getAttribute('href')}`;
				const wantRecipes = `/recipes/${book.resumeRecipe?.id}?context=book`;
				return (
					recipes.getAttribute('href') === wantRecipes ||
					`recipes href=${recipes.getAttribute('href')} expected ${wantRecipes}`
				);
			}
		},
		{
			id: 'active-mode-leads',
			description:
				'the mode a book was last read in leads the actions as the primary, saying "continue" and how far in',
			onlyFixtures: ['populated', 'reading-the-book', 'reading-the-recipes', 'reading-finished'],
			check: ({ root, contract, props }) => {
				const { reading } = props.book;
				const mode = reading?.mode ?? null;
				if (contract['reading-mode'] !== (mode ?? ''))
					return `reading-mode=${contract['reading-mode']} expected ${mode ?? ''}`;

				const started = !!reading && !reading.finished && reading.fraction > 0;
				if (contract.started !== String(started))
					return `started=${contract.started} expected ${started}`;

				const pages = root.querySelector('a.read-epub');
				const recipes = root.querySelector('a.read-recipes');
				// A book in progress is continued whichever way you go back into it.
				const wantPages = started ? 'Continue book' : 'Read book';
				const wantRecipes = started ? 'Continue recipes' : 'Read recipes';
				if (!(pages?.textContent ?? '').trim().startsWith(wantPages))
					return `pages action reads "${pages?.textContent?.trim()}", expected "${wantPages}"`;
				if (!(recipes?.textContent ?? '').trim().startsWith(wantRecipes))
					return `recipes action reads "${recipes?.textContent?.trim()}", expected "${wantRecipes}"`;

				// Exactly one primary: the mode in play, or the pages when neither is.
				const primaries = [...root.querySelectorAll('.actions .btn.primary')];
				if (primaries.length !== 1) return `${primaries.length} primary actions, expected 1`;
				const wantPrimary = mode === 'recipes' ? recipes : pages;
				return primaries[0] === wantPrimary || `the wrong mode leads: "${primaries[0].className}"`;
			}
		},
		{
			id: 'read-epub-hidden',
			description:
				'a book without an EPUB offers only its recipes — no dead reader button in their place',
			onlyFixtures: ['no-epub'],
			check: ({ root, contract }) => {
				if (contract['has-epub'] !== 'false') return `has-epub contract=${contract['has-epub']}`;
				if (contract['has-pdf'] !== 'false') return `has-pdf contract=${contract['has-pdf']}`;
				if (root.querySelector('a.read-epub')) return 'reader link shown without a file';
				// With no pages to read, the recipes take the lead instead.
				const primaries = [...root.querySelectorAll('.actions .btn.primary')];
				if (!primaries.length) return true;
				return (
					(primaries.length === 1 && primaries[0].classList.contains('read-recipes')) ||
					'a primary action remains that is not the recipes'
				);
			}
		},
		{
			id: 'pdf-reads-and-extracts',
			description:
				'a PDF-only book opens in the reader and offers recipe extraction',
			onlyFixtures: ['pdf-only'],
			check: ({ root, contract, props }) => {
				if (contract['has-pdf'] !== 'true') return `has-pdf contract=${contract['has-pdf']}`;
				if (contract['has-epub'] !== 'false') return `has-epub contract=${contract['has-epub']}`;
				const href = root.querySelector('a.read-epub')?.getAttribute('href');
				const want = `/books/${props.book.id}/read`;
				if (href !== want) return `read href=${href} expected ${want}`;
				const extract = root.querySelector<HTMLButtonElement>('.extract');
				if (!extract) return 'the extract control is missing';
				if (extract.disabled) return 'extraction is disabled for the PDF';
				return (
					(extract.textContent ?? '').includes('Extract recipes') ||
					`unexpected extract label: "${extract.textContent}"`
				);
			}
		},
		{
			id: 'browse-link',
			description: 'an extracted book links to its recipes, book-filtered and in book order',
			onlyFixtures: ['populated', 'no-cover', 'no-subtitle', 'long-title'],
			check: ({ root, props }) => {
				const href = root.querySelector('a.browse')?.getAttribute('href');
				const want = `/recipes?book_id=${props.book.id}&sort=book`;
				return href === want || `browse href=${href} expected ${want}`;
			}
		},
		{
			id: 'no-ai-setup-disables-extraction',
			description: 'without AI setup the extract control is disabled and names the setup',
			onlyFixtures: ['no-ai-setup'],
			check: ({ contract, root }) => {
				if (contract['ai-ready'] !== 'false') return `ai-ready=${contract['ai-ready']}`;
				const extract = root.querySelector<HTMLButtonElement>('.extract');
				if (!extract) return 'the extract control is missing';
				if (!extract.disabled) return 'extraction is enabled without AI setup';
				return (
					(extract.textContent ?? '').includes('needs AI setup') ||
					`unexpected extract label: "${extract.textContent}"`
				);
			}
		},
		{
			id: 'pdf-without-gemini-needs-ocr',
			description: 'a PDF-only book without Gemini OCR names the Gemini requirement',
			onlyFixtures: ['pdf-no-gemini'],
			check: ({ contract, root }) => {
				if (contract['ocr-ready'] !== 'false') return `ocr-ready=${contract['ocr-ready']}`;
				const extract = root.querySelector<HTMLButtonElement>('.extract');
				if (!extract) return 'the extract control is missing';
				if (!extract.disabled) return 'PDF extraction is enabled without Gemini OCR';
				return (
					(extract.textContent ?? '').includes('Gemini OCR setup') ||
					`unexpected extract label: "${extract.textContent}"`
				);
			}
		},
		{
			id: 'browse-hidden-when-empty',
			description: 'a zero-recipe book offers no browse link',
			onlyFixtures: ['no-recipes'],
			check: ({ root }) =>
				root.querySelector('a.browse') === null || 'browse link shown for an empty book'
		},
		{
			id: 'delete-needs-confirm',
			description: 'delete is a two-step action: no confirm panel until the action is clicked',
			onlyFixtures: ['populated', 'no-cover', 'no-recipes'],
			check: ({ contract, root }) => {
				if (contract['delete-mode'] !== undefined && contract['delete-mode'] !== 'view')
					return `delete-mode=${contract['delete-mode']} before any click`;
				return root.querySelector(CONFIRM_DELETE) === null || 'confirm shown without a click';
			}
		},
		{
			id: 'delete-confirm-step',
			description: 'the confirm step is explicit: names the stakes, offers delete + cancel',
			onlyFixtures: ['delete-confirm', 'delete-confirm-empty-book'],
			check: ({ contract, root }) => {
				if (contract['delete-mode'] !== 'confirm') return `delete-mode=${contract['delete-mode']}`;
				if (!root.querySelector(CONFIRM_DELETE)) return 'confirm button missing';
				const prompt = root.querySelector('.confirm .prompt')?.textContent ?? '';
				if (!prompt.includes('Delete this book from Cookmarks?'))
					return `prompt="${prompt.trim()}"`;
				return (
					prompt.includes('not be imported again') || `prompt omits no-reimport: "${prompt.trim()}"`
				);
			}
		},
		{
			id: 'delete-warns-about-recipes',
			description: 'the confirm names the recipes at stake, and says nothing of them when there are none',
			onlyFixtures: ['delete-confirm', 'delete-confirm-empty-book'],
			check: ({ root, props }) => {
				const prompt = root.querySelector('.confirm .prompt')?.textContent ?? '';
				if (!prompt.includes('Delete this book from Cookmarks?'))
					return `prompt="${prompt.trim()}"`;
				const mentions = prompt.includes(String(props.book.recipeCount));
				if (props.book.recipeCount === 0)
					return !prompt.includes('recipe') || `empty book warns about recipes: "${prompt.trim()}"`;
				return mentions || `prompt omits the recipe count: "${prompt.trim()}"`;
			}
		},
		{
			id: 'delete-fires-handler',
			description: 'confirming fires the delete handler and closes the panel',
			onlyFixtures: ['delete-plain'],
			check: ({ contract }) => {
				if (contract.deleted !== 'deleted') return `deleted=${contract.deleted} expected deleted`;
				return contract['delete-mode'] === 'view' || `delete-mode=${contract['delete-mode']}`;
			}
		},
		{
			id: 'edit-action-gated',
			description: 'the Edit action renders only when the update callback is supplied',
			onlyFixtures: ['edit-hidden', 'edit-shown'],
			check: ({ contract, root, fixture }) => {
				const want = fixture.id === 'edit-shown';
				if (contract['can-edit'] !== String(want))
					return `can-edit=${contract['can-edit']} expected ${want}`;
				const shown = root.querySelector(EDIT_OPEN) !== null;
				return shown === want || `Edit action shown=${shown}, expected ${want}`;
			}
		},
		{
			id: 'edit-saves-paints-canonical',
			description: 'saving paints the returned canonical title in the masthead',
			onlyFixtures: ['edit-saves-canonical'],
			check: ({ contract, root }) => {
				if (contract['can-edit'] !== 'true') return `can-edit=${contract['can-edit']}`;
				const h1 = root.querySelector('.display')?.textContent?.trim() ?? '';
				if (h1 !== 'Pasta Grannies (Revised)') return `display="${h1}"`;
				return (
					root.querySelector(EDIT_OPEN) !== null || 'Edit action missing after save'
				);
			}
		},
		{
			id: 'index-rows-carry-no-read-state',
			description:
				'the index names each recipe and nothing more — reading is a property of the book, not its rows',
			check: ({ root, props }) => {
				const rows = [...root.querySelectorAll('.index li')];
				if (rows.length !== props.book.recipes.length)
					return `${rows.length} rows for ${props.book.recipes.length} recipes`;
				for (const [i, row] of rows.entries()) {
					const recipe = props.book.recipes[i];
					if (row.getAttribute('data-verify-recipe') !== recipe.id)
						return `row ${i} id=${row.getAttribute('data-verify-recipe')} expected ${recipe.id}`;
					if (row.hasAttribute('data-verify-seen')) return `row ${i} still declares read state`;
					if (row.querySelector('.seen-toggle, .read-flag'))
						return `row ${i} still offers a read control`;
				}
				return true;
			}
		},
		{
			id: 'mark-book-read-offered',
			description: 'the book-level mark-read action is offered until the book is finished',
			onlyFixtures: ['read-actions', 'read-actions-unopened-book', 'finished'],
			check: ({ root, props }) => {
				const shown = root.querySelector(MARK_READ) !== null;
				const want = !props.book.reading?.finished;
				return shown === want || `mark-read shown=${shown}, finished=${props.book.reading?.finished}`;
			}
		},
		{
			id: 'mark-book-read-fires',
			description: 'the book-level mark-read action fires on one click — nothing is lost by it',
			onlyFixtures: ['mark-book-read'],
			check: ({ contract }) =>
				contract['seen-action'] === 'book-read' || `seen-action=${contract['seen-action']}`
		},
		{
			id: 'reset-needs-confirm',
			description:
				'reset is a two-step action, and is offered only when there is a reading to forget',
			onlyFixtures: ['read-actions', 'read-actions-unopened-book'],
			check: ({ contract, root, props }) => {
				if (contract['reset-mode'] !== 'view') return `reset-mode=${contract['reset-mode']}`;
				if (root.querySelector(CONFIRM_RESET)) return 'reset confirm shown without a click';
				const shown = root.querySelector(RESET_BTN) !== null;
				const want = props.book.reading !== null;
				return shown === want || `reset shown=${shown}, reading=${props.book.reading}`;
			}
		},
		{
			id: 'reset-fires-handler',
			description: 'confirming the reset fires the handler and closes the panel',
			onlyFixtures: ['reset-confirm', 'reset-progress'],
			check: ({ contract, fixture }) => {
				if (fixture.id === 'reset-confirm')
					return contract['reset-mode'] === 'confirm' || `reset-mode=${contract['reset-mode']}`;
				if (contract['seen-action'] !== 'reset')
					return `seen-action=${contract['seen-action']} expected reset`;
				return contract['reset-mode'] === 'view' || `reset-mode=${contract['reset-mode']}`;
			}
		},
		{
			id: 'recipes-mode-resumes-at-the-shared-position',
			description:
				'reading the recipes picks up at the book\'s own position, and is absent when it has no recipes',
			check: ({ contract, root, props }) => {
				const target = props.book.resumeRecipe;
				if ((contract['resume-recipe'] ?? '') !== (target?.id ?? ''))
					return `resume-recipe=${contract['resume-recipe']} expected ${target?.id ?? ''}`;
				const link = root.querySelector('a.read-recipes');
				if (!target) return link === null || 'a recipes action remains with no recipes to read';
				if (!link) return 'no recipes action for a book with recipes';
				const want = `/recipes/${target.id}?context=book`;
				return link.getAttribute('href') === want || `href=${link.getAttribute('href')}`;
			}
		},
		{
			id: 'intentional-fail',
			description: 'always fails — the truthfulness sentinel (expectFail)',
			onlyFixtures: ['contract-lie'],
			check: () => 'intentional failure: this sentinel must surface as FAIL'
		}
	]
};

export default unit;
