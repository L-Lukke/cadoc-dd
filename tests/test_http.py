"""Exercita o handler real por requisições HTTP em memória, sem abrir portas."""

from io import BytesIO
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("preview", ROOT / "scripts/preview.py")
preview = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preview)
XML = (ROOT / "tests/fixtures/8011/exemplo_8011_v01.xml").read_bytes()
TEMP = TemporaryDirectory()
STORE = preview.Store(TEMP.name)
CATALOG = preview.Catalog(STORE)


class Connection:
    def __init__(self, request):
        self.input = BytesIO(request)
        self.output = BytesIO()

    def makefile(self, *args):
        return self.input

    def sendall(self, data):
        self.output.write(data)

    def settimeout(self, value):
        pass


class QuietHandler(preview.PreviewHandler):
    def log_message(self, *args):
        pass


def request(method="POST", path="/api/analyze", body=XML, **overrides):
    headers = {"Host": "127.0.0.1:8765", "Origin": "http://127.0.0.1:8765", "X-CADOC-Request": "1", "Content-Type": "application/xml", "Content-Length": str(len(body))}
    headers.update(overrides)
    raw = f"{method} {path} HTTP/1.0\r\n".encode()
    raw += "".join(f"{key}: {value}\r\n" for key, value in headers.items() if value is not None).encode()
    connection = Connection(raw + b"\r\n" + body)
    QuietHandler(connection, ("127.0.0.1", 10000), SimpleNamespace(server_address=("127.0.0.1", 8765), store=STORE, catalog=CATALOG))
    response = connection.output.getvalue()
    header, payload = response.split(b"\r\n\r\n", 1)
    return int(header.split(b" ")[1]), header, payload


