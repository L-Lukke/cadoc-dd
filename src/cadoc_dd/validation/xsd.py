"""Validação pelo XSD local original, sem reescrever suas restrições."""

from io import BytesIO
from lxml import etree

from cadoc_dd.ingestion.xml_reader import safe_parser


def compile_schema(raw: bytes):
    tree = etree.parse(BytesIO(raw), safe_parser())
    if tree.docinfo.doctype or tree.xpath(
        "//xs:include | //xs:import | //xs:redefine",
        namespaces={"xs": "http://www.w3.org/2001/XMLSchema"},
    ):
        raise ValueError("XSD com referências externas não suportado neste motor.")
    return etree.XMLSchema(tree)


def validate_schema(schema, tree):
    if schema.validate(tree):
        return []
    # Mensagens do libxml podem conter valores sensíveis; expor apenas tipo e local.
    return [
        {"path": item.path or "/", "line": item.line, "expected": "Estrutura e tipos do XSD",
         "observed": item.type_name}
        for item in schema.error_log
    ]
