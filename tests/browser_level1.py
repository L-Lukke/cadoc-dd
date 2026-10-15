"""Teste opcional de ponta a ponta em Chromium, com dados e revisão fictícios."""

import importlib.util
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import threading

from playwright.sync_api import sync_playwright, expect
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("preview", ROOT / "scripts/preview.py")
preview = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preview)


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
                expect(page.locator("#global-package option")).to_have_count(1)
                raw = (ROOT / "tests/fixtures/8011/exemplo_8011_v01.xml").read_bytes().replace(b'"201903"', b'"202104"')
                page.locator("#cadoc-input").set_input_files({"name": "8011-teste.xml", "mimeType": "application/xml", "buffer": raw})
                page.locator("#aux-input").set_input_files({"name": "apoio.csv", "mimeType": "text/csv", "buffer": b"valor\n1"})
                page.locator("#current-period").fill("202610")
                page.locator("#analyze-button").click()
                expect(page.locator("#analysis-results")).to_contain_text("evidências pendentes")
                with page.expect_download() as download_info:
                    page.get_by_role("link", name="Baixar PDF", exact=True).click()
                downloaded = download_info.value
                pdf = Path(downloaded.path()).read_bytes()
                text = "\n".join(p.extract_text() for p in PdfReader(BytesIO(pdf)).pages)
                assert "apoio.csv" in text and "VCRD0005" in text
                Path("/tmp/cadoc-dd-level1.pdf").write_bytes(pdf)

                page.locator('nav [data-view="rules"]').click()
                page.locator("#draft-version").fill("1.1.0")
                page.get_by_role("button", name="Criar rascunho").click()
                expect(page.locator("#draft-editor")).to_be_visible()
                page.locator("#new-rule-id").fill("TESTE-CNPJ")
                page.locator("#rule-title").fill("Restrição sintética de CNPJ")
                page.locator("#rule-parameters").fill('{"selector":"/documento","attribute":"cnpj","pattern":"12345678","description":"Raiz de teste"}')
                page.locator("#rule-message").fill("CNPJ não atende à condição de teste")
                page.locator("#rule-source").fill("Teste automatizado")
                page.locator("#rule-location").fill("Caso sintético")
                page.get_by_role("button", name="Salvar regra", exact=True).click()
                expect(page.locator("#rules-feedback")).to_have_text("Regra salva e contrato validado.")
                page.locator("#reviewer").fill("Revisor fictício do teste")
                page.locator("#review-reason").fill("Teste de publicação, sem efeito em dados reais")
                page.locator("#review-confirm").check()
                page.get_by_role("button", name="Publicar versão revisada").click()
                expect(page.locator("#rules-feedback")).to_contain_text("Versão revisada publicada")
                page.locator('nav [data-view="upload"]').click()
                expect(page.locator("#package-label")).to_contain_text("1.1.0")
                page.locator("#analyze-button").click()
                expect(page.locator("#analysis-results")).to_contain_text("Inconsistências encontradas")
                expect(page.locator("#analysis-results")).to_contain_text("TESTE-CNPJ")
                page.screenshot(path="/tmp/cadoc-dd-level1.png", full_page=True)
                page.reload()
                page.locator('nav [data-view="history"]').click()
                expect(page.locator(".history-row")).to_have_count(2)
                page.get_by_role("button", name="Abrir resultado").first.click()
                expect(page.locator("#history-detail")).to_contain_text("TESTE-CNPJ")
                page.get_by_role("button", name="Reexecutar mesma versão").first.click()
                expect(page.locator(".history-row")).to_have_count(3)

                # Um lote misto deve escolher o pacote de cada XML no servidor.
                page.locator('nav [data-view="upload"]').click()
                page.locator("#analysis-package").select_option("")
                page.locator("#current-period").fill("202610")
                page.locator("#cadoc-input").set_input_files([
                    str(ROOT / "examples/4010/4010_valido_202609.xml"),
                    str(ROOT / "examples/8011/8011_valido_202609.xml"),
                ])
                page.locator("#analyze-button").click()
                expect(page.locator("#file-feedback")).to_contain_text("2 de 2 análise(s) salva(s)")
                expect(page.locator("#analysis-results .result-card")).to_have_count(2)
                expect(page.locator("#analysis-results")).to_contain_text("CADOC 4010")
                expect(page.locator("#analysis-results")).to_contain_text("CADOC 8011")
                with page.expect_download() as download_info:
                    page.get_by_role("link", name="Baixar PDF", exact=True).first.click()
                pdf4010 = PdfReader(download_info.value.path())
                assert "4010" in pdf4010.metadata.title
                text4010 = "\n".join(p.extract_text() for p in pdf4010.pages)
                assert "LOCAL4010-COSIF" in text4010 and "8011" not in text4010
                assert "Impacto se falhar" in text4010 and "Bloqueante" in text4010
                expect(page.locator("#analysis-results .result-card").first).to_contain_text("0 erros de execução")
                expect(page.locator("#analysis-results .result-card").first.locator(".result-rule").first).to_contain_text("Impacto se falhar: Bloqueante")
                page.locator('nav [data-view="rules"]').click()
                parent4010 = page.locator("#draft-parent option").filter(has_text="4010").first.get_attribute("value")
                page.locator("#draft-parent").select_option(parent4010)
                page.locator("#draft-version").fill("1.1.0")
                page.get_by_role("button", name="Criar rascunho").click()
                expect(page.locator("#draft-heading")).to_contain_text("CADOC 4010")
                expect(page.locator("#rule-dependencies")).to_have_value("LOCAL4010-XSD")
                page.locator("#rule-operator").select_option("period")
                assert '"format": "YYYY-MM"' in page.locator("#rule-parameters").input_value()
                parent_global = page.locator("#draft-parent option").filter(has_text="Globais").first.get_attribute("value")
                page.locator("#draft-parent").select_option(parent_global)
                page.locator("#draft-version").fill("1.1.0")
                page.get_by_role("button", name="Criar rascunho").click()
                expect(page.locator("#draft-heading")).to_contain_text("Regras globais")
                expect(page.locator("#rule-operator")).to_have_value("metadata_check")
                page.locator("#new-rule-id").fill("GLOBAL-TESTE-NOME")
                page.locator("#rule-title").fill("Condição de nome de teste")
                page.locator("#rule-parameters").fill('{"checks":[{"path":"file.name","equals":"permitido.xml"}]}')
                page.locator("#rule-message").fill("Nome diferente do esperado")
                page.locator("#rule-source").fill("Teste automatizado")
                page.locator("#rule-location").fill("Caso sintético")
                page.get_by_role("button", name="Salvar regra", exact=True).click()
                expect(page.locator("#rules-feedback")).to_have_text("Regra salva e contrato validado.")
                page.locator("#reviewer").fill("Revisor fictício")
                page.locator("#review-reason").fill("Teste de versão global")
                page.locator("#review-confirm").check()
                page.get_by_role("button", name="Publicar versão revisada").click()
                expect(page.locator("#rules-feedback")).to_contain_text("Versão revisada publicada")
                page.locator('nav [data-view="upload"]').click()
                expect(page.locator("#global-package option:checked")).to_contain_text("1.1.0")
                page.locator("#analyze-button").click()
                expect(page.locator("#file-feedback")).to_contain_text("2 de 2 análise(s) salva(s)")
                for card in page.locator("#analysis-results .result-card").all():
                    expect(card).to_contain_text("GLOBAL-TESTE-NOME")
                    expect(card).to_contain_text("Inconsistências encontradas")
                card = page.locator("#analysis-results .result-card").first
                card.locator(".result-filters label").filter(has_text="Estado").locator("select").select_option("")
                card.locator(".result-filters label").filter(has_text="Conjunto de regras").locator("select").select_option("global")
                expect(card.locator(".result-rule")).to_have_count(7)
                expect(card).to_contain_text("provenance.report_origin: CADOC DD")
                assert not errors, errors
                browser.close()
                print("OK: upload, PDF, revisão, histórico, reexecução, lote misto e publicação de regra global para ambos os CADOCs.")
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    main()