class HttpTests(unittest.TestCase):
    def test_inspection_identifies_xml_without_saving_a_run(self):
        before = len(STORE.history())
        for code in ("8011", "4010"):
            raw = (ROOT / f"examples/{code}/{code}_valido_202609.xml").read_bytes()
            status, _, payload = request(path="/api/inspect", body=raw)
            self.assertEqual(status, 200)
            value = json.loads(payload)
            self.assertEqual(value["document_code"], code)
            self.assertEqual(value["status"], "identified")
            self.assertTrue(value["requirements"])
        self.assertEqual(len(STORE.history()), before)
        self.assertEqual(request(path="/api/inspect", **{"Origin": "https://outside.example"})[0], 403)
        status, _, payload = request(path="/api/inspect", body=b'<documento>')
        self.assertEqual(json.loads(payload)["status"], "invalid")

    def test_typed_documents_are_associated_with_only_the_selected_analysis(self):
        batch = STORE.create_batch()
        chosen = STORE.attach(batch, "receita.csv", b"cnpj\n00000000")
        STORE.attach(batch, "outro-cadoc.csv", b"conta\n1")
        raw = (ROOT / "examples/8011/8011_valido_202609.xml").read_bytes()
        headers = {"X-Batch-ID": batch, "X-Attachment-IDs": json.dumps([chosen["id"]]),
                   "X-Supporting-Files": json.dumps({"cnpj-register": chosen["id"]})}
        status, _, payload = request(body=raw, **headers)
        self.assertEqual(status, 200)
        attachments = json.loads(payload)["attachments"]
        self.assertEqual([a["name"] for a in attachments], ["receita.csv"])
        self.assertEqual(attachments[0]["document_type"], "cnpj-register")
        self.assertEqual(request(body=raw, **{"X-Attachment-IDs": "invalid"})[0], 400)

    def test_previous_upload_download_and_replay(self):
        current = (ROOT / "examples/8011/8011_valido_202609.xml").read_bytes()
        previous = (ROOT / "examples/8011/8011_anterior_202608.xml").read_bytes()
        batch = STORE.create_batch()
        status, _, payload = request(path=f"/api/batches/{batch}/attachments", body=previous,
                                     **{"X-File-Name": "anterior.xml", "Content-Type": "application/octet-stream"})
        self.assertEqual(status, 201)
        file_id = json.loads(payload)["id"]
        status, _, payload = request(body=current, **{"X-Batch-ID": batch, "X-Previous-File-ID": file_id, "X-Current-Period": "202610"})
        self.assertEqual(status, 200)
        report = json.loads(payload)
        run_id = report["storage"]["run_id"]
        self.assertEqual(next(r for r in report["results"] if r["id"] == "A001")["status"], "passed")
        self.assertEqual(report["attachments"], [])
        status, headers, downloaded = request("GET", f"/api/runs/{run_id}/previous", b'')
        self.assertEqual(status, 200)
        self.assertIn(b"application/xml", headers)
        self.assertEqual(downloaded, previous)
        status, _, payload = request(path=f"/api/runs/{run_id}/replay", body=b'{}', **{"Content-Type": "application/json"})
        self.assertEqual(status, 201)
        self.assertEqual(json.loads(payload)["previous_document"], report["previous_document"])
        self.assertEqual(request(body=current, **{"X-Previous-File-ID": file_id})[0], 404)
        self.assertEqual(request(body=current, **{"X-Previous-Mode": "invalid"})[0], 400)

    def test_select_previous_execution_and_disable_lookup(self):
        current = (ROOT / "examples/8011/8011_valido_202609.xml").read_bytes()
        previous = (ROOT / "examples/8011/8011_anterior_202608.xml").read_bytes()
        status, _, payload = request(body=previous, **{"X-Current-Period": "202610"})
        self.assertEqual(status, 200)
        previous_id = json.loads(payload)["storage"]["run_id"]
        for extra, expected in [({"X-Previous-Run-ID": previous_id}, "passed"), ({"X-Previous-Mode": "none"}, "not_evaluated")]:
            status, _, payload = request(body=current, **{"X-Current-Period": "202610", **extra})
            self.assertEqual(status, 200)
            report = json.loads(payload)
            self.assertEqual(next(r for r in report["results"] if r["id"] == "A001")["status"], expected)

    def test_4010_detected_and_pdf_download_is_binary(self):
        raw = (ROOT / "examples/4010/4010_valido_202609.xml").read_bytes()
        status, _, payload = request(body=raw, **{"X-Current-Period": "202610"})
        self.assertEqual(status, 200)
        report = json.loads(payload)
        self.assertEqual(report["package"]["id"], "cadoc-4010-v1")
        self.assertEqual(report["summaries"]["cadoc"]["passed"], 14)
        self.assertEqual(report["summaries"]["global"]["passed"], 6)
        self.assertEqual(report["provenance"]["entry_point"], "gui")
        run_id = report["storage"]["run_id"]
        status, headers, pdf = request("GET", f"/api/runs/{run_id}/pdf", b'')
        self.assertEqual(status, 200)
        self.assertIn(b"application/pdf", headers)
        self.assertEqual(pdf, STORE.artifact(run_id, "pdf"))
        status, _, payload = request(body=raw, **{"X-Package-Hash": CATALOG.initial.hash})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(payload)["conclusion"], "unsupported_document")

    def test_catalog_identifies_each_cadoc(self):
        status, _, payload = request("GET", "/api/packages", b'')
        self.assertEqual(status, 200)
        catalog = json.loads(payload)
        self.assertEqual({p["cadoc"] for p in catalog["items"] if p["scope"] == "cadoc"}, {"8011", "4010"})
        self.assertEqual(set(catalog["automatic"]), {"8011", "4010"})
        self.assertEqual([p["hash"] for p in catalog["items"] if p["scope"] == "global"], [catalog["default_global"]])

    def test_package_roles_cannot_be_swapped(self):
        self.assertEqual(request(**{"X-Global-Package-Hash": CATALOG.initial.hash})[0], 400)
        self.assertEqual(request(**{"X-Package-Hash": CATALOG.global_initial.hash})[0], 400)

    def test_complete_xml_is_analyzed(self):
        status, headers, payload = request()
        self.assertEqual(status, 200)
        report = json.loads(payload)
        self.assertEqual(report["conclusion"], "outside_package_scope")
        self.assertEqual(report["summaries"]["cadoc"]["rules"], 31)
        self.assertIn(b"no-store", headers)

    def test_cross_origin_and_rebinding_are_rejected(self):
        for override in [{"Origin":"https://outside.example"}, {"Host":"outside.example:8765"}, {"X-CADOC-Request":None}, {"Origin":None}]:
            with self.subTest(override=override):
                self.assertEqual(request(**override)[0], 403)

    def test_content_type_and_request_size(self):
        self.assertEqual(request(**{"Content-Type":"text/plain"})[0], 415)
        self.assertEqual(request(**{"Content-Length":str(26*1024*1024)})[0], 413)
        self.assertEqual(request(**{"Content-Length":"invalid"})[0], 400)
        self.assertEqual(request(**{"Content-Length":None})[0], 400)
        self.assertEqual(request(**{"Transfer-Encoding":"chunked"})[0], 400)

    def test_empty_xml_is_a_validation_result(self):
        status, _, payload = request(body=b'')
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(payload)["results"][0]["id"], "VCRD1005")
        self.assertEqual(json.loads(payload)["results"][0]["status"], "failed")

    def test_private_files_and_unknown_routes_are_not_served(self):
        for path in ["/data/db/cadoc_dd.sqlite3", "/../README.md", "/schemas/cadocs/8011/v01/esquema_8011_v01.xsd", "/docs/sources/8011/regras_DOC_8011_XML.xlsx"]:
            with self.subTest(path=path):
                self.assertEqual(request("GET", path, b'')[0], 404)
        self.assertEqual(request("POST", "/api/unknown")[0], 404)

    def test_ui_assets_and_catalog_are_served(self):
        for path in preview.ROUTES:
            with self.subTest(path=path):
                status, headers, payload = request("GET", path, b'')
                self.assertEqual(status, 200)
                self.assertIn(b"Content-Security-Policy", headers)
                self.assertTrue(payload)


if __name__ == "__main__":
    unittest.main()
