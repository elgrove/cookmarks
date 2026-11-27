"""Exercise packaged reader assets with EPUB/PDF fixtures; no screenshots or layout checks."""

import argparse
import http.server
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
import zipfile
from urllib.parse import urlparse, parse_qs


from websockets.sync.client import connect

def epub_fixture() -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as book:
        book.writestr("mimetype", "application/epub+zip")
        book.writestr("META-INF/container.xml", '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="book.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        book.writestr("book.opf", '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">test</dc:identifier><dc:title>Test book</dc:title><dc:language>en</dc:language></metadata><manifest><item id="one" href="one.xhtml" media-type="application/xhtml+xml"/><item id="two" href="two.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="one"/><itemref idref="two"/></spine></package>')
        for number, title in [("one", "Test Soup"), ("two", "Second recipe")]:
            paragraphs = "<p>Read the recipe and prepare the ingredients.</p>" * 100
            book.writestr(f"{number}.xhtml", f'<html xmlns="http://www.w3.org/1999/xhtml"><head><title>{title}</title></head><body><h1>{title}</h1>{paragraphs}</body></html>')
    return output.getvalue()


def pdf_fixture() -> bytes:
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R 5 0 R 7 0 R] /Count 3 >>"]
    for page in range(3):
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 500] /Resources << /Font << /F1 9 0 R >> >> /Contents {4 + page * 2} 0 R >>".encode())
        stream = f"BT /F1 18 Tf 30 450 Td (Test page {page + 1}) Tj ET".encode()
        objects.append(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    output = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(len(output))
        output.extend(f"{index} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(output)
    output.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        output.extend(f"{offset:010} 00000 n \n".encode())
    output.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(output)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("apk", type=Path)
    args = parser.parse_args()
    chrome = shutil.which("google-chrome") or shutil.which("chromium")
    if not chrome:
        raise SystemExit("Chrome or Chromium is required")
    fixtures = {"epub": epub_fixture(), "pdf": pdf_fixture()}
    current = {"format": "epub"}
    requests = []
    with tempfile.TemporaryDirectory(prefix="cookmarks-reader-") as directory:
        root = Path(directory)
        with zipfile.ZipFile(args.apk) as apk:
            for name in apk.namelist():
                if name.startswith("assets/") and not name.endswith("/"):
                    path = root / name.removeprefix("assets/")
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(apk.read(name))
        entry = root / "reader/index.html"
        entry.write_text(entry.read_text().replace('<script type="module"', '<script src="/smoke-native.js"></script><script type="module"'))

        class Handler(http.server.SimpleHTTPRequestHandler):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, directory=root, **kwargs)

            def log_message(self, *_args):
                pass

            def do_GET(self):
                requests.append((self.path, self.headers.get("Range")))
                if self.path == "/smoke-native.js":
                    data = {"book": {"title": "Test book", "has_epub": current["format"] == "epub", "reading": None}, "recipes": [{"id": "recipe-a", "name": "Test Soup", "is_favourite": False, "epub_cfi": None}], "size": len(fixtures[current["format"]]), "twoPages": True, "dark": False}
                    script = "const data = " + json.dumps(data) + ";\n" + r'''
window.Native = { bootstrap: () => JSON.stringify(data), postMessage: raw => messages.push(JSON.parse(raw)) };
const messages = [];
const finish = result => document.body.dataset.smokeResult = JSON.stringify(result);
addEventListener('error', event => finish({error: event.message}));
let started = false;
const timer = setInterval(async () => {
    if (started || document.querySelector('#status')?.textContent !== '') return;
    started = true; clearInterval(timer);
    try {
        const view = document.querySelector('foliate-view');
        const initial = view.lastLocation?.cfi;
        if (!initial) throw new Error('No initial book location');
        if (data.book.has_epub) {
            const doc = view.renderer.getContents()[0].doc;
            const star = doc.querySelector('[data-cm-star]');
            if (!star) throw new Error('Recipe favourite action is missing');
            star.click();
            star.nextElementSibling.click();
            if (!messages.some(m => m.type === 'favourite') || !messages.some(m => m.type === 'lists')) throw new Error('Recipe actions did not reach the bridge');
        }
        document.querySelector('#next').click();
        setTimeout(() => {
            const next = view.lastLocation?.cfi;
            finish({opened: true, pageTurned: !!next && next !== initial,
                saved: messages.some(m => m.type === 'reading'), fixed: view.isFixedLayout});
        }, 800);
    } catch (error) { finish({error: error.message}); }
}, 100);
'''
                    self.send_response(200)
                    self.send_header("Content-Type", "text/javascript")
                    self.end_headers()
                    self.wfile.write(script.encode())
                elif urlparse(self.path).path == "/book":
                    data = fixtures[current["format"]]
                    request = self.headers.get("Range")
                    query = parse_qs(urlparse(self.path).query)
                    start, end = 0, len(data) - 1
                    if "start" in query:
                        start, end = int(query["start"][0]), int(query["end"][0])
                    if request:
                        first, last = request.removeprefix("bytes=").split("-")
                        start, end = int(first), min(int(last), end)
                    self.send_response(206 if request else 200)
                    self.send_header("Content-Length", str(end - start + 1))
                    self.send_header("Accept-Ranges", "bytes")
                    if request:
                        self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
                    self.end_headers()
                    self.wfile.write(data[start:end + 1])
                else:
                    super().do_GET()

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for kind in fixtures:
                current["format"] = kind
                profile = root / kind
                command = [chrome, "--headless", "--no-sandbox", "--disable-dev-shm-usage", "--disable-background-networking", "--no-first-run", "--disable-gpu", "--remote-debugging-port=0", f"--user-data-dir={profile}", "--window-size=1000,700", "about:blank"]
                process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                try:
                    deadline = time.monotonic() + 25
                    active_port = profile / "DevToolsActivePort"
                    while not active_port.exists() and time.monotonic() < deadline:
                        time.sleep(0.05)
                    port, endpoint = active_port.read_text().splitlines()[:2]
                    with connect(f"ws://127.0.0.1:{port}{endpoint}", open_timeout=10) as browser:
                        identifier = 0

                        def call(method, params=None, session=None):
                            nonlocal identifier
                            identifier += 1
                            command = {"id": identifier, "method": method, "params": params or {}}
                            if session:
                                command["sessionId"] = session
                            browser.send(json.dumps(command))
                            while True:
                                message = json.loads(browser.recv(timeout=20))
                                if message.get("id") == identifier:
                                    return message

                        target = call("Target.createTarget", {"url": "about:blank"})["result"]["targetId"]
                        session = call("Target.attachToTarget", {"targetId": target, "flatten": True})["result"]["sessionId"]
                        call("Page.navigate", {"url": f"http://127.0.0.1:{server.server_port}/reader/index.html"}, session)
                        result = None
                        while time.monotonic() < deadline:
                            response = call("Runtime.evaluate", {"expression": "document.body?.dataset.smokeResult || null", "returnByValue": True}, session)
                            value = response.get("result", {}).get("result", {}).get("value")
                            if value:
                                result = json.loads(value)
                                break
                            time.sleep(0.1)
                        if result is None:
                            response = call("Runtime.evaluate", {"expression": "document.querySelector('#status')?.textContent", "returnByValue": True}, session)
                            result = {"error": "Reader did not become ready", "status": response}
                finally:
                    process.terminate()
                    process.wait(timeout=10)

                print(f"{kind.upper()}: {json.dumps(result)}", flush=True)
                if not all(result.get(key) for key in ("opened", "pageTurned", "saved")):
                    print("Requests:", requests[-15:])
                    raise SystemExit(1)
        finally:
            server.shutdown()


if __name__ == "__main__":
    main()
