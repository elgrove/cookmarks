<script module lang="ts">
	import type {
		KeywordSummary,
		RecipeSearchResult,
		RecipeSearchResults,
		RecipeSummary,
		SearchCriteria,
		SortKey
	} from '$lib/api/recipes';
	import type { ListMembership } from '$lib/api/lists';
	import type { RowPickerHook } from './RecipeRow.svelte';

	export type SearchStatus = 'resting' | 'loading' | 'results' | 'empty' | 'error';
	// Which search the box last ran. Keyword = literal match shaped by the filters;
	// semantic = ranked by meaning, with the filters set aside.
	export type SearchMode = 'keyword' | 'semantic';

	/** The selection bar's lists + bulk callbacks — the route owns the IO. */
	export type SelectionTools = {
		lists: ListMembership[];
		onAdd: (listId: string, recipeIds: string[]) => void;
		onCreate: (name: string, recipeIds: string[]) => void;
	};

	export type RecipesSearchProps = {
		status?: SearchStatus;
		mode?: SearchMode;
		results?: RecipeSearchResults;
		// False when semantic search can't run (no embedding-capable provider): the
		// results area says so instead of implying nothing matched.
		semanticAvailable?: boolean;
		/** Result size the AI search ran with, so the recipe pager reproduces it. */
		semanticLimit?: number;
		keywords?: KeywordSummary[];
		keywordMetadata?: KeywordSummary[];
		lists?: { id: string; name: string }[];
		lookupError?: string;
		lookupLoading?: boolean;
		searchError?: string;
		books?: { id: string; title: string }[];
		criteria?: SearchCriteria;
		onSearch?: (criteria: SearchCriteria) => void;
		onSemanticSearch?: (query: string) => void;
		/** Enables select mode over the results. */
		selection?: SelectionTools;
		/** Switches on the per-row add-to-list picker. */
		listPicker?: RowPickerHook;
	};
</script>

