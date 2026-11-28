// Foliate's ZIP and PDF loaders both read file slices. Keep their input on disk
// (or on the server) instead of copying a whole cookbook into a WebView Blob.
export function makeBookFile(size, epub, fetchFile = fetch) {
    const blockSize = 256 * 1024;
    const blocks = new Map();
    async function block(start) {
        let pending = blocks.get(start);
        if (pending) blocks.delete(start);
        else {
            const end = Math.min(start + blockSize, size);
            pending = (async () => {
                // WebView applies HTTP Range offsets to intercepted streams too.
                // Use a local chunk URL so it reads the returned bytes from zero.
                const response = await fetchFile(`/book?start=${start}&end=${end - 1}`, {
                    signal: AbortSignal.timeout(30000),
                });
                if (!response.ok) {
                    await response.body?.cancel();
                    throw new Error(response.status === 416
                        ? 'Download this book first. The server cannot read parts of this file.'
                        : `Could not read book (${response.status}).`);
                }
                const bytes = await response.arrayBuffer();
                if (bytes.byteLength !== end - start) throw new Error('The book file is incomplete. Download it again.');
                return bytes;
            })();
            pending.catch(() => { if (blocks.get(start) === pending) blocks.delete(start); });
        }
        blocks.set(start, pending);
        // At most 2 MiB of recently read source bytes, plus the active requests.
        while (blocks.size > 8) blocks.delete(blocks.keys().next().value);
        return pending;
    }
    function slice(begin = 0, end = size) {
        const start = Math.min(size, begin < 0 ? Math.max(0, size + begin) : begin);
        const stop = Math.max(start, Math.min(size, end < 0 ? size + end : end));
        return { arrayBuffer: async () => {
            const output = new Uint8Array(stop - start);
            for (let position = start; position < stop;) {
                const offset = Math.floor(position / blockSize) * blockSize;
                const bytes = new Uint8Array(await block(offset));
                const count = Math.min(stop - position, bytes.length - (position - offset));
                output.set(bytes.subarray(position - offset, position - offset + count), position - start);
                position += count;
            }
            return output.buffer;
        } };
    }
    return {
        name: epub ? 'book.epub' : 'book.pdf', size,
        type: epub ? 'application/epub+zip' : 'application/pdf', slice,
        arrayBuffer: () => slice().arrayBuffer(),
    };
}
