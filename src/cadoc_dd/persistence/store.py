"""SQLite local: gravações transacionais, snapshots e artefatos imutáveis."""

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from cadoc_dd.rule_engine.package import ROOT, PackageError, canonical, digest, from_snapshot


def now():
    return datetime.now(timezone.utc).isoformat()


def new_id():
    return uuid4().hex


class ConflictError(ValueError):
    pass


class Store:
    def __init__(self, data_dir=None):
        self.data_dir = Path(data_dir or ROOT / "data").resolve()
        self.path = self.data_dir / "db/cadoc_dd.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > 2:
                raise RuntimeError("Banco criado por versão mais recente do aplicativo.")
            migrations = {1: "001_initial.sql", 2: "002_run_references.sql"}
            for target, filename in migrations.items():
                if version >= target:
                    continue
                sql = (ROOT / "database/migrations" / filename).read_text(encoding="utf-8")
                for statement in sql.split(";"):
                    if statement.strip():
                        db.execute(statement)
                db.execute(f"PRAGMA user_version={target}")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def register(db, package):
        existing = db.execute("SELECT hash FROM packages WHERE package_id=? AND version=?",
                              (package.manifest["id"], package.manifest["version"])).fetchone()
        if existing and existing["hash"] != package.hash:
            raise ConflictError("Esta versão já existe com outro conteúdo. Crie uma nova versão.")
        db.execute("INSERT OR IGNORE INTO packages VALUES (?,?,?,?,?,?)",
                   (package.hash, package.manifest["id"], package.manifest["version"],
                    package.manifest["status"], canonical(package.snapshot), now()))

    def register_package(self, package):
        with self.connect() as db:
            self.register(db, package)

    def package(self, fingerprint):
        with self.connect() as db:
            row = db.execute("SELECT snapshot FROM packages WHERE hash=?", (fingerprint,)).fetchone()
        if row is None:
            raise KeyError("Pacote não encontrado.")
        package = from_snapshot(json.loads(row["snapshot"]))
        if package.hash != fingerprint:
            raise PackageError("Snapshot de regras corrompido.")
        return package

    def packages(self):
        with self.connect() as db:
            items = []
            for row in db.execute("SELECT p.hash, p.package_id, p.version, p.status, p.created_at, p.snapshot, r.reviewer, r.reason FROM packages p LEFT JOIN reviews r ON r.package_hash=p.hash ORDER BY p.created_at DESC"):
                item = dict(row)
                manifest = json.loads(item.pop("snapshot"))["manifest"]
                item.update(cadoc=manifest.get("cadoc"), layout=manifest.get("layout"), scope=manifest.get("scope", "cadoc"))
                items.append(item)
            return items

    def create_batch(self, label="Lote local"):
        identifier = new_id()
        with self.connect() as db:
            db.execute("INSERT INTO batches VALUES (?,?,?)", (identifier, label[:200], now()))
        return identifier

    def save_run(self, report, raw, pdf, package, previous_raw=None):
        storage = report["storage"]
        global_package = from_snapshot(report["global_package"]["snapshot"])
        if global_package.hash != report["global_package"]["sha256"]:
            raise PackageError("Snapshot global difere do hash registrado.")
        reference = report.get("previous_document", {}).get("file")
        if (reference is None) != (previous_raw is None):
            raise ValueError("Documento anterior diverge do resultado da análise.")
        if reference and (digest(previous_raw) != reference["sha256"] or len(previous_raw) != reference["bytes"]):
            raise ValueError("Hash ou tamanho do documento anterior não confere.")
        with self.connect() as db:
            self.register(db, package)
            self.register(db, global_package)
            if not db.execute("SELECT 1 FROM batches WHERE id=?", (storage["batch_id"],)).fetchone():
                raise KeyError("Lote não encontrado.")
            db.execute("INSERT INTO files VALUES (?,?,?,?,?,?,?)", (storage["file_id"], storage["batch_id"], "cadoc", report["file"]["name"], digest(raw), len(raw), raw))
            db.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?,?)", (storage["run_id"], storage["batch_id"], storage["file_id"], package.hash, report["executed_at"], report["conclusion"], canonical(report), storage.get("replay_of")))
            if reference:
                db.execute("INSERT INTO run_references VALUES (?,?,?,?,?)", (storage["run_id"], reference["name"], reference["sha256"], reference["bytes"], previous_raw))
            for result in report["results"]:
                db.execute("INSERT INTO check_results VALUES (?,?,?,?,?,?,?)", (storage["run_id"], result["id"], result["dimension"], result["severity"], result["status"], result["occurrences"], canonical(result)))
                db.executemany("INSERT INTO findings VALUES (?,?,?,?)", [(storage["run_id"], result["id"], i, canonical(e)) for i, e in enumerate(result["evidence"])])
            db.execute("INSERT INTO reports VALUES (?,?,?,?)", (storage["run_id"], report["pdf_template_version"], digest(pdf), pdf))
            db.execute("INSERT INTO audit_events(target,action,actor,occurred_at,details) VALUES (?,?,?,?,?)", (storage["run_id"], "analysis_saved", "local", now(), canonical({"package_hash": package.hash})))

    def attach(self, batch_id, name, raw):
        identifier = new_id()
        with self.connect() as db:
            if not db.execute("SELECT 1 FROM batches WHERE id=?", (batch_id,)).fetchone():
                raise KeyError("Lote não encontrado.")
            db.execute("INSERT INTO files VALUES (?,?,?,?,?,?,?)", (identifier, batch_id, "auxiliary", name, digest(raw), len(raw), raw))
        return {"id": identifier, "name": name, "sha256": digest(raw), "size": len(raw), "status": "not_evaluated"}

    def attachments(self, batch_id):
        with self.connect() as db:
            return [dict(r) for r in db.execute("SELECT id,name,sha256,size FROM files WHERE batch_id=? AND kind='auxiliary' ORDER BY id", (batch_id,))]

    def attachment(self, batch_id, file_id):
        with self.connect() as db:
            row = db.execute("SELECT name,sha256,content FROM files WHERE id=? AND batch_id=? AND kind='auxiliary'", (file_id, batch_id)).fetchone()
        if row is None:
            raise KeyError("Documento anterior não encontrado neste lote.")
        if digest(row["content"]) != row["sha256"]:
            raise ValueError("Hash do documento anterior não confere.")
        return dict(row)

    def reference_candidates(self, code, period):
        with self.connect() as db:
            return [dict(r) for r in db.execute("""
                SELECT r.id,f.name,f.sha256 FROM runs r JOIN files f ON f.id=r.file_id
                WHERE json_extract(r.result_json, '$.file.document_code')=?
                  AND json_extract(r.result_json, '$.file.period')=?
                ORDER BY r.executed_at DESC, r.id DESC
            """, (code, period))]

    def history(self, limit=100, offset=0):
        with self.connect() as db:
            return [dict(r) for r in db.execute("SELECT r.id,r.batch_id,r.executed_at,r.conclusion,r.package_hash,r.replay_of,f.name FROM runs r JOIN files f ON f.id=r.file_id ORDER BY r.executed_at DESC LIMIT ? OFFSET ?", (limit, offset))]

    def report(self, run_id):
        with self.connect() as db:
            row = db.execute("SELECT result_json FROM runs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            raise KeyError("Execução não encontrada.")
        return json.loads(row["result_json"])

    def artifact(self, run_id, kind):
        with self.connect() as db:
            if kind == "pdf":
                row = db.execute("SELECT content,sha256 FROM reports WHERE run_id=?", (run_id,)).fetchone()
            elif kind == "previous":
                row = db.execute("SELECT content,sha256 FROM run_references WHERE run_id=?", (run_id,)).fetchone()
            else:
                row = db.execute("SELECT f.content,f.sha256 FROM files f JOIN runs r ON r.file_id=f.id WHERE r.id=?", (run_id,)).fetchone()
        if row is None:
            raise KeyError("Artefato não encontrado.")
        if digest(row["content"]) != row["sha256"]:
            raise ValueError("Hash do artefato não confere.")
        return row["content"]