<script lang="ts">
	import { tick } from 'svelte';
	import RecipeRow from './RecipeRow.svelte';
	import AdvancedRecipeSearch from './AdvancedRecipeSearch.svelte';
	import {
		emptyFilters,
		ruleLabel,
		categoryLabels,
		type RecipeFilters
	} from '$lib/api/recipe-filters';
	import SelectionBar from './SelectionBar.svelte';
	import { searchContextQuery } from '$lib/api/recipes';
	import { cleanTitle } from '$lib/title';

	let {
		status = 'resting',
		mode = 'keyword',
		results = { total: 0, items: [], facets: [] },
		semanticAvailable = true,
		semanticLimit = 30,
		keywords = [],
		keywordMetadata = [],
		lists = [],
		lookupError = '',
		lookupLoading = false,
		searchError = '',
		books = [],
		criteria = {},
		onSearch,
		onSemanticSearch,
		selection,
		listPicker
	}: RecipesSearchProps = $props();

	const isShuffled = (key: SortKey) => key === 'random' || key === 'relevance';

	const sortOptions: { key: SortKey; label: string }[] = [
		{ key: 'relevance', label: 'Best match' },
		{ key: 'random', label: 'Random' },
		{ key: 'name', label: 'Name A–Z' },
		{ key: 'recent', label: 'Recently added' },
		{ key: 'book', label: 'Book order' }
	];

	// The component owns the live criteria so it stays interactive in isolation
	// (the route feeds results/status back in; this drives the controls' state).
	// Seeded once from the incoming criteria; the route owns it thereafter.
	// svelte-ignore state_referenced_locally
	const seed: SearchCriteria = criteria;
	const limit = seed.limit ?? 30;
	let query = $state(seed.q ?? '');
	let selected = $state<string[]>(seed.keywords ?? []);
	let advanced = $state<RecipeFilters>(seed.filters ?? emptyFilters());
	let advancedOpen = $state(false);
	let advancedTrigger = $state<HTMLButtonElement>();
	let advancedLabel = $derived(
		advanced.rules.length
			? `Advanced search (${advanced.rules.length} active)`
			: 'Advanced search'
	);
	async function closeAdvanced() {
		advancedOpen = false;
		await tick();
		advancedTrigger?.focus();
	}
	function applyAdvanced(filters: RecipeFilters) {
		advanced = filters;
		closeAdvanced();
		clearTimeout(debounce);
		emitKeyword();
	}
	function removeRule(index: number) {
		advanced = { ...advanced, rules: advanced.rules.filter((_, i) => i !== index) };
		clearTimeout(debounce);
		emitKeyword();
	}
	let bookId = $state(seed.bookId ?? '');
	let author = $state(seed.author ?? '');
	let sort = $state<SortKey>(seed.sort ?? 'relevance');
	let offset = $state(seed.offset ?? 0);
	// The active search mode is live in the box (a button press flips it); seeded
	// from the prop so a restored ?mode=idea URL opens in semantic mode.
	// svelte-ignore state_referenced_locally
	let searchMode = $state<SearchMode>(mode);

	// Random sort is seeded so a result set keeps its order across pagination; a
	// fresh seed is minted each time a *new* search starts (not on prev/next).
	let randomSeed = seed.seed ?? 0;

	let active = $derived(
		Boolean(query.trim() || selected.length || bookId || author || advanced.rules.length)
	);
	let isSemantic = $derived(searchMode === 'semantic');

	// Selection mode: local to this surface, cleared whenever the row set changes
	// (a new search, a chip, a filter, prev/next — they all route through
	// emitKeyword / runSemantic).
	let selectMode = $state(false);
	let selectedRows = $state<string[]>([]);

	function toggleSelectMode(): void {
		selectMode = !selectMode;
		if (!selectMode) selectedRows = [];
	}

	function toggleRow(id: string, on: boolean): void {
		selectedRows = on ? [...selectedRows, id] : selectedRows.filter((r) => r !== id);
	}

	// Rows opened to show their other versions. Selection covers the rows on screen,
	// so closing a group also lets go of the versions selected in it.
	let openGroups = $state<string[]>([]);
	let visibleRows = $derived(
		results.items.flatMap((r) => [
			r.id,
			...(openGroups.includes(r.id) ? r.other_versions.map((v) => v.id) : [])
		])
	);

	function toggleVersions(r: RecipeSearchResult): void {
		if (openGroups.includes(r.id)) {
			openGroups = openGroups.filter((id) => id !== r.id);
			selectedRows = selectedRows.filter((id) => !r.other_versions.some((v) => v.id === id));
		} else {
			openGroups = [...openGroups, r.id];
		}
	}

	// A new result set starts with nothing selected and every group closed.
	function resetRows(): void {
		selectedRows = [];
		openGroups = [];
	}

	// Mobile collapses the sort/keyword controls behind a "Filters"
	// disclosure to save vertical space; the count keeps applied filters visible
	// while collapsed. Desktop shows everything and ignores `filtersOpen` (CSS).
	let filtersOpen = $state(false);
	let activeFilterCount = $derived(
		(bookId ? 1 : 0) + (author ? 1 : 0) + selected.length + advanced.rules.length
	);

	// A concise placeholder on narrow screens — the full prompt overflows the box
	// once the magnifier + AI buttons claim their width.
	let narrow = $state(false);
	$effect(() => {
		if (typeof window === 'undefined' || !window.matchMedia) return;
		const mq = window.matchMedia('(max-width: 560px)');
		const sync = () => (narrow = mq.matches);
		sync();
		mq.addEventListener('change', sync);
		return () => mq.removeEventListener('change', sync);
	});
	let placeholder = $derived(
		narrow ? 'Search recipes…' : 'Search recipes, or describe a dish…'
	);

	// Carried into each result's link so the recipe page's prev/next follow this
	// exact search (keyword filters + sort + seed). An AI search is ordered by
	// relevance instead, and reproduced from its query and result size.
	let contextQuery = $derived(
		searchContextQuery({
			q: query,
			keywords: selected,
			filters: advanced,
			bookId: bookId || undefined,
			author: author || undefined,
			sort,
			seed: isShuffled(sort) ? randomSeed : undefined
		})
	);

	let semanticContextQuery = $derived(
		new URLSearchParams({
			context: 'semantic',
			q: query.trim(),
			limit: String(semanticLimit)
		}).toString()
	);

	// The chips shown: selected keywords pinned first (so they stay deselectable
	// even when they drop out of the facets), then the co-occurrence facets. A
	// pinned chip has no count — it's already chosen, every result carries it.
	const CHIP_CAP = 50;

	// Keep each keyword's pastel stable across result ordering and page reloads.
	function pastelFor(name: string): number {
		let hash = 0;
		for (const character of name) hash = (Math.imul(hash, 31) + character.codePointAt(0)!) | 0;
		return (hash >>> 0) % 10;
	}
	type DisplayChip = { name: string; count: number | null; category?: KeywordSummary['category'] };
	let chips = $derived.by<DisplayChip[]>(() => {
		const pinned = selected.map((name) => ({
			name,
			count: null,
			category:
				keywordMetadata.find((k) => k.name === name)?.category ??
				keywords.find((k) => k.name === name)?.category
		}));
		const room = Math.max(0, CHIP_CAP - pinned.length);
		const facets = keywords
			.filter((k) => !selected.includes(k.name))
			.slice(0, room)
			.map((k) => ({ name: k.name, count: k.recipe_count, category: k.category }));
		return [...pinned, ...facets];
	});

	// Clamp the chips to at most CHIP_LINES rows. Chips are variable-width, so we
	// render them all and measure: overflow rows are clipped away and made inert
	// (out of tab order / the a11y tree). With no layout (jsdom/SSR) nothing is
	// measured and everything shows.
	const CHIP_LINES = 4;
	let chipsEl = $state<HTMLUListElement>();
	let clampHeight = $state<number | null>(null);

	function clampChips(): void {
		const ul = chipsEl;
		if (!ul) return;
		const lis = [...ul.querySelectorAll<HTMLLIElement>(':scope > li')];
		if (selected.length) {
			lis.forEach((li) => {
				li.inert = false;
			});
			clampHeight = null;
			return;
		}
		if (!lis.length) {
			clampHeight = null;
			return;
		}
		const top = ul.getBoundingClientRect().top;
		const rowTops: number[] = [];
		const liTops = lis.map((li) => {
			const t = Math.round(li.getBoundingClientRect().top - top);
			if (!rowTops.some((r) => Math.abs(r - t) < 2)) rowTops.push(t);
			return t;
		});
		rowTops.sort((a, b) => a - b);
		let firstHidden = lis.length;
		if (rowTops.length > CHIP_LINES) {
			const cut = rowTops[CHIP_LINES];
			const idx = liTops.findIndex((t) => t >= cut - 1);
			if (idx !== -1) firstHidden = idx;
		}
		let visibleBottom = 0;
		lis.forEach((li, i) => {
			const hidden = i >= firstHidden;
			li.inert = hidden;
			if (!hidden) {
				visibleBottom = Math.max(
					visibleBottom,
					Math.round(li.getBoundingClientRect().bottom - top)
				);
			}
		});
		clampHeight = firstHidden < lis.length ? visibleBottom : null;
	}

	$effect(() => {
		chips; // re-clamp whenever the chip set changes
		filtersOpen; // ...and when the mobile filter panel reveals the chips
		clampChips();
	});

	$effect(() => {
		const ul = chipsEl;
		if (!ul || typeof ResizeObserver === 'undefined') return;
		let lastWidth = -1;
		const ro = new ResizeObserver((entries) => {
			const width = entries[0].contentRect.width;
			if (Math.abs(width - lastWidth) < 0.5) return; // ignore our own height changes
			lastWidth = width;
			clampChips();
		});
		ro.observe(ul);
		return () => ro.disconnect();
	});

	$effect(() => {
		// Chips reflow once the mono font loads — re-measure then.
		if (typeof document !== 'undefined' && document.fonts) {
			void document.fonts.ready.then(() => clampChips());
		}
	});

	let rangeStart = $derived(results.items.length ? offset + 1 : 0);
	let rangeEnd = $derived(offset + results.items.length);
	let canPrev = $derived(offset > 0);
	let canNext = $derived(offset + limit < results.total);

	// Run the keyword search. Any keyword-side interaction (typing, a chip, a
	// filter, the magnifier) routes through here and switches the box to keyword
	// mode, so the filters always describe what's on screen.
	function emitKeyword(resetOffset = true): void {
		resetRows();
		searchMode = 'keyword';
		if (resetOffset) {
			offset = 0;
			// New search → reshuffle. Pagination (resetOffset=false) keeps the seed
			// so the user pages through one stable random ordering.
			if (isShuffled(sort)) randomSeed = Math.floor(Math.random() * 2_000_000_000) + 1;
		}
		onSearch?.({
			q: query,
			keywords: selected,
			filters: advanced,
			bookId: bookId || undefined,
			author: author || undefined,
			sort,
			seed: isShuffled(sort) ? randomSeed : undefined,
			limit,
			offset
		});
	}

	// Run the semantic search on the current text — the only path into semantic
	// mode (the lightbulb / Enter-on-the-idea side). Disabled while the box is empty.
	function runSemantic(): void {
		if (!query.trim()) return;
		resetRows();
		// Cancel any pending debounced keyword search from earlier typing.
		clearTimeout(debounce);
		searchMode = 'semantic';
		onSemanticSearch?.(query.trim());
	}

	let debounce: ReturnType<typeof setTimeout>;
	function onQueryInput(value: string): void {
		query = value;
		clearTimeout(debounce);
		// Typing is the live keyword search; semantic is always an explicit press.
		debounce = setTimeout(() => emitKeyword(), 250);
	}

	function onSearchKeydown(e: KeyboardEvent): void {
		if (e.key === 'Enter') {
			e.preventDefault();
			clearTimeout(debounce);
			emitKeyword();
		}
	}

	function clearSearch(): void {
		query = '';
		clearTimeout(debounce);
		emitKeyword();
	}

	function toggleKeyword(name: string): void {
		selected = selected.includes(name) ? selected.filter((k) => k !== name) : [...selected, name];
		emitKeyword();
	}

	// Clicking a keyword on a result row narrows the active search by adding it
	// (never removes — an already-applied keyword is a no-op, since every result
	// already carries it).
	function narrowByKeyword(name: string): void {
		if (selected.includes(name)) return;
		selected = [...selected, name];
		emitKeyword();
	}

	function clearKeywords(): void {
		if (!selected.length) return;
		selected = [];
		emitKeyword();
	}

	function prev(): void {
		offset = Math.max(0, offset - limit);
		emitKeyword(false);
	}
	function next(): void {
		offset = offset + limit;
		emitKeyword(false);
	}
