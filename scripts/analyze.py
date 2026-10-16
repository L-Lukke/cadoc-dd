"""Analisa um XML local e emite JSON; códigos: 0 sem erros, 1 achados, 2 erro, 3 pendências."""

import argparse
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cadoc_dd.application.workflow import execute
from cadoc_dd.persistence.store import Store, ConflictError
from cadoc_dd.ingestion.xml_reader import InputError, MAX_BYTES
from cadoc_dd.rule_engine.package import PackageError, load_package
from cadoc_dd.rule_engine.global_rules import load_global_package


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("xml", type=Path)
    parser.add_argument("--package", type=Path, help="Pacote explícito; padrão: detectar pelo codigoDocumento do XML")
    parser.add_argument("--global-package", type=Path, help="Diretório da versão de regras globais")
    parser.add_argument("--current-period", help="Competência corrente AAAAMM; padrão: mês local")
    previous = parser.add_mutually_exclusive_group()
    previous.add_argument("--previous-xml", type=Path, help="XML da competência anterior; padrão: busca no histórico")
    previous.add_argument("--previous-run", help="ID da execução com o documento anterior")
    previous.add_argument("--no-previous", action="store_true", help="Executar sem buscar o documento anterior")
    parser.add_argument("--output", type=Path, help="Destino JSON; se omitido, usa a saída padrão")
    parser.add_argument("--pdf", type=Path, help="Exportar também o PDF (arquivo novo)")
    parser.add_argument("--data-dir", type=Path, help="Pasta do banco local")
    args = parser.parse_args()
    try:
        destinations = [p for p in (args.output, args.pdf) if p]
        if len({p.resolve() for p in destinations}) != len(destinations):
            raise InputError("Os destinos JSON e PDF devem ser diferentes.")
        if any(p.exists() or p.resolve() == args.xml.resolve() for p in destinations):
            raise InputError("Os arquivos de saída devem ser novos.")
        with args.xml.open("rb") as source:
            raw = source.read(MAX_BYTES + 1)
        previous_raw = None
        if args.previous_xml:
            with args.previous_xml.open("rb") as source:
                previous_raw = source.read(MAX_BYTES + 1)
        store = Store(args.data_dir)
        report = execute(store, raw, filename=args.xml.name, package=load_package(args.package) if args.package else None, current_period=args.current_period,
                         global_package=load_global_package(args.global_package), entry_point="cli",
                         previous_raw=previous_raw, previous_name=args.previous_xml.name if args.previous_xml else "anterior.xml",
                         previous_run_id=args.previous_run, previous_mode="none" if args.no_previous else "auto")
        text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            # Evita sobrescrever uma evidência de execução anterior.
            with args.output.open("x", encoding="utf-8") as output:
                output.write(text)
        else:
            print(text, end="")
        if args.pdf:
            with args.pdf.open("xb") as output:
                output.write(store.artifact(report["storage"]["run_id"], "pdf"))
        return {"execution_error": 2, "inconsistencies": 1, "pending_evidence": 3, "outside_package_scope": 3, "unsupported_document": 3}.get(report["conclusion"], 0)
    except (OSError, InputError, PackageError, ConflictError, sqlite3.Error) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 2
    except Exception:
        print("Erro interno na análise ou geração do PDF. Nenhuma aprovação foi atribuída.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
