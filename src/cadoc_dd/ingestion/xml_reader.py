"""Leitura limitada de XML, sem DTD, entidades externas ou acesso à rede."""

from dataclasses import dataclass
from io import BytesIO
import codecs
import re

from lxml import etree

MAX_BYTES = 25 * 1024 * 1024


class InputError(ValueError):
    pass


class DenyExternal(etree.Resolver):
    def resolve(self, url, public_id, context):
        raise InputError("Referências externas não são permitidas.")


def safe_parser():
    parser = etree.XMLParser(
        resolve_entities=False, load_dtd=False, no_network=True,
        recover=False, huge_tree=False, remove_comments=False,
    )
    parser.resolvers.add(DenyExternal())
    return parser


@dataclass
class Document:
    tree: etree._ElementTree
    declaration: dict


def read_xml(raw: bytes) -> Document:
    if len(raw) > MAX_BYTES:
        raise InputError("Arquivo acima de 25 MB.")
    if not raw.strip():
        raise InputError("Arquivo vazio.")
    # Detecta também declarações UTF-16 e EBCDIC sem transcodificar UTF-8/Latin-1.
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        text = raw.decode("utf-16")
    elif raw[:4] in (b"\x00<\x00?", b"<\x00?\x00"):
        text = raw.decode("utf-16-be" if raw[0] == 0 else "utf-16-le")
    elif raw.startswith(b"\x4c\x6f\xa7\x94"):
        text = raw.decode("cp037")
    else:
        text = raw.decode("latin-1").removeprefix("ï»¿")
    if re.search(r"<!DOCTYPE\s", text):
        raise InputError("DTD e entidades não são permitidos.")
    match = re.match(r"<\?xml\s+(.+?)\?>", text, flags=re.S)
    declaration = dict((name, value) for name, _, value in re.findall(
        r'''(version|encoding)\s*=\s*(["'])(.*?)\2''', match.group(1) if match else ""
    ))
    # libxml2 não oferece EBCDIC em todas as compilações. A entrada é decodificada
    # pelo codec padrão e a declaração original permanece disponível à regra.
    parse_raw = raw
    if raw.startswith(b"\x4c\x6f\xa7\x94"):
        parse_raw = re.sub(r'''encoding\s*=\s*(["']).*?\1''', 'encoding="UTF-8"', text, count=1).encode("utf-8")
    try:
        tree = etree.parse(BytesIO(parse_raw), safe_parser())
    except etree.XMLSyntaxError as exc:
        line, column = exc.position
        raise InputError(f"XML inválido na linha {line}, coluna {column}.") from exc
    if tree.docinfo.doctype:
        raise InputError("DTD não permitido.")
    return Document(tree, declaration)