</script>

{#snippet resultRow(r: RecipeSummary, group?: RecipeSearchResult)}
	<RecipeRow
		id={r.id}
		name={r.name}
		alternateName={r.alternate_name}
		summary={r.summary}
		bookId={r.book_id}
		bookTitle={r.book_title}
		bookAuthor={r.book_author}
		keywords={r.keywords}
		contextQuery={isSemantic ? semanticContextQuery : contextQuery}
		onKeyword={narrowByKeyword}
		{listPicker}
		selectable={selectMode}
		selected={selectedRows.includes(r.id)}
		onSelect={(on) => toggleRow(r.id, on)}
		inGroup={!group || group.other_versions.length > 0}
		versionCount={group?.other_versions.length}
		versionsOpen={openGroups.includes(r.id)}
		onToggleVersions={() => group && toggleVersions(group)}
	>
		{#snippet versions()}
			{#each group?.other_versions ?? [] as version (version.id)}
				{@render resultRow(version)}
			{/each}
		{/snippet}
	</RecipeRow>
{/snippet}

<section
	class="search"
	data-verify-unit="recipes-search"
	data-verify-status={status}
	data-verify-mode={searchMode}
	data-verify-resting={status === 'resting' ? 'true' : 'false'}
	data-verify-active={active ? 'true' : 'false'}
	data-verify-available={semanticAvailable ? 'true' : 'false'}
	data-verify-total={results.total}
	data-verify-shown={results.items.length}
	data-verify-query={query}
	data-verify-rules={JSON.stringify(advanced.rules)}
	data-verify-match={advanced.match}
	data-verify-modal-open={String(advancedOpen)}
	data-verify-keywords={selected.join('|')}
	data-verify-chips={chips.map((c) => c.name).join('|')}
	data-verify-book={bookId}
	data-verify-author={author}
	data-verify-sort={sort}
	data-verify-select-mode={selectMode ? 'true' : 'false'}
	data-verify-selected={selectedRows.length}
>
	<header class="head">
		<h1 class="display">Recipes</h1>
	</header>

	<div class="searchrow">
		<input
			type="search"
			class="search-input"
			{placeholder}
			aria-label="Search recipes"
			value={query}
			oninput={(e) => onQueryInput(e.currentTarget.value)}
			onkeydown={onSearchKeydown}
		/>
		{#if query}
			<button class="clear" aria-label="Clear search" onclick={clearSearch}>×</button>
		{/if}
		<button
			class="iconbtn ib-search"
			type="button"
			aria-label="Search"
			title="Search"
			onclick={() => emitKeyword()}
		>
			<svg
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="1.8"
				stroke-linecap="round"
				stroke-linejoin="round"
				aria-hidden="true"
				><circle cx="11" cy="11" r="7.5" /><line x1="16.8" y1="16.8" x2="21" y2="21" /></svg
			>
			<span class="btn-text" aria-hidden="true">Search</span>
		</button>
		<button
			class="iconbtn ib-ai"
			type="button"
			aria-label="Ask the library"
			title="Ask the library — describe a dish"
			onclick={runSemantic}
		>
			<svg
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="1.8"
				stroke-linecap="round"
				stroke-linejoin="round"
				aria-hidden="true"
				><path
					d="M12 3l1.9 5.8a2 2 0 0 0 1.3 1.3L21 12l-5.8 1.9a2 2 0 0 0-1.3 1.3L12 21l-1.9-5.8a2 2 0 0 0-1.3-1.3L3 12l5.8-1.9a2 2 0 0 0 1.3-1.3L12 3Z"
				/></svg
			>
		</button>
		<button
			class="iconbtn advanced-trigger"
			type="button"
			aria-label={advancedLabel}
			title={advancedLabel}
			bind:this={advancedTrigger}
			onclick={() => {
				advancedOpen = true;
			}}
		>
			<svg
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="1.8"
				stroke-linecap="round"
				stroke-linejoin="round"
				aria-hidden="true"
				><path d="M3 7h9M18 7h3M3 17h3M12 17h9" /><circle cx="15" cy="7" r="3" /><circle
					cx="9"
					cy="17"
					r="3"
				/></svg
			>
			{#if advanced.rules.length}
				<span class="rule-count" aria-hidden="true">{advanced.rules.length}</span>
			{/if}
		</button>
	</div>

	<button
		class="filters-toggle"
		class:dimmed={isSemantic}
		type="button"
		aria-expanded={filtersOpen}
		onclick={() => (filtersOpen = !filtersOpen)}
	>
		<span class="ft-label"
			>Filters{#if activeFilterCount}<span class="ft-count">{activeFilterCount}</span>{/if}</span
		>
		<svg
			class="ft-chev"
			class:open={filtersOpen}
			viewBox="0 0 10 7"
			aria-hidden="true"
			fill="none"
			stroke="currentColor"
			stroke-width="1.5"><path d="M1 1.5l4 4 4-4" /></svg
		>
	</button>

	<div class="filter-panel" class:open={filtersOpen}>
		<div class="filters" class:dimmed={isSemantic}>
			<label class="filter">
				<span class="label">Sort</span>
				<select
					class="select"
					aria-label="Sort recipes"
					value={sort}
					oninput={(e) => {
						sort = e.currentTarget.value as SortKey;
						emitKeyword();
					}}
				>
					{#each sortOptions as opt (opt.key)}
						<option value={opt.key}>{opt.label}</option>
					{/each}
				</select>
			</label>
		</div>

		{#if advanced.rules.length || bookId || author}
			<div class="advanced-controls">
				{#if isSemantic && advanced.rules.length}<p class="label">
						Advanced rules are paused during semantic search. Apply filters to use normal search.
					</p>{/if}
				{#if bookId || author}
					<ul class="applied-rules" aria-label="Filters from this search link">
						{#if bookId}<li>
								<span
									>Book: {cleanTitle(
										books.find((book) => book.id === bookId)?.title ?? 'Unavailable book'
									)}</span
								><button
									type="button"
									aria-label="Remove book filter"
									onclick={() => {
										bookId = '';
										emitKeyword();
									}}>×</button
								>
							</li>{/if}
						{#if author}<li>
								<span>Author: {author}</span><button
									type="button"
									aria-label="Remove author filter"
									onclick={() => {
										author = '';
										emitKeyword();
									}}>×</button
								>
							</li>{/if}
					</ul>
				{/if}
				{#if advanced.rules.length}
					<p class="label">
						Match {advanced.match} advanced rules · also match search and keyword chips
					</p>
					<ul class="applied-rules" aria-label="Applied advanced filters">
						{#each advanced.rules as rule, index}<li>
								<span>{ruleLabel(rule, books, lists)}</span><button
									type="button"
									aria-label={`Remove advanced rule ${index + 1}`}
									onclick={() => removeRule(index)}>×</button
								>
							</li>{/each}
					</ul>
				{/if}
			</div>
		{/if}
		{#if chips.length}
			<section class="keywords" class:dimmed={isSemantic}>
				<div class="keywords-head">
					<p class="label kw-label">Keywords</p>
					{#if selected.length}
						<button class="clear-kw" onclick={clearKeywords}>
							Clear selection ({selected.length})
						</button>
					{/if}
				</div>
				<ul
					class="chips"
					class:clamped={clampHeight != null}
					style:max-height={clampHeight != null ? `${clampHeight}px` : null}
					bind:this={chipsEl}
					aria-label="Filter by keyword"
				>
					{#each chips as chip (chip.name)}
						<li>
							<button
								class="chip"
								class:on={selected.includes(chip.name)}
								data-category={chip.category ?? 'none'}
								data-pastel={['cuisine_region', 'course', 'method', 'key_ingredient'].includes(
									chip.category ?? ''
								)
									? undefined
									: pastelFor(chip.name)}
								aria-label={`${chip.name} · ${categoryLabels[chip.category ?? ''] ?? 'Other keywords'}${chip.count !== null ? ` · ${chip.count} recipes` : ''}`}
								aria-pressed={selected.includes(chip.name)}
								onclick={() => toggleKeyword(chip.name)}
							>
								{chip.name}{#if chip.count !== null}<span class="chip-count">{chip.count}</span
									>{/if}
							</button>
						</li>
					{/each}
				</ul>
			</section>
		{/if}
	</div>

	<div class="results" aria-busy={status === 'loading'}>
		{#if status === 'loading'}
			<!-- Same geometry as the result view (count line + two-line rows) so the
			     swap from resting/loading to results barely moves the page. MY-178: the
			     desktop audit measured CLS 0.962 on this transition. -->
			<ul class="skeleton" aria-hidden="true">
				<li class="skel-count"></li>
				{#each Array(6) as _, i (i)}
					<li class="skel-row"><span class="skel-title"></span><span class="skel-meta"></span></li>
				{/each}
			</ul>
		{:else if status === 'error'}
			<p class="state">{searchError || 'Couldn’t run the search. Try again.'}</p>
		{:else if isSemantic && !semanticAvailable}
			<p class="state">Semantic search needs an AI provider configured.</p>
		{:else if status === 'resting'}
			<!-- Empty until a query: the controls above are the whole prompt. -->
		{:else if results.items.length === 0}
			<p class="state">
				{isSemantic ? 'No recipes match your description.' : 'No recipes match your search.'}
			</p>
		{:else}
			<div class="results-head">
				<p class="count mono">
					{#if isSemantic}
						{results.total} {results.total === 1 ? 'result' : 'results'} · most relevant first
					{:else}
						{rangeStart}–{rangeEnd} of {results.total}
					{/if}
				</p>
				{#if selection}
					<button
						class="select-toggle"
						type="button"
						aria-pressed={selectMode}
						onclick={toggleSelectMode}
					>
						Select
					</button>
				{/if}
			</div>
			{#if selection && selectMode}
				<SelectionBar
					count={selectedRows.length}
					total={visibleRows.length}
					allSelected={visibleRows.length > 0 && selectedRows.length === visibleRows.length}
					lists={selection.lists}
					onSelectAll={() => (selectedRows = visibleRows)}
					onClear={() => (selectedRows = [])}
					onAdd={(listId) => selection?.onAdd(listId, selectedRows)}
					onCreate={(name) => selection?.onCreate(name, selectedRows)}
				/>
			{/if}
			<ul class="rows">
				{#each results.items as r (r.id)}
					{@render resultRow(r, r)}
				{/each}
			</ul>
			{#if !isSemantic && (canPrev || canNext)}
				<nav class="pager" aria-label="Pagination">
					<button class="page-btn" disabled={!canPrev} onclick={prev}>← Previous</button>
					<button class="page-btn" disabled={!canNext} onclick={next}>Next →</button>
				</nav>
			{/if}
		{/if}
	</div>
</section>

<AdvancedRecipeSearch
	open={advancedOpen}
	filters={advanced}
	{books}
	{lists}
	{lookupLoading}
	{lookupError}
	onApply={applyAdvanced}
	onClose={closeAdvanced}
/>

<style>
	.advanced-controls {
		margin: 0 0 1.5rem;
	}
	.applied-rules {
		list-style: none;
		padding: 0;
		display: flex;
		flex-wrap: wrap;
		gap: 0.5rem;
	}
	.applied-rules li {
		display: flex;
		align-items: center;
		gap: 0.5rem;
		border: 1px solid var(--line-strong);
		padding: 0.35rem 0.5rem;
		font-family: var(--f-mono);
		font-size: 0.7rem;
		max-width: 100%;
		overflow-wrap: anywhere;
	}
	.applied-rules button {
		border: 0;
		color: var(--ink);
		background: transparent;
		cursor: pointer;
		font-size: 1rem;
	}
	.chip[data-category] {
		background: var(--category-bg, transparent);
		color: var(--category-ink, var(--muted));
		border-color: var(--line);
	}
	.chip[data-category] .chip-count {
		color: inherit;
		opacity: 0.8;
	}
	.chip.on[data-category] {
		background: var(--accent);
		color: white;
		border-color: var(--accent);
	}
	.advanced-trigger:focus-visible,
	.applied-rules button:focus-visible {
		outline: 2px solid var(--accent);
		outline-offset: 3px;
	}

	.search {
		max-width: var(--max-w);
		margin: 0 auto;
		padding: var(--page-pt) var(--page-h) 5rem;
	}

	.head {
		margin-bottom: 1.75rem;
	}

	.display {
		font-family: var(--f-grotesk);
		font-weight: 700;
		font-size: clamp(1.8rem, 4vw, 2.4rem);
		line-height: 1.05;
		letter-spacing: -0.02em;
		margin: 0.2rem 0 0;
	}

	/* One box, a labelled search trigger, then two icon-only controls: spark
	   (ask the library) and sliders (advanced search). */
	.searchrow {
		display: flex;
		align-items: stretch;
		gap: 0.65rem;
		margin-bottom: 1.4rem;
	}

	.search-input {
		flex: 1 1 auto;
		min-width: 0;
		font-family: var(--f-grotesk);
		font-size: 1rem;
		color: var(--ink);
		background: var(--card);
		border: 1px solid var(--ink);
		padding: 0.7rem 0.9rem;
		transition: border-color 0.18s var(--ease-out);
	}

	.search-input::placeholder {
		color: var(--faint);
	}

	/* Hide the native clear affordance — we render our own. */
	.search-input::-webkit-search-cancel-button {
		-webkit-appearance: none;
		appearance: none;
	}

	.search-input:focus-visible {
		border-color: var(--accent);
	}

	.clear {
		flex: none;
		display: flex;
		align-items: center;
		background: none;
		border: none;
		cursor: pointer;
		color: var(--muted);
		font-size: 1.2rem;
		line-height: 1;
		/* The touch target reaches into the row's gaps without moving its neighbours. */
		padding: 0 0.65rem;
		margin: 0 -0.4rem;
	}

	.clear:hover {
		color: var(--accent-deep);
	}

	.iconbtn {
		flex: none;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		gap: 0.55rem;
		padding: 0 1.1rem;
		font-family: var(--f-mono);
		font-size: 0.72rem;
		letter-spacing: 0.08em;
		text-transform: uppercase;
		cursor: pointer;
		transition:
			background 0.18s var(--ease-out),
			border-color 0.18s var(--ease-out),
			color 0.18s var(--ease-out),
			opacity 0.18s var(--ease-out);
	}

	.iconbtn svg {
		display: block;
		width: 0.95rem;
		height: 0.95rem;
	}

	.ib-search {
		background: var(--accent);
		color: var(--bg);
		border: 1px solid var(--accent);
	}

	.ib-search:hover {
		background: var(--accent-deep);
		border-color: var(--accent-deep);
	}

	.ib-ai,
	.advanced-trigger {
		width: 2.85rem;
		padding: 0;
		background: var(--card);
		color: var(--ink);
		border: 1px solid var(--ink);
	}

	.ib-ai:hover,
	.advanced-trigger:hover {
		background: var(--chip-accent);
	}

	/* Active-rule count, pinned to the corner so the button stays square. */
	.advanced-trigger {
		position: relative;
	}

	.rule-count {
		position: absolute;
		top: -0.45rem;
		right: -0.45rem;
		display: grid;
		place-items: center;
		min-width: 1.1rem;
		height: 1.1rem;
		padding: 0 0.25rem;
		background: var(--accent);
		color: var(--bg);
		font-size: 0.66rem;
		letter-spacing: 0;
	}

	/* In semantic mode the keyword filters don't shape the results — fade them back
	   so that reads, while leaving them live (touching one returns to keyword). */
	.dimmed {
		opacity: 0.45;
		transition: opacity 0.18s var(--ease-out);
	}

	/* Filters disclosure. Desktop: the toggle is hidden and the panel is
	   display:contents (invisible to layout — controls flow exactly as before).
	   Mobile (≤760): the toggle appears and the panel collapses behind it. */
	.filters-toggle {
		display: none;
	}

	.filter-panel {
		display: contents;
	}

	.filters {
		display: flex;
		flex-wrap: wrap;
		gap: 1rem 1.5rem;
		margin-bottom: 1.25rem;
	}

	.filter {
		display: inline-flex;
		align-items: center;
		gap: 0.55rem;
	}

	.select {
		font-family: var(--f-mono);
		font-size: 0.76rem;
		letter-spacing: 0.04em;
		color: var(--ink);
		background-color: var(--card);
		border: 1px solid var(--ink);
		padding: 0.45rem 1.9rem 0.45rem 0.7rem;
		cursor: pointer;
		max-width: 16rem;
		appearance: none;
		background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='10' height='7' viewBox='0 0 10 7'%3E%3Cpath d='M1 1.5l4 4 4-4' fill='none' stroke='%236f6d5c' stroke-width='1.5'/%3E%3C/svg%3E");
		background-repeat: no-repeat;
		background-position: right 0.65rem center;
	}

	.keywords {
		margin: 0 0 2.5rem;
		padding: 1.1rem 0 0;
		border-top: var(--rule);
	}

	.keywords-head {
		display: flex;
		align-items: baseline;
		justify-content: space-between;
		gap: 1rem;
		margin-bottom: 1rem;
	}

	/* A touch larger and darker than the standard control label — the keyword
	   facets are the primary way to explore the archive, so they lead. */
	.kw-label {
		font-size: 0.8rem;
		letter-spacing: 0.1em;
		color: var(--ink);
	}

	.clear-kw {
		font-family: var(--f-mono);
		font-size: 0.72rem;
		letter-spacing: 0.02em;
		color: var(--muted);
		background: none;
		border: none;
		padding: 0;
		cursor: pointer;
		text-decoration: underline;
		text-underline-offset: 3px;
		transition: color 0.16s var(--ease-out);
	}

	.clear-kw:hover {
		color: var(--accent-deep);
	}

	.chips {
		display: flex;
		flex-wrap: wrap;
		gap: 0.5rem;
		list-style: none;
		margin: 0;
		padding: 0;
	}

	/* Clamped to a fixed number of rows by measurement; overflow chips stay in
	   flow (so they remain measurable) but are clipped and made inert. */
	.chips.clamped {
		overflow: hidden;
	}

	.chip {
		display: inline-flex;
		align-items: center;
		gap: 0.45rem;
		font-family: var(--f-mono);
		font-size: 0.72rem;
		letter-spacing: 0.06em;
		text-transform: uppercase;
		color: var(--ink);
		background: var(--card);
		border: var(--border-strong);
		padding: 0.28rem 0.7rem;
		cursor: pointer;
		transition:
			border-color 0.16s var(--ease-out),
			color 0.16s var(--ease-out),
			background 0.16s var(--ease-out);
	}

	.chip:hover {
		border-color: var(--accent);
		color: var(--ink);
	}

	.chip.on {
		background: var(--accent);
		border-color: var(--accent);
		color: var(--bg);
	}

	.chip-count {
		font-size: 0.64rem;
		color: var(--muted);
	}

	.chip.on .chip-count {
		color: var(--bg);
		opacity: 0.8;
	}

	.count {
		color: var(--muted);
		text-transform: uppercase;
		margin: 0;
	}

	.results-head {
		display: flex;
		align-items: baseline;
		justify-content: space-between;
		gap: 1rem;
		border-bottom: var(--rule);
		padding-bottom: 0.55rem;
	}

	.select-toggle {
		font-family: var(--f-mono);
		font-size: 0.68rem;
		letter-spacing: 0.08em;
		text-transform: uppercase;
		color: var(--ink);
		background: var(--card);
		border: var(--border-strong);
		padding: 0.3rem 0.7rem;
		cursor: pointer;
		transition:
			border-color 0.16s var(--ease-out),
			background 0.16s var(--ease-out),
			color 0.16s var(--ease-out);
	}
	.select-toggle:hover {
		border-color: var(--accent);
	}
	.select-toggle[aria-pressed='true'] {
		background: var(--accent);
		border-color: var(--accent);
		color: var(--bg);
	}

	.rows {
		list-style: none;
		margin: 0;
		padding: 0;
	}

	/* The region keeps its height across resting → loading → results, so the
	   swap does not shove the page (desktop CLS 0.962 in the MY-178 audit). */
	.results {
		min-height: 22rem;
	}

	.state {
		font-family: var(--f-grotesk);
		font-size: 1.1rem;
		line-height: 1.5;
		color: var(--muted);
		max-width: 32rem;
		padding: 2.5rem 0;
		margin: 0;
	}

	.skeleton {
		list-style: none;
		margin: 0;
		padding: 0;
	}

	.skel-count {
		height: 0.8rem;
		width: 12rem;
		margin: 0 0 0.55rem;
		background: var(--bg-warm);
		border-radius: 3px;
		animation: pulse 1.4s var(--ease-out) infinite;
	}

	.skel-row {
		padding: 1rem 0;
		border-bottom: var(--border);
		display: flex;
		flex-direction: column;
		gap: 0.5rem;
		animation: pulse 1.4s var(--ease-out) infinite;
	}
	.skel-title {
		display: block;
		height: 1.1rem;
		width: 62%;
		background: var(--bg-warm);
		border-radius: 3px;
	}
	.skel-meta {
		display: block;
		height: 0.8rem;
		width: 38%;
		background: var(--bg-warm);
		border-radius: 3px;
	}

	.pager {
		display: flex;
		gap: 1rem;
		margin-top: 2rem;
	}

	.page-btn {
		font-family: var(--f-mono);
		font-size: 0.72rem;
		letter-spacing: 0.08em;
		text-transform: uppercase;
		color: var(--accent);
		background: none;
		border: none;
		padding: 0.45rem 0;
		cursor: pointer;
		transition: color 0.16s var(--ease-out);
	}

	.page-btn:hover:not(:disabled) {
		color: var(--accent-deep);
	}

	.page-btn:disabled {
		color: var(--faint);
		cursor: default;
	}

	@keyframes pulse {
		0%,
		100% {
			opacity: 1;
		}
		50% {
			opacity: 0.45;
		}
	}

	@media (prefers-reduced-motion: reduce) {
		.skel-row,
		.skel-count {
			animation: none;
		}
	}

	@media (max-width: 760px) {
		.search {
			padding: var(--page-pt) var(--page-h) 3rem;
		}

		/* Tighter search row so the box keeps room beside the three icon triggers. */
		.search-input {
			font-size: 1rem;
		}
		.searchrow {
			gap: 0.4rem;
		}
		/* Search drops its label on a phone — it doesn't fit beside the box. */
		.iconbtn {
			width: 2.85rem;
			padding: 0;
		}
		.iconbtn .btn-text {
			display: none;
		}

		/* The filters disclosure. */
		.filters-toggle {
			display: inline-flex;
			align-items: center;
			gap: 0.55rem;
			margin-bottom: 1.25rem;
			padding: 0;
			background: none;
			border: none;
			cursor: pointer;
			font-family: var(--f-mono);
			font-size: 0.72rem;
			letter-spacing: 0.1em;
			text-transform: uppercase;
			color: var(--ink);
		}
		.ft-label {
			display: inline-flex;
			align-items: center;
			gap: 0.4rem;
		}
		.ft-count {
			display: inline-flex;
			align-items: center;
			justify-content: center;
			min-width: 1.25rem;
			height: 1.25rem;
			padding: 0 0.3rem;
			border-radius: 999px;
			background: var(--accent);
			color: var(--bg);
			font-size: 0.66rem;
			letter-spacing: 0;
		}
		.ft-chev {
			width: 0.7rem;
			height: 0.7rem;
			color: var(--muted);
			transition: transform 0.18s var(--ease-out);
		}
		.ft-chev.open {
			transform: rotate(180deg);
		}

		.filter-panel {
			display: none;
		}
		.filter-panel.open {
			display: block;
		}

		/* Stacked, full-width controls when the panel is open. */
		.filters {
			flex-direction: column;
			align-items: stretch;
			gap: 0.85rem;
		}
		.filter {
			justify-content: space-between;
		}
		.select {
			flex: 1 1 auto;
			max-width: none;
			margin-left: 1rem;
		}
	}
</style>
