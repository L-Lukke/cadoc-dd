"""Identificação antecipada e documentos individuais em lotes mistos."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading

from playwright.sync_api import sync_playwright, expect

from browser_level1 import preview, ROOT


def main():
    with TemporaryDirectory() as temporary:
        server = preview.create_server(0, temporary)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch()
                page = browser.new_page(viewport={"width": 1440, "height": 1000})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_address[1]}")
                expect(page.locator("#analysis-package option")).to_have_count(3)
                current = (ROOT / "examples/8011/8011_valido_202609.xml").read_bytes()
                previous = (ROOT / "examples/8011/8011_anterior_202608.xml").read_bytes()
                cadoc4010 = (ROOT / "examples/4010/4010_valido_202609.xml").read_bytes()
                page.locator("#cadoc-input").set_input_files([
                    {"name": "nome-nao-identifica-4010.xml", "mimeType": "application/xml", "buffer": current},
                    {"name": "balancete.xml", "mimeType": "application/xml", "buffer": cadoc4010},
                ])
                first = page.locator(".cadoc-file").filter(has=page.locator(".cadoc-identified", has_text="CADOC 8011"))
                second = page.locator(".cadoc-file").filter(has=page.locator(".cadoc-identified", has_text="CADOC 4010"))
                expect(first.locator(".supporting-field")).to_have_count(6)
                expect(second.locator(".supporting-field")).to_have_count(13)
                expect(first.locator(".document-notice")).to_contain_text("Para completar a análise do CADOC 8011")
                assert first.locator(".document-notice").evaluate("el => getComputedStyle(el).backgroundColor") == "rgb(255, 246, 217)"
                expect(second.locator('[data-requirement="previous-xml"]')).to_have_count(0)
                expect(second.locator('[data-requirement="reporting-exemption"]')).to_contain_text("Se aplicável")
                assert not server.store.history(), "Identificação não deve salvar execução."
                first.locator('[data-requirement="previous-xml"] input[type="file"]').set_input_files(
                    {"name": "anterior-instituicao-a.xml", "mimeType": "application/xml", "buffer": previous})
                first.locator('[data-requirement="cnpj-register"] input[type="file"]').set_input_files(
                    {"name": "receita.csv", "mimeType": "text/csv", "buffer": b"cnpj\n00000000"})
                second.locator('[data-requirement="cosif"] input[type="file"]').set_input_files(
                    {"name": "cosif.csv", "mimeType": "text/csv", "buffer": b"conta\n1000000000"})
                first.locator('[data-requirement="previous-xml"] input[type="file"]').set_input_files(
                    {"name": "errado.pdf", "mimeType": "application/pdf", "buffer": b"invalid"})
                expect(page.locator("#file-feedback")).to_contain_text("selecione .xml")
                expect(first).to_contain_text("anterior-instituicao-a.xml")
                # A identificação de outro arquivo preserva as escolhas anteriores.
                page.locator("#cadoc-input").set_input_files({"name": "outra-instituicao.xml", "mimeType": "application/xml", "buffer": current.replace(b'cnpj="00000000"', b'cnpj="11111111"')})
                third = page.locator(".cadoc-file").filter(has=page.locator(".cadoc-identified", has_text="11111111"))
                expect(third.locator(".supporting-field")).to_have_count(6)
                third.locator('[data-requirement="previous-xml"] input[type="file"]').set_input_files(
                    {"name": "anterior-instituicao-b.xml", "mimeType": "application/xml", "buffer": previous.replace(b'cnpj="00000000"', b'cnpj="11111111"')})
                expect(page.locator("#aux-count")).to_have_text("4")
                page.locator("#current-period").fill("202610")
                page.screenshot(path="/tmp/cadoc-dd-document-fields.png", full_page=True)
                page.locator("#analyze-button").click()
                expect(page.locator("#file-feedback")).to_contain_text("3 de 3 análise(s) salva(s)")
                reports = {}
                for link in page.get_by_role("link", name="Baixar JSON", exact=True).all():
                    with page.expect_download() as download:
                        link.click()
                    report = json.loads(Path(download.value.path()).read_text(encoding="utf-8"))
                    reports[report["file"]["name"]] = report
                a = reports["nome-nao-identifica-4010.xml"]
                b = reports["balancete.xml"]
                c = reports["outra-instituicao.xml"]
                assert [item["name"] for item in a["attachments"]] == ["receita.csv"]
                assert [item["name"] for item in b["attachments"]] == ["cosif.csv"]
                assert c["attachments"] == []
                for report, filename in [(a, "anterior-instituicao-a.xml"), (c, "anterior-instituicao-b.xml")]:
                    assert report["previous_document"]["file"]["name"] == filename
                    assert next(r for r in report["results"] if r["id"] == "A001")["status"] == "passed"
                assert next(r for r in a["results"] if r["id"] == "E002")["status"] == "not_evaluated"
                assert next(r for r in b["results"] if r["id"] == "LOCAL4010-COSIF")["status"] == "not_evaluated"
                page.locator("#clear-files").click()
                expect(page.locator(".cadoc-file")).to_have_count(0)
                page.locator("#cadoc-input").set_input_files([
                    {"name": "desconhecido.xml", "mimeType": "application/xml", "buffer": current.replace(b'"8011"', b'"9999"')},
                    {"name": "invalido.xml", "mimeType": "application/xml", "buffer": b"<documento>"},
                ])
                expect(page.locator("#file-list")).to_contain_text("sem pacote de validação")
                expect(page.locator("#file-list")).to_contain_text("XML inválido")
                expect(page.locator(".supporting-field")).to_have_count(0)
                page.set_viewport_size({"width": 390, "height": 844})
                page.locator("#clear-files").click()
                page.locator("#cadoc-input").set_input_files(str(ROOT / "examples/8011/8011_valido_202609.xml"))
                expect(page.locator(".supporting-field")).to_have_count(6)
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                assert not errors, errors
                browser.close()
                print("OK: identificação pelo XML, avisos amarelos, campos por CADOC e isolamento de anexos e documentos anteriores.")
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    main()
