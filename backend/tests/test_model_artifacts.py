import hashlib

import pytest
from sqlalchemy import func, select

from backend.app.model_artifacts import ModelArtifactBlob, publish_models, restore_model, verified_database_bytes
from backend.app.model_analysis import ModelAnalysisVariant
from backend.app.models import ModelVersion, TrainingRun, utcnow


def bundle(version="Ver2_1", content=b"verified-model-bytes"):
    return dict(version=version,content=content,sha256=hashlib.sha256(content).hexdigest(),
        artifact_path=f"jma_macro_v2/{version}.joblib",feature_schema={"labels_required":False},
        metrics={"capacity_target_passed":None},manifest={"version":version,"weights":{"one":1.}})


def run():
    return dict(status="completed",cutoff_at=utcnow(),data_snapshot="test",metrics={},note="test")


def test_publish_restore_is_idempotent_and_preserves_existing_models(factory,tmp_path):
    with factory.begin() as s:
        s.add(ModelVersion(version="Ver1_1",artifact_path="old.joblib",sha256="a"*64,
            feature_schema={},metrics={},status="approved",active=True,approved_by="existing"))
        s.add(ModelAnalysisVariant(id="Ver1_1",family="Ver1",definition={"user_edit":True},revision=7))
        receipt=publish_models(s,[bundle(),bundle("Ver2_2")],run())
        assert all(r["status"]=="candidate" and not r["active"] for r in receipt)
    with factory() as s:
        _,content=verified_database_bytes(s,"Ver2_1")
        assert content==bundle()["content"]
        path=restore_model(s,"Ver2_1",tmp_path)
        assert path.read_bytes()==content
        assert restore_model(s,"Ver2_1",tmp_path)==path
        assert s.scalar(select(ModelVersion).where(ModelVersion.version=="Ver1_1")).active
        assert s.get(ModelAnalysisVariant,"Ver1_1").definition=={"user_edit":True}
        assert s.get(ModelAnalysisVariant,"Ver1_1").revision==7
    with factory.begin() as s:
        assert not any(r["inserted"] for r in publish_models(s,[bundle(),bundle("Ver2_2")],run()))
        assert s.scalar(select(func.count()).select_from(TrainingRun))==1
    path.write_bytes(b"different local model")
    with factory() as s, pytest.raises(FileExistsError):
        restore_model(s,"Ver2_1",tmp_path)


def test_different_bytes_cannot_replace_an_existing_version(factory):
    with factory.begin() as s:
        publish_models(s,[bundle()],run())
    with factory.begin() as s,pytest.raises(ValueError,match="immutable"):
        publish_models(s,[bundle(content=b"changed")],run())
    with factory() as s:
        assert verified_database_bytes(s,"Ver2_1")[1]==bundle()["content"]


def test_tampered_database_bytes_and_escaping_paths_are_rejected(factory,tmp_path):
    with factory.begin() as s:
        publish_models(s,[bundle()],run())
        row=s.scalar(select(ModelVersion).where(ModelVersion.version=="Ver2_1"))
        row.artifact_path="../escape.joblib"
    with factory() as s,pytest.raises(ValueError,match="Unsafe"):
        restore_model(s,"Ver2_1",tmp_path)
    with factory.begin() as s:
        blob=s.get(ModelArtifactBlob,bundle()["sha256"])
        blob.content=b"x"*blob.size_bytes
    with factory() as s,pytest.raises(ValueError,match="checksum"):
        verified_database_bytes(s,"Ver2_1")
