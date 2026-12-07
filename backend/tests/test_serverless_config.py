import importlib
import tempfile

from app import config
from app import db


def test_vercel_runtime_uses_writable_temporary_data_directory(monkeypatch, tmp_path):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME", raising=False)
    monkeypatch.delenv("LANDSHIELD_DATA_DIR", raising=False)
    monkeypatch.delenv("LANDSHIELD_DB_PATH", raising=False)
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))

    runtime_config = importlib.reload(config)
    runtime_db = importlib.reload(db)
    try:
        assert runtime_config.IS_SERVERLESS_RUNTIME
        assert runtime_config.DATA_DIR == tmp_path / "landshield"
        assert runtime_config.UPLOAD_DIR == tmp_path / "landshield" / "uploads"
        assert runtime_config.DB_PATH == tmp_path / "landshield" / "landshield.db"
        assert runtime_config.UPLOAD_DIR.is_dir()

        runtime_db.init_db()

        assert runtime_config.DB_PATH.is_file()
    finally:
        monkeypatch.undo()
        importlib.reload(config)
        importlib.reload(db)
