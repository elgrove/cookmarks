import './foliate/view.js';
import { makeBook } from './foliate/view.js';
import { swipeDirection } from './gestures.js';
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
const match = (node, index = recipes) => {
    if (node.closest('a') || node.querySelector('a[href]')) return null;
    const text = node.textContent?.trim() ?? '';
    if (text.length < 3 || text.length > 90) return null;
    return /^H[1-6]$/.test(node.tagName) ? matchHeading(text, index) : index.get(normaliseTitle(text));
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
    const colours = theme();
    let style = doc.querySelector('#cookmarks-style');
    if (!style) { style = doc.createElement('style'); style.id = 'cookmarks-style'; doc.head.append(style); }
    style.textContent = `html,body{background:${colours.bg}!important;color:${colours.ink}!important}html{font-size:${scale * 100}%}body,p,li,h1,h2,h3,h4,h5,h6,span,div,td,th{color:${colours.ink}!important}${dark ? 'p,li,div,span{background-color:transparent!important}' : ''}p,li{line-height:1.6}.cm-action{font:inherit;display:inline-flex;align-items:center;justify-content:center;min-width:48px;min-height:48px;margin-inline-start:6px;border:1px solid ${colours.accent};background:${colours.bg};color:${colours.accent};cursor:pointer}`;
    // Fixed-layout pages preserve their original text scale and layout.
    if (view.isFixedLayout) return;
    for (const node of doc.querySelectorAll(candidates)) {
        if (node.dataset.cmRecipe || node.querySelector('[data-cm-recipe]') || node.closest('[data-cm-recipe]')) continue;
        const recipe = match(node);
        if (!recipe) continue;
        node.dataset.cmRecipe = recipe.id;
        const star = doc.createElement('button');
        star.type = 'button'; star.className = 'cm-action'; star.dataset.cmStar = recipe.id;
        star.textContent = recipe.isFavourite ? '★' : '☆';
        star.setAttribute('aria-label', `Favourite ${recipe.name}`);
        star.setAttribute('aria-pressed', String(recipe.isFavourite));
        star.addEventListener('click', e => { e.stopPropagation(); send({ type: 'favourite', id: recipe.id }); });
        const plus = doc.createElement('button');
        plus.type = 'button'; plus.className = 'cm-action'; plus.textContent = '+';
        plus.setAttribute('aria-label', `Add ${recipe.name} to a list`);
        plus.addEventListener('click', e => { e.stopPropagation(); send({ type: 'lists', id: recipe.id }); });
        node.append(star, plus);
    }
}
window.setFavourite = (id, value) => {
    for (const recipe of recipes.values()) if (recipe.id === id) recipe.isFavourite = value;
    for (const doc of documents.values()) for (const button of doc.querySelectorAll('[data-cm-star]')) {
        if (button.dataset.cmStar === id) { button.textContent = value ? '★' : '☆'; button.setAttribute('aria-pressed', String(value)); }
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
    const file = data.book.has_epub ? new File([await (await fetch('/book')).blob()], 'book.epub') : {
        name: 'book.pdf', size: data.size,
        slice: (start, end) => ({ arrayBuffer: async () => {
            const response = await fetch('/book', { headers: { Range: `bytes=${start}-${end - 1}` } });
            if (!response.ok) throw new Error(`Could not read page (${response.status})`);
            return response.arrayBuffer();
        } }),
    };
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
                button.onclick = async () => { document.querySelector('#toc').hidden = true; await view.goTo(item.href); };
                tocList.append(button);
            }
            toc(item.subitems, depth + 1);
        }
    }
    toc(view.book.toc);
    if (!tocList.children.length) tocList.textContent = 'No contents listed in this book.';
    let target = data.book.reading?.location ?? null;
    if (!view.isFixedLayout && data.book.reading?.anchor) {
        const anchor = await findRecipe(data.book.reading.anchor.id);
        if (anchor) { try { if (!target || compare(anchor, target) > 0) target = anchor; } catch { target = anchor; } }
    }
    if (target) { try { await view.goTo(target); } catch { await view.next(); } }
    else await view.next();
    ready = true; status.textContent = '';
    document.querySelector('#smaller').hidden = view.isFixedLayout;
    document.querySelector('#larger').hidden = view.isFixedLayout;
} catch (error) { showError(error); }
