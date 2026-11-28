// The bundled PDF.js also runs in a worker. Install its required encodings and
// collection helpers in both realms when Android's WebView does not provide them.
(() => {
    const define = (target, name, value) => {
        if (typeof target[name] !== 'function') Object.defineProperty(target, name, {
            configurable: true, writable: true, value,
        });
    };
    define(Uint8Array.prototype, 'toHex', function () {
        return Array.from(this, byte => byte.toString(16).padStart(2, '0')).join('');
    });
    define(Uint8Array.prototype, 'toBase64', function () {
        const parts = [];
        for (let offset = 0; offset < this.length; offset += 4096) {
            parts.push(String.fromCharCode(...this.subarray(offset, offset + 4096)));
        }
        return btoa(parts.join(''));
    });
    define(Uint8Array, 'fromBase64', function (encoded) {
        return Uint8Array.from(atob(encoded), character => character.charCodeAt(0));
    });
    for (const collection of [Map, WeakMap]) define(collection.prototype, 'getOrInsertComputed', function (key, callback) {
        if (this.has(key)) return this.get(key);
        const value = callback(key);
        this.set(key, value);
        return value;
    });
    define(Promise, 'withResolvers', function () {
        let resolve, reject;
        const promise = new this((yes, no) => { resolve = yes; reject = no; });
        return { promise, resolve, reject };
    });
})();
