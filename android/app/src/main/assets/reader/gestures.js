/** One short physical drag turns one page on both phones and tablets. */
export function swipeDirection(dx, dy) {
    return Math.abs(dx) >= 48 && Math.abs(dx) > Math.abs(dy) * 1.3 ? (dx < 0 ? 1 : -1) : 0;
}
