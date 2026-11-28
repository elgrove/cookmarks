import { describe, expect, it } from 'vitest';
import { swipeDirection } from '../../../../android/app/src/main/assets/reader/gestures.js';
import { makeBookFile } from '../../../../android/app/src/main/assets/reader/book-file.js';
import { hasPage, openInitialPage, openPage } from '../../../../android/app/src/main/assets/reader/navigation.js';

describe('mobile reader page gestures', () => {
    it('turns a page with a short thumb drag in either direction', () => {
        expect(swipeDirection(-60, 5)).toBe(1);
        expect(swipeDirection(60, -5)).toBe(-1);
    });
    it('does not turn pages for taps, small movement or vertical scrolling', () => {
        expect(swipeDirection(0, 0)).toBe(0);
        expect(swipeDirection(20, 0)).toBe(0);
        expect(swipeDirection(-50, 90)).toBe(0);
    });
});

describe('mobile reader resume', () => {
    function reader() {
        const state = { location: null as { cfi: string } | null, loaded: false, opened: [] as number[] };
        return {
            book: { sections: [{ linear: 'yes' }, { linear: 'yes' }] },
            get lastLocation() { return state.location; },
            resolveNavigation: (target: number | string) => ({ index: typeof target === 'number' ? target : target === 'stale' ? -1 : 1 }),
            renderer: {
                getContents: () => state.loaded ? [{ doc: { body: {} } }] : [],
                goTo: async ({ index }: { index: number }) => {
                    state.opened.push(index);
                    if (index === 1) throw new Error('The saved text node no longer exists');
                    state.loaded = true;
                    state.location = { cfi: 'epubcfi(/6/2!/4)' };
                },
            },
            state,
        };
    }
    it('opens the first page when a saved section is missing', async () => {
        const view = reader();
        await openInitialPage(view, 'stale');
        expect(view.state.opened).toEqual([0]);
        expect(hasPage(view)).toBe(true);
    });
    it('recovers when a saved text position fails inside an existing section', async () => {
        const view = reader();
        await openInitialPage(view, 'changed-text');
        expect(view.state.opened).toEqual([1, 0]);
        expect(hasPage(view)).toBe(true);
    });
    it('does not treat a silently ignored navigation as a loaded page', async () => {
        const view = reader();
        view.renderer.goTo = async () => {};
        await expect(openPage(view, 0)).rejects.toThrow('did not load a page');
    });
});

describe('mobile book source', () => {
    const size = 120 * 1024 * 1024;
    function source() {
        const ranges: number[][] = [];
        const fetchFile: typeof fetch = async input => {
            const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
            const params = new URL(url, 'https://cookmarks.local').searchParams;
            const start = Number(params.get('start')), end = Number(params.get('end'));
            ranges.push([start, end]);
            const bytes = Uint8Array.from({ length: end - start + 1 }, (_, i) => (start + i) % 251);
            return new Response(bytes);
        };
        return { file: makeBookFile(size, true, fetchFile), ranges };
    }
    it('opens the header and ZIP directory without loading a large EPUB', async () => {
        const { file, ranges } = source();
        expect([...new Uint8Array(await file.slice(0, 4).arrayBuffer())]).toEqual([0, 1, 2, 3]);
        expect((await file.slice(size - 22, size).arrayBuffer()).byteLength).toBe(22);
        expect(ranges).toHaveLength(2);
        expect(ranges.reduce((sum, [start, end]) => sum + end - start + 1, 0)).toBe(512 * 1024);
    });
    it('reads across block boundaries and reuses nearby data', async () => {
        const { file, ranges } = source();
        const begin = 256 * 1024 - 2;
        const bytes = new Uint8Array(await file.slice(begin, begin + 6).arrayBuffer());
        expect([...bytes]).toEqual(Array.from({ length: 6 }, (_, i) => (begin + i) % 251));
        await file.slice(begin + 1, begin + 4).arrayBuffer();
        expect(ranges).toHaveLength(2);
    });
    it('evicts old blocks to keep the source cache small', async () => {
        const { file, ranges } = source();
        for (let block = 0; block < 9; block++) await file.slice(block * 256 * 1024, block * 256 * 1024 + 1).arrayBuffer();
        await file.slice(0, 1).arrayBuffer();
        expect(ranges).toHaveLength(10);
    });
    it('rejects whole-file responses and incomplete ranges', async () => {
        const ignored = makeBookFile(size, true, async () => new Response(null, { status: 416 }));
        await expect(ignored.slice(0, 4).arrayBuffer()).rejects.toThrow('Download this book first');
        const truncated = makeBookFile(size, true, async () => new Response(new Uint8Array(20), { status: 206 }));
        await expect(truncated.slice(0, 4).arrayBuffer()).rejects.toThrow('incomplete');
    });
});
