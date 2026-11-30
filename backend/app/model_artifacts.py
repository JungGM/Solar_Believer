"""Content-addressed trained model bytes shared through PostgreSQL."""
import hashlib
import os
from pathlib import Path, PurePosixPath
import tempfile

from sqlalchemy import BigInteger, CheckConstraint, DateTime, JSON, LargeBinary, String, func, select, text
from sqlalchemy.orm import Mapped, Session, mapped_column

from .db import Base
from .models import ModelVersion, TrainingRun


class ModelArtifactBlob(Base):
    __tablename__ = "model_artifact_blobs"
    __table_args__ = (CheckConstraint("length(sha256) = 64"),
                     CheckConstraint("size_bytes > 0 AND length(content) = size_bytes"))
    sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    content: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    artifact_format: Mapped[str] = mapped_column(String(40))
    manifest: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())


def publish_models(session: Session, bundles, run_metadata):
    """Caller commits one transaction. Existing versions and approvals are immutable."""
    if session.get_bind().dialect.name == "postgresql":
        session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key":71439020261130})
    existing = {}
    for b in bundles:
        if not b["content"] or hashlib.sha256(b["content"]).hexdigest() != b["sha256"]:
            raise ValueError("Invalid model content hash")
        row = session.scalar(select(ModelVersion).where(ModelVersion.version == b["version"]))
        if row is not None and row.sha256 != b["sha256"]:
            raise ValueError(f"Version {b['version']} already names a different immutable artifact")
        existing[b["version"]] = row
    missing = [b for b in bundles if existing[b["version"]] is None]
    run = None
    if missing:
        run = TrainingRun(**run_metadata)
        session.add(run)
        session.flush()
    receipt = []
    for b in bundles:
        blob = session.get(ModelArtifactBlob,b["sha256"])
        if blob is None:
            blob = ModelArtifactBlob(sha256=b["sha256"],content=b["content"],size_bytes=len(b["content"]),
                                     artifact_format="joblib",manifest=b["manifest"])
            session.add(blob)
        elif blob.size_bytes != len(b["content"]) or hashlib.sha256(blob.content).hexdigest() != b["sha256"]:
            raise ValueError("Stored artifact checksum mismatch")
        row = existing[b["version"]]
        added = row is None
        if added:
            row = ModelVersion(version=b["version"],training_run_id=run.id,artifact_path=b["artifact_path"],
                sha256=b["sha256"],feature_schema=b["feature_schema"],metrics=b["metrics"],status="candidate",active=False)
            session.add(row)
        session.flush()
        receipt.append(dict(version=row.version,model_version_id=row.id,sha256=row.sha256,
            bytes=blob.size_bytes,status=row.status,active=row.active,inserted=added))
    return receipt


def verified_database_bytes(session: Session, version):
    row = session.scalar(select(ModelVersion).where(ModelVersion.version == version))
    if row is None:
        raise ValueError(f"Unknown model version: {version}")
    blob = session.get(ModelArtifactBlob,row.sha256)
    if blob is None:
        raise ValueError("Model bytes are not stored in the database")
    content = blob.content
    if len(content) != blob.size_bytes or hashlib.sha256(content).hexdigest() != row.sha256:
        raise ValueError("Database model checksum mismatch")
    return row, content


def restore_model(session: Session, version, destination):
    """Copy verified bytes; never deserialize a model or overwrite a different file."""
    row, content = verified_database_bytes(session,version)
    relative = PurePosixPath(row.artifact_path)
    if relative.is_absolute() or ".." in relative.parts or "\\" in row.artifact_path or ":" in row.artifact_path:
        raise ValueError("Unsafe artifact path")
    root = Path(destination).resolve()
    target = (root/row.artifact_path).resolve()
    if not target.is_relative_to(root):
        raise ValueError("Artifact path escapes destination")
    if target.exists():
        if hashlib.sha256(target.read_bytes()).hexdigest() != row.sha256:
            raise FileExistsError("Destination already contains a different model")
        return target
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(content)
    try:
        os.replace(temporary,target)
    finally:
        temporary.unlink(missing_ok=True)
    return target
