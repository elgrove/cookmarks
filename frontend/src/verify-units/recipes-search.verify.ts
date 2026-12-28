import RecipesSearch, { type RecipesSearchProps } from '$lib/components/RecipesSearch.svelte';
import { keywordHref, type RecipeSearchResult } from '$lib/api/recipes';
import type { VerifiableUnit } from '$lib/verify/types';

type Props = RecipesSearchProps;

function recipe(over: Partial<RecipeSearchResult> = {}): RecipeSearchResult {
	return {
		id: over.id ?? 'r1',
		name: over.name ?? 'Dal Makhani',
		alternate_name: over.alternate_name ?? null,
		summary: over.summary ?? null,
		book_id: over.book_id ?? 'b1',
		book_title: over.book_title ?? 'Made in India',
		book_author: over.book_author ?? 'Meera Sodha',
		keywords: over.keywords ?? ['lentils', 'vegetarian'],
		other_versions: over.other_versions ?? []
	};
}

const twoResults: RecipeSearchResult[] = [
	recipe({ id: 'r1', name: 'Dal Makhani' }),
	recipe({ id: 'r2', name: 'Tarka Dal', keywords: ['lentils'] })
];

// Row name → the subtitle it must show, or null for none.
const SUBTITLES: Record<string, string | null> = {
	'Burghul Bi Banadoura': 'Bulgur pilaf with tomato and allspice',
	'Pollo alla Cacciatora': 'Hunter’s Chicken',
	'Tomato Soup': null,
	'Blank Fields': null,
	'Dal Makhani': 'Slow-cooked black lentils and kidney beans finished with butter, cream and fenugreek'
};

const subtitledResults: RecipeSearchResult[] = [
	recipe({
		id: 's1',
		name: 'Burghul Bi Banadoura',
		summary: SUBTITLES['Burghul Bi Banadoura'],
		alternate_name: 'Bulgur with Tomato'
	}),
	recipe({
		id: 's2',
		name: 'Pollo alla Cacciatora',
		alternate_name: SUBTITLES['Pollo alla Cacciatora']
	}),
	recipe({ id: 's3', name: 'Tomato Soup' }),
	recipe({ id: 's4', name: 'Blank Fields', summary: '  ', alternate_name: '' }),
	recipe({ id: 's5', name: 'Dal Makhani', summary: SUBTITLES['Dal Makhani'] })
];

const groupedResults: RecipeSearchResult[] = [
	recipe({
		id: 'g1',
		name: 'Garam Masala',
		keywords: ['spice mix'],
		other_versions: [
			recipe({ id: 'g2', name: 'Garam masala', book_id: 'b2', book_title: 'Fresh India' })
		]
	}),
	recipe({ id: 'r2', name: 'Tarka Dal', keywords: ['lentils'] }),
	recipe({
		id: 'n1',
		name: 'Naan',
		keywords: ['bread'],
		other_versions: [
			recipe({ id: 'n2', name: 'Naan', book_id: 'b2', book_title: 'Fresh India' }),
			recipe({
				id: 'n3',
				name: 'NAAN',
				book_id: 'b3',
				book_title: 'East and West and Every Weeknight Supper In Between',
				keywords: ['bread', 'quick', 'yoghurt', 'baking', 'vegetarian', 'side dish']
			})
		]
	})
];

const chips = [
	{ name: 'quick', recipe_count: 9 },
	{ name: 'vegetarian', recipe_count: 21 },
	{ name: 'baking', recipe_count: 14 }
];

// Facets re-ranked around a selected "quick": the chosen keyword is gone (the
// server drops selected keywords), so the component must pin it back on top.
const cooccurring = [
	{ name: 'weeknight', recipe_count: 7 },
	{ name: 'one-pot', recipe_count: 4 }
];

const SEARCH = 'input[type="search"]';
const CHIP = '.chip';

