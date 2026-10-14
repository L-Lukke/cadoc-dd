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
    def test_complete_xml_is_analyzed(self):
        status, headers, payload = request()
        self.assertEqual(status, 200)
        report = json.loads(payload)
        self.assertEqual(report["conclusion"], "outside_package_scope")
        self.assertEqual(report["summary"]["rules"], 31)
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
