"""GUI, cadastro de regras e análises persistidas no banco local."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import argparse
import json
import mimetypes
import sys
from urllib.parse import unquote, urlsplit, parse_qs

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from cadoc_dd.application.workflow import execute, replay
from cadoc_dd.application.supporting_documents import inspect_document
from cadoc_dd.ingestion.xml_reader import InputError, MAX_BYTES
from cadoc_dd.persistence.store import Store, ConflictError
from cadoc_dd.rule_engine.catalog import Catalog
from cadoc_dd.rule_engine.package import PackageError, select_package

ROUTES = {
    "/": "ui/index.html", "/styles.css": "ui/styles.css", "/app.js": "ui/app.js",
    "/rules/catalogs/dimensions.json": "rules/catalogs/dimensions.json",
    "/rules/engine.schema.json": "rules/engine.schema.json",
}


class PreviewHandler(BaseHTTPRequestHandler):
    def allowed_host(self):
        port = self.server.server_address[1]
        return self.headers.get("Host") in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def send_content(self, status, content, content_type, filename=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; connect-src 'self'; style-src 'self'; script-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(content)

    def send_json(self, status, payload):
        self.send_content(status, json.dumps(payload, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def read_body(self, limit):
        if self.headers.get("Transfer-Encoding"):
            raise InputError("Transfer-Encoding não suportado.")
        length = int(self.headers.get("Content-Length", "-1"))
        if length < 0:
            raise InputError("Content-Length obrigatório.")
        if length > limit:
            raise OverflowError("Corpo da requisição acima do limite.")
        self.connection.settimeout(15)
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise InputError("Envio incompleto.")
        return raw

    def read_json(self):
        if self.headers.get_content_type() != "application/json":
            raise InputError("Envie um objeto JSON.")
        value = json.loads(self.read_body(2 * 1024 * 1024))
        if not isinstance(value, dict):
            raise InputError("Objeto JSON obrigatório.")
        return value

    def do_GET(self):
        if not self.allowed_host():
            self.send_json(403, {"error": "Host não permitido."})
            return
        try:
            path = urlsplit(self.path).path
            parts = path.strip("/").split("/")
            if path in ROUTES:
                relative = ROUTES[path]
                self.send_content(200, (ROOT / relative).read_bytes(), (mimetypes.guess_type(relative)[0] or "text/plain") + "; charset=utf-8")
            elif path == "/api/packages":
                self.send_json(200, {"items": self.server.store.packages(), "default": self.server.catalog.initial.hash,
                                     "default_global": self.server.catalog.global_initial.hash,
                                     "automatic": {code: package.hash for code, package in self.server.catalog.builtins.items()}})
            elif len(parts) == 3 and parts[:2] == ["api", "packages"]:
                self.send_json(200, self.server.store.package(parts[2]).snapshot)
            elif path == "/api/drafts":
                self.send_json(200, {"items": self.server.catalog.list()})
            elif len(parts) == 3 and parts[:2] == ["api", "drafts"]:
                self.send_json(200, self.server.catalog.get(parts[2]))
            elif path == "/api/runs":
                offset = int(parse_qs(urlsplit(self.path).query).get("offset", ["0"])[0])
                self.send_json(200, {"items": self.server.store.history(offset=max(0, offset))})
            elif len(parts) in (3, 4) and parts[:2] == ["api", "runs"]:
                run_id = parts[2]
                if len(parts) == 3:
                    self.send_json(200, self.server.store.report(run_id))
                elif parts[3] in ("pdf", "xml", "previous"):
                    kind = parts[3]
                    content = self.server.store.artifact(run_id, kind)
                    suffix = "anterior.xml" if kind == "previous" else kind
                    self.send_content(200, content, "application/pdf" if kind == "pdf" else "application/xml", f"cadoc-{run_id}.{suffix}")
                elif parts[3] == "json":
                    report = self.server.store.report(run_id)
                    self.send_content(200, json.dumps(report, ensure_ascii=False, indent=2).encode(), "application/json", f"cadoc-{run_id}.json")
                else:
                    raise KeyError("Rota inexistente.")
            else:
                raise KeyError("Rota inexistente.")
        except Exception as exc:
            self.handle_error(exc)

    def do_POST(self):
        if (not self.allowed_host() or self.headers.get("Origin") != f"http://{self.headers.get('Host')}"
                or self.headers.get("X-CADOC-Request") != "1"):
            self.send_json(403, {"error": "Origem não permitida."})
            return
        try:
            parts = self.path.strip("/").split("/")
            if self.path in ("/api/analyze", "/api/inspect"):
                if self.headers.get_content_type() != "application/xml":
                    self.send_json(415, {"error": "Envie o conteúdo do XML."})
                    return
                raw = self.read_body(MAX_BYTES)
                name = self.filename()
                fingerprint = self.headers.get("X-Package-Hash")
                if self.path == "/api/inspect":
                    package = self.server.store.package(fingerprint) if fingerprint else None
                    self.send_json(200, inspect_document(raw, self.server.catalog.builtins, package))
                    return
                package = (self.server.store.package(fingerprint) if fingerprint else
                           select_package(raw, self.server.catalog.builtins, self.server.catalog.default_code))
                report = execute(self.server.store, raw, filename=name, package=package,
                                 batch_id=self.headers.get("X-Batch-ID"), current_period=self.headers.get("X-Current-Period"),
                                 global_package=self.server.store.package(self.headers.get("X-Global-Package-Hash") or self.server.catalog.global_initial.hash),
                                 entry_point="gui", previous_mode=self.headers.get("X-Previous-Mode", "auto"),
                                 previous_run_id=self.headers.get("X-Previous-Run-ID"),
                                 previous_file_id=self.headers.get("X-Previous-File-ID"),
                                 attachment_ids=json.loads(self.headers["X-Attachment-IDs"]) if "X-Attachment-IDs" in self.headers else None,
                                 supporting_files=json.loads(self.headers["X-Supporting-Files"]) if "X-Supporting-Files" in self.headers else None)
                self.send_json(200, report)
            elif self.path == "/api/batches":
                value = self.read_json()
                label = value.get("label", "Lote local")
                if not isinstance(label, str):
                    raise InputError("Nome do lote inválido.")
                self.send_json(201, {"id": self.server.store.create_batch(label)})
            elif len(parts) == 4 and parts[:2] == ["api", "batches"] and parts[3] == "attachments":
                name = self.filename()
                if Path(name).suffix.lower() not in {".xml", ".pdf", ".csv", ".xlsx"}:
                    raise InputError("Formato de auxiliar não aceito.")
                raw = self.read_body(MAX_BYTES)
                self.send_json(201, self.server.store.attach(parts[2], name, raw))
            elif len(parts) == 4 and parts[:2] == ["api", "runs"] and parts[3] == "replay":
                self.read_json()
                self.send_json(201, replay(self.server.store, parts[2]))
            elif self.path == "/api/drafts":
                value = self.read_json()
                self.send_json(201, self.server.catalog.create(value.get("parent_hash") or self.server.catalog.initial.hash, value.get("version")))
            elif len(parts) == 3 and parts[:2] == ["api", "drafts"]:
                value = self.read_json()
                self.send_json(200, self.server.catalog.save(parts[2], value.get("revision"), value.get("payload")))
            elif len(parts) == 4 and parts[:2] == ["api", "drafts"] and parts[3] == "publish":
                value = self.read_json()
                self.send_json(201, self.server.catalog.publish(parts[2], value.get("revision"), value.get("reviewer"), value.get("reason"), value.get("confirmed")))
            else:
                raise KeyError("Rota inexistente.")
        except Exception as exc:
            self.handle_error(exc)

    def filename(self):
        return Path(unquote(self.headers.get("X-File-Name", "documento.xml")).replace("\\", "/")).name[:255] or "documento.xml"

    def handle_error(self, exc):
        if isinstance(exc, KeyError):
            status, message = 404, str(exc).strip("'")
        elif isinstance(exc, ConflictError):
            status, message = 409, str(exc)
        elif isinstance(exc, OverflowError):
            status, message = 413, str(exc)
        elif isinstance(exc, (ValueError, TimeoutError)):
            status, message = 400, str(exc)
        else:
            status, message = 500, "Falha interna. Verifique o armazenamento local; nenhuma aprovação foi atribuída."
        self.send_json(status, {"error": message})


def create_server(port=8765, data_dir=None):
    store = Store(data_dir)
    catalog = Catalog(store)
    server = ThreadingHTTPServer(("127.0.0.1", port), PreviewHandler)
    server.store, server.catalog = store, catalog
    return server


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--data-dir", type=Path, help="Pasta do banco e dos pacotes locais")
    args = parser.parse_args()
    server = create_server(args.port, args.data_dir)
    print(f"CADOC DD • http://127.0.0.1:{server.server_address[1]} • Ctrl+C para encerrar", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
