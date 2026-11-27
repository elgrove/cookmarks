import './foliate/view.js';
import { makeBook } from './foliate/view.js';
import { swipeDirection } from './gestures.js';
import { makeBookFile } from './book-file.js';
import { openPage, openInitialPage, validTarget } from './navigation.js';
import { compare } from './foliate/epubcfi.js';
import { buildRecipeIndex, matchHeading, normaliseTitle } from './match-core.js';

const data = JSON.parse(Native.bootstrap());
const send = message => Native.postMessage(JSON.stringify(message));
const status = document.querySelector('#status');
const view = document.createElement('foliate-view');
const recipes = buildRecipeIndex(data.recipes);
const candidates = 'h1,h2,h3,h4,h5,h6,b,strong,p';
const documents = new Map();
let scale = 1, dark = data.dark, twoPages = data.twoPages, ready = false, turning = false;
let moved = false, currentIndex = 0;
const theme = () => dark ? { bg: '#16181c', ink: '#eceee7', accent: '#67c096' } : { bg: '#fafaf5', ink: '#1e2025', accent: '#1f6f50' };
const toggleControls = () => document.body.classList.toggle('show-controls');
const showError = error => { status.textContent = `Could not open this book. ${error.message ?? error}`; document.body.classList.add('show-controls'); };
addEventListener('unhandledrejection', event => showError(event.reason));
addEventListener('error', event => { if (event.message) showError(event.message); });
const match = (node, index = recipes) => {
    if (node.closest('a') || node.querySelector('a[href]')) return null;
    const text = node.textContent?.trim() ?? '';
    if (text.length < 3 || text.length > 90) return null;
    return node.matches('h1,h2,h3,h4,h5,h6') ? matchHeading(text, index) : index.get(normaliseTitle(text));
};
function bindGestures(doc) {
    let start;
    doc.addEventListener('touchstart', e => {
        e.stopImmediatePropagation();
        if (e.touches.length !== 1 || e.target.closest('button,a,input')) { start = null; return; }
        start = { x: e.touches[0].screenX, y: e.touches[0].screenY, time: Date.now() };
    }, { passive: true, capture: true });
    doc.addEventListener('touchmove', e => {
        e.stopImmediatePropagation();
        if (start && e.touches.length === 1) e.preventDefault();
    }, { passive: false, capture: true });
    doc.addEventListener('touchend', e => {
        e.stopImmediatePropagation();
        if (!start) return;
        const end = e.changedTouches[0];
        const dx = end.screenX - start.x, dy = end.screenY - start.y;
        const direction = swipeDirection(dx, dy);
        if (direction) { e.preventDefault(); navigate(direction); }
        else if (Math.abs(dx) < 12 && Math.abs(dy) < 12 && Date.now() - start.time < 500) toggleControls();
        start = null;
    }, { passive: false, capture: true });
    doc.addEventListener('touchcancel', () => { start = null; }, { capture: true });
}
bindGestures(document);

