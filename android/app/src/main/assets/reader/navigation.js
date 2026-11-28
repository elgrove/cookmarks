function resolve(view, target) {
    const resolved = view.resolveNavigation(target);
    return Number.isInteger(resolved?.index) && resolved.index >= 0 && resolved.index < view.book.sections.length
        ? resolved : null;
}

export function validTarget(view, target) {
    try { return !!resolve(view, target); } catch { return false; }
}

export function hasPage(view) {
    return !!view.lastLocation?.cfi && view.renderer.getContents().some(({ doc }) =>
        doc?.body || doc?.documentElement?.localName === 'svg');
}

export async function openPage(view, target) {
    const resolved = resolve(view, target);
    if (!resolved) throw new Error('The saved page is no longer in this book.');
    // view.goTo() swallows engine errors. Use the renderer so we can recover.
    await view.renderer.goTo(resolved);
    if (!hasPage(view)) throw new Error('The book did not load a page.');
}

export async function openInitialPage(view, target) {
    if (target) {
        try { await openPage(view, target); return; }
        catch (error) { console.warn('Could not restore the saved page', error); }
    }
    const first = view.book.sections.findIndex(section => section.linear !== 'no');
    if (first < 0) throw new Error('This book has no readable pages.');
    await openPage(view, first);
}
