"""Fluxo A001 no navegador com upload, histórico, PDF e reexecução."""

from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import threading

from playwright.sync_api import sync_playwright, expect
from pypdf import PdfReader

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
                current = str(ROOT / "examples/8011/8011_valido_202609.xml")
                previous = str(ROOT / "examples/8011/8011_anterior_202608.xml")
                page.locator("#cadoc-input").set_input_files(current)
                page.locator("#current-period").fill("202610")
                page.locator(".cadoc-file .previous-mode").select_option("upload")
                page.locator('.cadoc-file [data-requirement="previous-xml"] input[type="file"]').set_input_files(previous)
                page.locator("#analyze-button").click()
                expect(page.locator("#file-feedback")).to_contain_text("1 de 1 análise(s) salva(s)")
                reference = page.locator("#analysis-results .reference-result")
                expect(reference).to_contain_text("A001 · Sem achados")
                expect(reference).to_contain_text("8011_anterior_202608.xml")
                reference.get_by_text("Valores comparados (18 de 18)", exact=True).click()
                expect(reference).to_contain_text("saldoAnterior")
                expect(reference).to_contain_text("saldoAtual")
                page.screenshot(path="/tmp/cadoc-dd-cross-period.png", full_page=True)
                with page.expect_download() as download:
                    page.get_by_role("link", name="XML anterior", exact=True).click()
                assert Path(download.value.path()).read_bytes() == Path(previous).read_bytes()
                with page.expect_download() as download:
                    page.get_by_role("link", name="Baixar PDF", exact=True).click()
                pdf = Path(download.value.path()).read_bytes()
                text = "\n".join(p.extract_text() for p in PdfReader(BytesIO(pdf)).pages)
                for value in ("8011_anterior_202608.xml", "8011_valido_202609.xml", "Comparação entre competências", "18 de 18"):
                    assert value in text, value
                Path("/tmp/cadoc-dd-cross-period.pdf").write_bytes(pdf)
                page.reload()
                page.locator('nav [data-view="history"]').click()
                expect(page.locator(".history-row")).to_have_count(1)
                page.get_by_role("button", name="Reexecutar mesma versão").click()
                expect(page.locator(".history-row")).to_have_count(2)
                expect(page.locator("#history-detail .reference-result")).to_contain_text("A001 · Sem achados")

                # O histórico recebe a competência anterior como documento principal.
                page.locator('nav [data-view="upload"]').click()
                page.locator("#cadoc-input").set_input_files(previous)
                page.locator("#current-period").fill("202610")
                page.locator(".cadoc-file .previous-mode").select_option("none")
                page.locator("#analyze-button").click()
                expect(page.locator("#file-feedback")).to_contain_text("1 de 1 análise(s) salva(s)")
                page.locator("#clear-files").click()
                page.locator("#cadoc-input").set_input_files(current)
                page.locator(".cadoc-file .previous-mode").select_option("auto")
                page.locator("#analyze-button").click()
                expect(page.locator("#analysis-results .reference-result")).to_contain_text("A001 · Sem achados")
                expect(page.locator("#analysis-results .reference-result")).to_contain_text("Execução de origem:")

                # Seleção manual pelo histórico e execução sem fonte anterior.
                page.locator('nav [data-view="history"]').click()
                row = page.locator(".history-row").filter(has=page.locator("strong", has_text="8011_anterior_202608.xml"))
                row.get_by_role("button", name="Usar como anterior").click()
                expect(page.locator(".cadoc-file .previous-mode")).to_have_value("history")
                expect(page.locator(".cadoc-file .previous-choice")).to_have_text("8011_anterior_202608.xml")
                page.locator("#analyze-button").click()
                expect(page.locator("#analysis-results .reference-result")).to_contain_text("A001 · Sem achados")
                page.locator(".cadoc-file .previous-mode").select_option("none")
                page.locator("#analyze-button").click()
                expect(page.locator("#analysis-results .reference-result")).to_contain_text("A001 · Não avaliada")
                page.set_viewport_size({"width": 390, "height": 844})
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                assert not errors, errors
                browser.close()
                print("OK: A001 por upload e histórico, seleção automática/manual, valores, PDF, download dos dois XMLs e reexecução.")
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    main()
