import { describe, expect, it } from 'vitest';
import { swipeDirection } from '../../../../android/app/src/main/assets/reader/gestures.js';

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