const unit: VerifiableUnit<Props> = {
	id: 'recipes-search',
	title: 'Recipes search',
	description:
		'Server-driven recipe search: a keyword box + keyword/book/author filters, a result count, paginated text-first rows, and a resting state that is empty until a query.',
	kind: 'component',
	component: RecipesSearch,
	fixtures: [
		{
			id: 'category-pile',
			description: 'Category colours preserve one pile',
			props: {
				keywords: [
					{ name: 'italian', recipe_count: 10, category: 'cuisine_region' },
					{ name: 'main', recipe_count: 9, category: 'course' },
					{ name: 'curry', recipe_count: 8, category: 'dish_type' },
					{ name: 'chicken', recipe_count: 7, category: 'key_ingredient' },
					{ name: 'roast', recipe_count: 6, category: 'method' },
					{ name: 'quick', recipe_count: 5, category: null }
				]
			}
		},
		{
			id: 'advanced-only',
			description: 'Rules alone activate a search',
			props: {
				criteria: {
					filters: {
						version: 1,
						match: 'all',
						rules: [{ field: 'has_image', operator: 'eq', value: true }]
					}
				}
			}
		},
		{
			id: 'pinned-category',
			description: 'Probe: selected term absent from facet pool keeps its category',
			probe: true,
			props: {
				criteria: { keywords: ['rare cuisine'] },
				keywordMetadata: [{ name: 'rare cuisine', recipe_count: 1, category: 'cuisine_region' }]
			}
		},
		{
			id: 'invalid-shared-url',
			description: 'Probe: invalid URL shows an error',
			probe: true,
			props: { status: 'error', searchError: 'Invalid advanced filters.' }
		},

		{
			id: 'resting',
			description: 'no query and no filters — the calm resting prompt, empty until a query',
			props: { status: 'resting', keywords: chips }
		},
		{
			id: 'results',
			description: 'a query with results: count, rows and pagination',
			props: {
				status: 'results',
				criteria: { q: 'dal', limit: 2, offset: 0 },
				results: { total: 5, items: twoResults, facets: chips },
				keywords: chips
			}
		},
		{
			id: 'narrow-by-row',
			description: 'clicking a keyword on a result row adds it to the active filters (narrows)',
			props: {
				status: 'results',
				criteria: { q: 'dal', limit: 2, offset: 0 },
				results: { total: 5, items: twoResults, facets: chips },
				keywords: chips
			},
			act: ({ click }) => click('.rows .row .chip')
		},
		{
			id: 'subtitles',
			description:
				'probe: rows with a summary, an alternate name only, neither, blank text and a long subtitle',
			probe: true,
			props: {
				status: 'results',
				criteria: { q: 'a', limit: 5, offset: 0 },
				results: { total: 5, items: subtitledResults, facets: chips },
				keywords: chips
			}
		},
		{
			id: 'grouped-results',
			description: 'versions of a recipe share one row, which counts the others',
			props: {
				status: 'results',
				criteria: { q: 'a', sort: 'name', limit: 3, offset: 0 },
				results: { total: 7, items: groupedResults, facets: chips },
				keywords: chips
			}
		},
		{
			id: 'grouped-open',
			description: 'opening a row lists the other versions under it, in place',
			props: {
				status: 'results',
				criteria: { q: 'a', sort: 'name', limit: 3, offset: 0 },
				results: { total: 7, items: groupedResults, facets: chips },
				keywords: chips,
				listPicker: {}
			},
			act: ({ click }) => click('.versions-toggle')
		},
		{
			id: 'grouped-semantic-open',
			description: 'an AI search groups versions the same way',
			props: {
				status: 'results',
				mode: 'semantic',
				criteria: { q: 'spice' },
				results: { total: 3, items: groupedResults, facets: [] },
				keywords: chips
			},
			act: ({ click }) => click('.versions-toggle')
		},
		{
			id: 'grouped-next-page',
			description: 'probe: an open group closes when the page changes',
			probe: true,
			props: {
				status: 'results',
				criteria: { q: 'a', sort: 'name', limit: 3, offset: 0 },
				results: { total: 7, items: groupedResults, facets: chips },
				keywords: chips
			},
			act: ({ click }) => {
				click('.versions-toggle');
				click('.pager .page-btn:last-child');
			}
		},
		{
			id: 'grouped-switch-to-ai',
			description: 'probe: an open group closes when the search switches to AI',
			probe: true,
			props: {
				status: 'results',
				criteria: { q: 'a', sort: 'name', limit: 3, offset: 0 },
				results: { total: 7, items: groupedResults, facets: chips },
				keywords: chips
			},
			act: ({ click }) => {
				click('.versions-toggle');
				click('.ib-ai');
			}
		},
		{
			id: 'grouped-control-names',
			description: 'an open group in select mode, with the list control on every row',
			props: {
				status: 'results',
				criteria: { q: 'a', sort: 'name', limit: 3, offset: 0 },
				results: { total: 7, items: groupedResults, facets: chips },
				keywords: chips,
				listPicker: {},
				selection: { lists: [], onAdd: () => {}, onCreate: () => {} }
			},
			act: ({ click }) => {
				click('.select-toggle');
				click('.rows > .row:last-child .versions-toggle');
			}
		},
		{
			id: 'grouped-select-close',
			description: 'probe: closing a group whose versions are selected keeps only visible rows',
			probe: true,
			props: {
				status: 'results',
				criteria: { q: 'a', sort: 'name', limit: 3, offset: 0 },
				results: { total: 7, items: groupedResults, facets: chips },
				keywords: chips,
				selection: { lists: [], onAdd: () => {}, onCreate: () => {} }
			},
			act: ({ click }) => {
				click('.select-toggle');
				click('.rows > .row:last-child .versions-toggle');
				click('.rows > .row:last-child .versions input.select');
				click('.rows > .row:first-child input.select');
				click('.rows > .row:last-child .versions-toggle');
			}
		},
		{
			id: 'loading',
			description: 'while searching: a result-shaped skeleton holds the layout steady',
			props: { status: 'loading', keywords: chips }
		},
		{
			id: 'no-results',
			description: 'a query that matches nothing shows the calm no-results state',
			props: {
				status: 'empty',
				criteria: { q: 'zzzznope' },
				results: { total: 0, items: [], facets: [] },
				keywords: chips
			}
		},
		{
			id: 'keyword-selected',
			description: 'a pre-selected keyword chip renders pressed and counts as a query',
			props: {
				status: 'results',
				criteria: { keywords: ['quick'] },
				results: { total: 1, items: [recipe({ keywords: ['quick'] })], facets: chips },
				keywords: chips
			}
		},
		{
			id: 'facet-narrowed',
			description:
				'a selected keyword absent from the facets is still pinned, pressed and deselectable',
			props: {
				status: 'results',
				criteria: { keywords: ['quick'] },
				results: { total: 1, items: [recipe({ keywords: ['quick'] })], facets: cooccurring },
				// The facet list (re-ranked by the server) no longer contains the
				// selected "quick" — the component must pin it on top.
				keywords: cooccurring
			}
		},
		{
			id: 'clear-selection',
			description: 'the clear button deselects every chosen keyword at once',
			props: {
				status: 'results',
				criteria: { keywords: ['quick', 'baking'] },
				results: { total: 1, items: [recipe({ keywords: ['quick'] })], facets: chips },
				keywords: chips
			},
			act: ({ click }) => click('.clear-kw')
		},
		{
			id: 'type-query',
			description: 'typing into the box echoes into the contract and activates the search',
			props: { status: 'resting', keywords: chips },
			act: ({ type }) => type(SEARCH, 'anchovy')
		},
		{
			id: 'toggle-chip',
			description: 'clicking a keyword chip selects it (aria-pressed) and records it as a filter',
			props: { status: 'resting', keywords: chips },
			act: ({ click }) => click(CHIP)
		},
		{
			id: 'semantic-results',
			description: 'a By idea search: relevance-ranked rows, no pager, filters dimmed',
			props: {
				status: 'results',
				mode: 'semantic',
				criteria: { q: 'cosy autumn braise' },
				results: { total: 2, items: twoResults, facets: [] },
				keywords: chips
			}
		},
		{
			id: 'semantic-unavailable',
			description:
				'By idea with no embedding provider: a clear unavailable message, not "no matches"',
			props: {
				status: 'empty',
				mode: 'semantic',
				semanticAvailable: false,
				criteria: { q: 'anything' },
				results: { total: 0, items: [], facets: [] },
				keywords: chips
			}
		},
		{
			id: 'switch-to-ai',
			description: 'typing then pressing the AI-search button switches the box into semantic mode',
			props: { status: 'resting', keywords: chips },
			act: ({ type, click }) => {
				type(SEARCH, 'something warming');
				click('.ib-ai');
			}
		},
		{
			id: 'select-mode',
			description: 'toggling Select puts every result row behind a checkbox and shows the bar',
			props: {
				status: 'results',
				criteria: { q: 'dal', limit: 2, offset: 0 },
				results: { total: 5, items: twoResults, facets: chips },
				keywords: chips,
				selection: { lists: [], onAdd: () => {}, onCreate: () => {} }
			},
			act: ({ click }) => click('.select-toggle')
		},
		{
			id: 'select-clears-on-search',
			description: 'a fresh search (here: narrowing by a chip) empties the selection',
			props: {
				status: 'results',
				criteria: { q: 'dal', limit: 2, offset: 0 },
				results: { total: 5, items: twoResults, facets: chips },
				keywords: chips,
				selection: { lists: [], onAdd: () => {}, onCreate: () => {} }
			},
			act: ({ click }) => {
				click('.select-toggle');
				click('.rows .row input.select');
				click(CHIP);
			}
		},
		{
			id: 'long-name',
			description: 'probe: an overlong unicode name with many keywords renders in full',
			probe: true,
			props: {
				status: 'results',
				criteria: { q: 'x' },
				results: {
					total: 1,
					items: [
						recipe({
							id: 'long',
							name: 'Slow-Roasted Pork Shoulder with Crème Fraîche, Pommes Purée, Sauce Gribiche & Far More Than Will Ever Fit On A Single Line — 你好',
							keywords: ['pork', 'slow', 'french', 'roast', 'dinner', 'feast', 'sunday']
						})
					],
					facets: chips
				},
				keywords: chips
			}
		},
		{
			id: 'contract-lie',
			description:
				'sentinel: a deliberately-failing invariant proves the harness reports truthfully',
			expectFail: true,
			props: {
				status: 'results',
				results: { total: 1, items: [recipe()], facets: [] },
				keywords: chips
			}
		}
	],
	invariants: [
		{
			id: 'compact-search-controls',
			description:
				'Advanced search sits beside search; category key and quick book/author selects are absent',
			onlyFixtures: ['category-pile', 'resting'],
			check: ({ root }) =>
				Boolean(root.querySelector('.searchrow .advanced-trigger')) &&
				!root.querySelector('.category-key') &&
				!root.querySelector(
					'select[aria-label="Filter by book"], select[aria-label="Filter by author"]'
				)
		},

		{
			id: 'icon-only-controls',
			description:
				'AI and advanced search show only an icon, keep a name and tooltip, and badge active rules',
			check: ({ root, contract }) => {
				const ai = root.querySelector('.ib-ai');
				const advanced = root.querySelector('.advanced-trigger');
				if (!ai?.querySelector('svg') || !advanced?.querySelector('svg')) return 'icon missing';
				if (ai.textContent?.trim()) return `AI button shows text: ${ai.textContent}`;
				if (ai.getAttribute('aria-label') !== 'Ask the library')
					return `AI button name=${ai.getAttribute('aria-label')}`;
				if (!ai.getAttribute('title')?.includes('Ask the library')) return 'AI tooltip missing';
				const rules = JSON.parse(contract.rules).length;
				const count = advanced.textContent?.trim();
				if (count !== (rules ? String(rules) : ''))
					return `advanced button shows "${count}" for ${rules} rules`;
				const name = rules ? `Advanced search (${rules} active)` : 'Advanced search';
				if (advanced.getAttribute('aria-label') !== name)
					return `advanced button name=${advanced.getAttribute('aria-label')}`;
				return advanced.getAttribute('title') === name || 'advanced tooltip missing';
			}
		},
		{
			id: 'category-colours',
			description: 'Each chip carries its stable category',
			onlyFixtures: ['category-pile'],
			check: ({ root }) =>
				[...root.querySelectorAll('.keywords .chip')]
					.map((c) => c.getAttribute('data-category'))
					.join('|') === 'cuisine_region|course|dish_type|key_ingredient|method|none'
		},
		{
			id: 'advanced-active',
			description: 'An advanced-only search is active with a visible rule',
			onlyFixtures: ['advanced-only'],
			check: ({ contract, root }) =>
				contract.active === 'true' && root.querySelectorAll('.applied-rules li').length === 1
		},
		{
			id: 'pinned-category-kept',
			description: 'Pinned keyword metadata survives outside facets',
			onlyFixtures: ['pinned-category'],
			check: ({ root }) =>
				root.querySelector('.keywords .chip')?.getAttribute('data-category') === 'cuisine_region'
		},
		{
			id: 'invalid-url-visible',
			description: 'Invalid filters cannot appear as broad results',
			onlyFixtures: ['invalid-shared-url'],
			check: ({ root }) =>
				(root.textContent ?? '').includes('Invalid advanced filters.') &&
				!root.querySelector('.rows')
		},

		{
			id: 'resting-empty',
			description: 'the resting state is inactive and shows no results',
			onlyFixtures: ['resting'],
			check: ({ contract, root }) => {
				if (contract.status !== 'resting' || contract.resting !== 'true')
					return `status=${contract.status} resting=${contract.resting}`;
				if (contract.active !== 'false') return `active=${contract.active}`;
				if (contract.shown !== '0' || contract.total !== '0')
					return `shown=${contract.shown} total=${contract.total}`;
				return root.querySelector('.rows') === null || 'resting should render no result rows';
			}
		},
		{
			id: 'loading-skeleton',
			description: 'while loading: a result-shaped skeleton holds the region, no rows yet',
			onlyFixtures: ['loading'],
			check: ({ contract, root }) => {
				if (contract.status !== 'loading') return `status=${contract.status}`;
				if (root.querySelector('.rows')) return 'rows must not render while loading';
				const skeleton = root.querySelector('.skeleton');
				if (!skeleton) return 'skeleton missing';
				if (!skeleton.querySelector('.skel-count')) return 'skeleton count line missing';
				const bars = skeleton.querySelectorAll('.skel-row');
				if (bars.length < 1) return 'skeleton rows missing';
				const shaped = [...bars].every(
					(r) => r.querySelector('.skel-title') && r.querySelector('.skel-meta')
				);
				return shaped || 'skeleton rows lack the two-line result shape';
			}
		},
		{
			id: 'row-subtitles',
			description:
				'a row shows its summary, else its alternate name; a row with neither has no subtitle element',
			onlyFixtures: ['subtitles'],
			check: ({ root }) => {
				const rows = [...root.querySelectorAll('.rows .row')];
				if (rows.length !== subtitledResults.length) return `saw ${rows.length} rows`;
				for (const row of rows) {
					const name = row.querySelector('.name')?.textContent?.trim() ?? '';
					const shown = row.querySelector('.subtitle')?.textContent ?? null;
					if (shown !== SUBTITLES[name]) return `"${name}" subtitle=${JSON.stringify(shown)}`;
				}
				return true;
			}
		},
		{
			id: 'results-rendered',
			description: 'every result item renders as a row, with a correct count and pager',
			onlyFixtures: ['results'],
			check: ({ contract, root, props }) => {
				const items = props.results?.items ?? [];
				if (Number(contract.shown) !== items.length) return `shown=${contract.shown}`;
				const rows = root.querySelectorAll('.rows .row').length;
				if (rows !== items.length) return `expected ${items.length} rows, saw ${rows}`;
				if (!(root.textContent ?? '').includes('1–2 of 5')) return 'count label missing';
				const buttons = root.querySelectorAll('.pager .page-btn');
				if (buttons.length !== 2) return `expected 2 pager buttons, saw ${buttons.length}`;
				const prev = buttons[0] as HTMLButtonElement;
				return prev.disabled || 'previous should be disabled on the first page';
			}
		},
		{
			id: 'version-counts',
			description: 'a grouped row says how many other versions it has; a lone recipe says nothing',
			onlyFixtures: ['grouped-results'],
			check: ({ root }) => {
				const seen = [...root.querySelectorAll('.rows > .row')].map((row) => {
					const toggle = row.querySelector('.versions-toggle');
					return toggle ? `${toggle.textContent?.trim()} ${toggle.getAttribute('aria-expanded')}` : '-';
				});
				if (root.querySelector('.versions')) return 'versions shown before the row is opened';
				if (!root.textContent?.includes('1–3 of 7')) return 'range should count grouped rows';
				return (
					seen.join('|') === '+ 1 other version false|-|+ 2 other versions false' || seen.join('|')
				);
			}
		},
		{
			id: 'versions-open-in-place',
			description: 'an opened row links each other version, with its book and the search context',
			onlyFixtures: ['grouped-open', 'grouped-semantic-open'],
			check: ({ root, contract }) => {
				const first = root.querySelector('.rows > .row');
				if (first?.querySelector('.versions-toggle')?.getAttribute('aria-expanded') !== 'true')
					return 'toggle does not report the open state';
				if (root.querySelectorAll('.versions').length !== 1) return 'other groups opened too';
				const links = first.querySelectorAll('.versions .name');
				const href = links[0]?.getAttribute('href') ?? '';
				if (links.length !== 1 || !href.startsWith('/recipes/g2?')) return `version link=${href}`;
				const context = contract.mode === 'semantic' ? 'semantic' : 'search';
				if (!href.includes(`context=${context}`)) return `version link lost its context: ${href}`;
				return (
					first.querySelector('.versions .source')?.textContent?.includes('Fresh India') ||
					'version does not name its book'
				);
			}
		},
		{
			id: 'new-results-close-groups',
			description: 'a new page or mode starts with every group closed',
			onlyFixtures: ['grouped-next-page', 'grouped-switch-to-ai'],
			check: ({ root, contract, fixture }) => {
				const mode = fixture.id === 'grouped-switch-to-ai' ? 'semantic' : 'keyword';
				if (contract.mode !== mode) return `mode=${contract.mode}`;
				if (!root.querySelector('.versions-toggle')) return 'no grouped rows to check';
				return (
					root.querySelector('.versions, .versions-toggle[aria-expanded="true"]') === null ||
					'a group stayed open'
				);
			}
		},
		{
			id: 'grouped-controls-name-the-book',
			description: 'controls on same-named rows say which book they act on; a lone row is unchanged',
			onlyFixtures: ['grouped-control-names'],
			check: ({ root, props }) => {
				const labels = [...root.querySelectorAll('.rows [aria-label]')].map((el) =>
					el.getAttribute('aria-label')
				);
				const [, lone, naan] = props.results?.items ?? [];
				const names = [
					lone.name,
					...[naan, ...naan.other_versions].map((r) => `${r.name} from ${r.book_title}`)
				];
				for (const name of names)
					for (const label of [`Select ${name}`, `Add ${name} to a list`])
						if (labels.filter((l) => l === label).length !== 1)
							return `expected one control named "${label}"`;
				return true;
			}
		},
		{
			id: 'closed-group-drops-selection',
			description: 'a selected version is let go when its group closes; visible rows stay selected',
			onlyFixtures: ['grouped-select-close'],
			check: ({ root, contract }) => {
				if (root.querySelector('.versions')) return 'group still open';
				return contract.selected === '1' || `selected=${contract.selected}`;
			}
		},
		{
			id: 'row-keyword-links',
			description: 'result-row keyword chips are links to the keyword-filtered recipes list',
			onlyFixtures: ['results'],
			check: ({ root }) => {
				const chip = root.querySelector('.rows .row .chip');
				if (!chip) return 'no result-row keyword chip rendered';
				if (chip.tagName !== 'A')
					return `row chip is <${chip.tagName.toLowerCase()}>, expected <a>`;
				const href = chip.getAttribute('href');
				const want = keywordHref('lentils');
				return href === want || `row chip href=${href} expected ${want}`;
			}
		},
		{
			id: 'row-keyword-narrows',
			description: 'clicking a result-row keyword adds it to the active keyword filters',
			onlyFixtures: ['narrow-by-row'],
			check: ({ contract }) =>
				contract.keywords.split('|').includes('lentils') || `keywords=${contract.keywords}`
		},
		{
			id: 'no-results-state',
			description: 'a matchless query is active but shows the no-results message',
			onlyFixtures: ['no-results'],
			check: ({ contract, root }) =>
				(contract.status === 'empty' &&
					contract.active === 'true' &&
					contract.shown === '0' &&
					(root.textContent ?? '').includes('No recipes match')) ||
				`status=${contract.status} active=${contract.active} shown=${contract.shown}`
		},
		{
			id: 'keyword-pressed',
			description: 'a selected chip is aria-pressed and recorded in the contract',
			onlyFixtures: ['keyword-selected'],
			check: ({ contract, root }) => {
				if (contract.keywords !== 'quick') return `keywords=${contract.keywords}`;
				if (contract.active !== 'true') return `active=${contract.active}`;
				const pressed = [...root.querySelectorAll('.chip')].find(
					(c) => c.getAttribute('aria-pressed') === 'true'
				);
				return pressed?.textContent?.includes('quick') || 'no pressed chip for "quick"';
			}
		},
		{
			id: 'facet-pins-selected',
			description: 'a selected keyword absent from the facets is pinned first and pressed',
			onlyFixtures: ['facet-narrowed'],
			check: ({ contract, root }) => {
				if (contract.chips !== 'quick|weeknight|one-pot') return `chips=${contract.chips}`;
				const all = [...root.querySelectorAll('.chip')];
				const first = all[0];
				if (first?.getAttribute('aria-pressed') !== 'true') return 'pinned chip not pressed';
				if (!first?.textContent?.includes('quick')) return 'first chip is not "quick"';
				const facetPressed = all.slice(1).some((c) => c.getAttribute('aria-pressed') === 'true');
				return !facetPressed || 'a facet chip is pressed but should not be';
			}
		},
		{
			id: 'clears-selection',
			description: 'clicking clear empties the selection and deactivates the keyword filter',
			onlyFixtures: ['clear-selection'],
			check: ({ contract, root }) => {
				if (contract.keywords !== '') return `keywords=${contract.keywords}`;
				const pressed = [...root.querySelectorAll('.chip')].some(
					(c) => c.getAttribute('aria-pressed') === 'true'
				);
				if (pressed) return 'a chip is still pressed after clear';
				return root.querySelector('.clear-kw') === null || 'clear button should disappear';
			}
		},
		{
			id: 'query-echoes',
			description: 'typing updates the query contract and activates the search',
			onlyFixtures: ['type-query'],
			check: ({ contract }) =>
				(contract.query === 'anchovy' && contract.active === 'true') ||
				`query=${contract.query} active=${contract.active}`
		},
		{
			id: 'chip-toggles',
			description: 'clicking the first chip selects "quick" and presses it',
			onlyFixtures: ['toggle-chip'],
			check: ({ contract, root }) => {
				if (contract.keywords !== 'quick') return `keywords=${contract.keywords}`;
				const first = root.querySelector('.chip');
				return first?.getAttribute('aria-pressed') === 'true' || 'first chip not pressed';
			}
		},
		{
			id: 'long-name-rendered',
			description: 'the overlong name renders in full as a single row',
			onlyFixtures: ['long-name'],
			check: ({ root, props }) => {
				const rows = root.querySelectorAll('.rows .row').length;
				if (rows !== 1) return `expected 1 row, saw ${rows}`;
				const name = root.querySelector('.rows .name')?.textContent?.trim() ?? '';
				return name === props.results?.items[0].name || `name not rendered in full: ${name}`;
			}
		},
		{
			id: 'semantic-results-rendered',
			description: 'semantic results render as ranked rows with no pager',
			onlyFixtures: ['semantic-results'],
			check: ({ contract, root, props }) => {
				if (contract.mode !== 'semantic') return `mode=${contract.mode}`;
				const items = props.results?.items ?? [];
				const rows = root.querySelectorAll('.rows .row').length;
				if (rows !== items.length) return `expected ${items.length} rows, saw ${rows}`;
				if (!(root.textContent ?? '').includes('most relevant first'))
					return 'relevance label missing';
				return root.querySelector('.pager') === null || 'semantic results must not paginate';
			}
		},
		{
			id: 'semantic-unavailable-message',
			description: 'an unavailable semantic search says so rather than implying no matches',
			onlyFixtures: ['semantic-unavailable'],
			check: ({ contract, root }) => {
				if (contract.mode !== 'semantic') return `mode=${contract.mode}`;
				if (contract.available !== 'false') return `available=${contract.available}`;
				return (root.textContent ?? '').includes('AI provider') || 'no unavailable message shown';
			}
		},
		{
			id: 'ai-switches-mode',
			description: 'pressing the AI-search button after typing puts the box in semantic mode',
			onlyFixtures: ['switch-to-ai'],
			check: ({ contract }) =>
				(contract.mode === 'semantic' && contract.query === 'something warming') ||
				`mode=${contract.mode} query=${contract.query}`
		},
		{
			id: 'select-mode-rows',
			description: 'select mode reports itself and puts a checkbox on every result row',
			onlyFixtures: ['select-mode'],
			check: ({ contract, root }) => {
				if (contract['select-mode'] !== 'true') return `select-mode=${contract['select-mode']}`;
				const rows = root.querySelectorAll('.rows .row').length;
				const boxes = root.querySelectorAll('.rows .row input.select').length;
				if (boxes !== rows) return `${boxes} checkboxes for ${rows} rows`;
				return (
					root.querySelector('[data-verify-unit="selection-bar"]') !== null ||
					'selection bar missing in select mode'
				);
			}
		},
		{
			id: 'no-checkboxes-out-of-mode',
			description: 'outside select mode no result row exposes a checkbox',
			onlyFixtures: ['results'],
			check: ({ root }) =>
				root.querySelectorAll('.rows .row input.select').length === 0 ||
				'checkboxes rendered outside select mode'
		},
		{
			id: 'fresh-search-clears-selection',
			description: 'a fresh search empties the selection while staying in select mode',
			onlyFixtures: ['select-clears-on-search'],
			check: ({ contract }) => {
				if (contract['select-mode'] !== 'true') return `select-mode=${contract['select-mode']}`;
				return contract.selected === '0' || `selected=${contract.selected}`;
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
