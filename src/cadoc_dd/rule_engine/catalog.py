"""Cadastro local de rascunhos e publicação revisada, sem afrouxar regras herdadas."""

from copy import deepcopy
import json
from pathlib import Path
import re

from cadoc_dd.persistence.store import ConflictError, new_id, now
from cadoc_dd.rule_engine.package import PackageError, build_package, canonical, builtin_packages
from cadoc_dd.rule_engine.global_rules import load_global_package


def version_tuple(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", value):
        raise ValueError("Versão deve usar MAJOR.MINOR.PATCH, por exemplo 1.1.0.")
    return tuple(map(int, value.split(".")))


class Catalog:
    def __init__(self, store):
        self.store = store
        self.builtins, self.default_code = builtin_packages()
        self.initial = self.builtins[self.default_code]
        for package in self.builtins.values():
            self.store.register_package(package)
        self.global_initial = load_global_package()
        self.store.register_package(self.global_initial)
        self.root = store.data_dir / "rules"
        (self.root / "drafts").mkdir(parents=True, exist_ok=True)
        (self.root / "releases").mkdir(parents=True, exist_ok=True)

    def _export_draft(self, draft):
        target = self.root / "drafts" / f"{draft['id']}.json"
        temporary = target.with_suffix(f".{new_id()}.tmp")
        temporary.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(target)

    def get(self, draft_id):
        with self.store.connect() as db:
            row = db.execute("SELECT * FROM drafts WHERE id=?", (draft_id,)).fetchone()
        if row is None:
            raise KeyError("Rascunho não encontrado.")
        return {**dict(row), "payload": json.loads(row["payload"])}

    def list(self):
        with self.store.connect() as db:
            return [{**dict(row), "payload": json.loads(row["payload"])} for row in db.execute("SELECT * FROM drafts ORDER BY updated_at DESC")]

    def create(self, parent_hash, version):
        parent = self.store.package(parent_hash)
        if version_tuple(version) <= version_tuple(parent.manifest["version"]):
            raise ValueError("A nova versão deve ser maior que a versão de origem.")
        if any(p["package_id"] == parent.manifest["id"] and p["version"] == version for p in self.store.packages()):
            raise ConflictError("Versão já cadastrada.")
        manifest = deepcopy(parent.manifest)
        manifest.update(version=version, status="draft")
        identifier = new_id()
        payload = {"manifest": manifest, "rules": deepcopy(parent.rules)}
        with self.store.connect() as db:
            db.execute("INSERT INTO drafts VALUES (?,?,?,?,?,NULL)", (identifier, parent_hash, 1, canonical(payload), now()))
        draft = self.get(identifier)
        self._mirror_draft(draft)
        return draft

    def validate(self, draft, payload):
        if not isinstance(payload, dict) or set(payload) != {"manifest", "rules"}:
            raise ValueError("Rascunho deve conter somente manifest e rules.")
        parent = self.store.package(draft["parent_hash"])
        # Não se tenta inferir equivalência de regex/fórmulas. Regras adicionais
        # são cumulativas; condições herdadas devem permanecer idênticas.
        expected = deepcopy(parent.manifest)
        expected.update(version=draft["payload"]["manifest"]["version"], status="draft")
        if payload["manifest"] != expected:
            raise ValueError("Os metadados e o escopo do pacote de origem são preservados.")
        package = build_package(payload["manifest"], payload["rules"], contract=parent.snapshot["engine_contract"],
                                catalog=parent.snapshot["dimension_catalog"])
        inherited = {rule["id"]: rule for rule in package.rules}
        for rule in parent.rules:
            if inherited.get(rule["id"]) != rule:
                raise ValueError(f"A regra herdada {rule['id']} não pode ser removida ou alterada. Acrescente uma restrição complementar.")
        return package

    def save(self, draft_id, revision, payload):
        draft = self.get(draft_id)
        if draft["published_hash"]:
            raise ConflictError("Versão já publicada. Crie outro rascunho.")
        self.validate(draft, payload)
        with self.store.connect() as db:
            cursor = db.execute("UPDATE drafts SET payload=?,revision=revision+1,updated_at=? WHERE id=? AND revision=? AND published_hash IS NULL", (canonical(payload), now(), draft_id, revision))
            if cursor.rowcount != 1:
                raise ConflictError("Rascunho alterado em outra sessão. Recarregue antes de salvar.")
        draft = self.get(draft_id)
        self._mirror_draft(draft)
        return draft

    def publish(self, draft_id, revision, reviewer, reason, confirmed):
        if confirmed is not True or not isinstance(reviewer, str) or not reviewer.strip() or not isinstance(reason, str) or not reason.strip():
            raise ValueError("Informe o revisor, a justificativa e a confirmação de revisão.")
        if len(reviewer) > 120 or len(reason) > 2000:
            raise ValueError("Nome ou justificativa acima do limite.")
        draft = self.get(draft_id)
        if draft["published_hash"] or draft["revision"] != revision:
            raise ConflictError("Rascunho já publicado ou desatualizado.")
        validated = self.validate(draft, draft["payload"])
        manifest = deepcopy(draft["payload"]["manifest"])
        manifest["status"] = "reviewed"
        if manifest.get("limitations"):
            manifest["limitations"][0] = "Pacote revisado localmente. Revisão local não equivale a certificação regulatória."
        package = build_package(manifest, draft["payload"]["rules"], contract=validated.snapshot["engine_contract"],
                                catalog=validated.snapshot["dimension_catalog"])
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM packages WHERE package_id=? AND version=?", (manifest["id"], manifest["version"])).fetchone():
                raise ConflictError("Esta versão já foi publicada por outro rascunho.")
            cursor = db.execute("UPDATE drafts SET published_hash=? WHERE id=? AND revision=? AND published_hash IS NULL", (None, draft_id, revision))
            if cursor.rowcount != 1:
                raise ConflictError("Rascunho alterado durante a revisão.")
            self.store.register(db, package)
            db.execute("INSERT INTO reviews VALUES (?,?,?,?)", (package.hash, reviewer.strip(), reason.strip(), now()))
            db.execute("UPDATE drafts SET published_hash=? WHERE id=?", (package.hash, draft_id))
            db.execute("INSERT INTO audit_events(target,action,actor,occurred_at,details) VALUES (?,?,?,?,?)", (package.hash, "package_reviewed", reviewer.strip(), now(), canonical({"reason": reason.strip(), "draft": draft_id, "revision": revision})))
        response = {"hash": package.hash, "version": manifest["version"], "status": "reviewed"}
        try:
            self.export_package(package)
            self._export_draft(self.get(draft_id))
        except (OSError, ConflictError):
            response["export_warning"] = "Versão salva no banco, mas a cópia JSON externa não pôde ser gravada. O snapshot foi preservado."
        return response

    def _mirror_draft(self, draft):
        try:
            self._export_draft(draft)
        except OSError:
            draft["export_warning"] = "Rascunho salvo no banco; cópia JSON externa indisponível."

    def export_package(self, package):
        directory = self.root / "releases" / package.hash
        directory.mkdir(exist_ok=True)
        for name, value in [("manifest.json", package.manifest), ("rules.json", package.rules), ("snapshot.json", package.snapshot)]:
            target = directory / name
            serialized = canonical(value)
            if target.exists():
                if target.read_text(encoding="utf-8") != serialized:
                    raise ConflictError("Exportação local alterada; snapshot registrado foi preservado.")
            else:
                with target.open("x", encoding="utf-8") as out:
                    out.write(serialized)
        return directory