function decorate(doc) {
    if (!doc.head) return;
    const colours = theme();
    let style = doc.querySelector('#cookmarks-style');
    if (!style) { style = doc.createElement('style'); style.id = 'cookmarks-style'; doc.head.append(style); }
    style.textContent = `
        @font-face{font-family:CookmarksMono;src:url('${new URL('/fonts/ibm_plex_mono.ttf', location.href).href}')}
        html,body{background:${colours.bg}!important;color:${colours.ink}!important}
        html{font-size:${scale * 100}%}
        body,p,li,h1,h2,h3,h4,h5,h6,span,div,td,th{color:${colours.ink}!important}
        ${dark ? 'p,li,div,span{background-color:transparent!important}' : ''}
        p,li{line-height:1.6}
        .cm-actions{display:flex;align-items:center;gap:8px;margin:2px 0 8px;clear:both;line-height:1!important}
        .cm-action{appearance:none;display:inline-flex;align-items:center;justify-content:center;box-sizing:border-box;min-width:44px;min-height:44px;padding:6px 0;margin:0;border:0;background:transparent!important;color:${colours.accent}!important;font:400 10px/1 CookmarksMono,monospace;letter-spacing:.04em;text-transform:uppercase;cursor:pointer}
        .cm-action .cm-action-face{display:inline-flex;align-items:center;justify-content:center;gap:6px;height:30px;box-sizing:border-box;padding:0 9px;border:1px solid ${dark ? '#3c4148' : '#c9c6b8'};background:${colours.bg}!important;color:${colours.accent}!important;white-space:nowrap}
        .cm-action .cm-action-face span{color:inherit!important}
        .cm-action svg{display:block;flex:none;width:14px;height:14px;fill:none;stroke:currentColor;stroke-width:1.7;stroke-linejoin:round;stroke-linecap:round}
        .cm-action[aria-pressed=true] .cm-action-face{border-color:${colours.accent};background:${dark ? '#213b31' : '#e6eee8'}!important}
        .cm-action[aria-pressed=true] svg{fill:currentColor}
        .cm-action:focus-visible{outline:none}.cm-action:focus-visible .cm-action-face{outline:2px solid ${colours.accent};outline-offset:2px}
    `;
    // Fixed-layout pages preserve their original text scale and layout.
    if (view.isFixedLayout) return;
    for (const node of doc.querySelectorAll(candidates)) {
        if (node.dataset.cmRecipe || node.querySelector('[data-cm-recipe]') || node.closest('[data-cm-recipe]')) continue;
        const recipe = match(node);
        if (!recipe) continue;
        node.dataset.cmRecipe = recipe.id;
        const actions = doc.createElement('span');
        actions.className = 'cm-actions'; actions.setAttribute('role', 'group');
        actions.setAttribute('aria-label', `Actions for ${recipe.name}`);
        const star = doc.createElement('button');
        star.type = 'button'; star.className = 'cm-action'; star.dataset.cmStar = recipe.id;
        star.innerHTML = '<span class="cm-action-face"><svg xmlns="http://www.w3.org/2000/svg" aria-hidden="true" viewBox="0 0 24 24"><path d="m12 3 2.8 5.7 6.3.9-4.55 4.44 1.07 6.26L12 17.35l-5.62 2.95 1.07-6.26L2.9 9.6l6.3-.9Z"/></svg><span>Favourite</span></span>';
        star.setAttribute('aria-label', `${recipe.isFavourite ? 'Remove' : 'Save'} ${recipe.name} ${recipe.isFavourite ? 'from' : 'to'} favourites`);
        star.setAttribute('aria-pressed', String(recipe.isFavourite));
        star.addEventListener('click', e => { e.stopPropagation(); send({ type: 'favourite', id: recipe.id }); });
        const plus = doc.createElement('button');
        plus.type = 'button'; plus.className = 'cm-action';
        plus.innerHTML = '<span class="cm-action-face"><svg xmlns="http://www.w3.org/2000/svg" aria-hidden="true" viewBox="0 0 24 24"><path d="M4 6h14M4 11h8M4 16h8M18 12v8M14 16h8"/></svg><span>List</span></span>';
        plus.setAttribute('aria-label', `Add ${recipe.name} to a list`);
        plus.addEventListener('click', e => { e.stopPropagation(); send({ type: 'lists', id: recipe.id }); });
        actions.append(star, plus);
        // Keep the book's sibling positions stable for shared EPUB locations.
        node.append(actions);
    }
}
window.setFavourite = (id, value) => {
    for (const recipe of recipes.values()) if (recipe.id === id) recipe.isFavourite = value;
    for (const doc of documents.values()) for (const button of doc.querySelectorAll('[data-cm-star]')) {
        if (button.dataset.cmStar === id) {
            button.setAttribute('aria-pressed', String(value));
            const recipe = data.recipes.find(r => r.id === id);
            button.setAttribute('aria-label', `${value ? 'Remove' : 'Save'} ${recipe?.name ?? 'recipe'} ${value ? 'from' : 'to'} favourites`);
        }
    }
};
view.addEventListener('load', ({ detail: { doc, index } }) => {
    documents.set(index, doc);
    if (documents.size > 4) documents.delete(documents.keys().next().value);
    bindGestures(doc, view.isFixedLayout);
    decorate(doc);
});
function reachedRecipe() {
    let reached = null;
    for (const { doc, index } of view.renderer.getContents()) {
        if (!doc || (index > currentIndex && !view.isFixedLayout)) continue;
        for (const node of doc.querySelectorAll('[data-cm-recipe]')) {
            if (node.getBoundingClientRect().left < doc.defaultView.innerWidth) {
                const candidate = data.recipes.findIndex(r => r.id === node.dataset.cmRecipe);
                if (candidate >= 0 && (reached === null || candidate > reached)) reached = candidate;
            }
        }
    }
    return reached === null ? null : data.recipes[reached].id;
}
function report() {
    if (!ready || !moved) return;
    moved = false;
    send({ type: 'reading', recipeId: reachedRecipe(), location: view.lastLocation?.cfi ?? null });
}
view.addEventListener('relocate', ({ detail }) => {
    currentIndex = detail.section?.current ?? currentIndex;
    document.querySelector('#progress').textContent = `${Math.round((detail.fraction ?? 0) * 100)}%`;
});
async function navigate(direction) {
    if (!ready || turning) return;
    turning = true;
    try { if (direction > 0) await view.goRight(); else await view.goLeft(); moved = true; report(); }
    catch (error) { showError(error); }
    finally { turning = false; }
}
function applySettings() {
    document.documentElement.dataset.theme = dark ? 'dark' : 'light';
    const landscape = innerWidth > innerHeight;
    view.renderer?.setAttribute('max-column-count', twoPages && landscape ? '2' : '1');
    view.renderer?.setAttribute('max-inline-size', '1200px');
    view.renderer?.setAttribute('gap', '5%');
    if (view.isFixedLayout) {
        view.renderer.spread = twoPages && landscape ? 'both' : 'auto';
        // A one-page viewport is rendered in portrait mode even in landscape.
        view.renderer.style.maxWidth = !twoPages && landscape ? `${innerHeight * 0.8}px` : '100%';
        view.renderer.style.marginInline = 'auto';
        view.renderer.setAttribute('zoom', 'fit-page');
    }
    for (const doc of documents.values()) decorate(doc);
    view.renderer?.setStyles?.(`html{font-size:${scale * 100}%}body{background:${theme().bg};color:${theme().ink}}`);
    document.querySelector('#spread').textContent = twoPages ? 'Two pages' : 'One page';
}
async function findRecipe(id) {
    const recipe = data.recipes.find(r => r.id === id);
    if (!recipe) return null;
    const wanted = buildRecipeIndex([recipe]);
    if (recipe.epub_cfi && validTarget(view, recipe.epub_cfi)) {
        const { index } = view.resolveNavigation(recipe.epub_cfi);
        const doc = await view.book.sections[index].createDocument?.();
        if (doc && [...doc.querySelectorAll(candidates)].some(node => match(node, wanted))) return recipe.epub_cfi;
    }
    for (const [index, section] of view.book.sections.entries()) {
        if (!section.createDocument) continue;
        const doc = await section.createDocument();
        const heading = [...doc.querySelectorAll(candidates)].find(node => match(node, wanted));
        if (heading) { const range = doc.createRange(); range.selectNodeContents(heading); return view.getCFI(index, range); }
    }
    return null;
}
document.querySelector('#back').onclick = () => { report(); send({ type: 'back' }); };
document.querySelector('#previous').onclick = () => navigate(-1);
document.querySelector('#next').onclick = () => navigate(1);
document.querySelector('#smaller').onclick = () => { scale = Math.max(0.6, scale - 0.1); applySettings(); };
document.querySelector('#larger').onclick = () => { scale = Math.min(2, scale + 0.1); applySettings(); };
document.querySelector('#theme').onclick = () => { dark = !dark; applySettings(); };
document.querySelector('#spread').onclick = () => { twoPages = !twoPages; send({ type: 'spread', value: twoPages }); applySettings(); };
document.querySelector('#contents').onclick = () => { document.querySelector('#toc').hidden = false; };
document.querySelector('#close-toc').onclick = () => { document.querySelector('#toc').hidden = true; };
addEventListener('resize', applySettings);
addEventListener('pagehide', report);
try {
    document.querySelector('#title').textContent = data.book.title;
    const file = makeBookFile(data.size, data.book.has_epub);
    const book = await makeBook(file);
    document.querySelector('#viewport').append(view);
    await view.open(book);
    view.renderer.setAttribute('flow', 'paginated');
    applySettings();
    view.renderer.addEventListener('relocate', e => {
        if (ready && ['page', 'snap', 'scroll'].includes(e.detail?.reason)) {
            moved = true;
            report();
        }
    });
    const tocList = document.querySelector('#toc-list');
    function toc(items, depth = 0) {
        for (const item of items ?? []) {
            if (item.href !== undefined) {
                const button = document.createElement('button'); button.textContent = item.label || 'Untitled';
                button.style.paddingInlineStart = `${12 + depth * 16}px`;
                button.onclick = async () => {
                    document.querySelector('#toc').hidden = true;
                    try { await openPage(view, item.href); } catch (error) { showError(error); }
                };
                tocList.append(button);
            }
            toc(item.subitems, depth + 1);
        }
    }
    toc(view.book.toc);
    if (!tocList.children.length) tocList.textContent = 'No contents listed in this book.';
    let target = data.book.reading?.location ?? null;
    if (target && !validTarget(view, target)) target = null;
    if (!view.isFixedLayout && data.book.reading?.anchor) {
        status.textContent = 'Finding your reading position…';
        const anchor = await findRecipe(data.book.reading.anchor.id);
        if (anchor) { try { if (!target || compare(anchor, target) > 0) target = anchor; } catch { target = anchor; } }
    }
    status.textContent = 'Opening your page…';
    await openInitialPage(view, target);
    ready = true; status.textContent = '';
    document.querySelector('#smaller').hidden = view.isFixedLayout;
    document.querySelector('#larger').hidden = view.isFixedLayout;
} catch (error) { showError(error); }
