import pytest

from pharmafax import db
from pharmafax.extract import MockExtractor
from pharmafax.synthetic import generate


@pytest.fixture(scope="session")
def synthetic_template(tmp_path_factory):
    """Generate a small synthetic set once per test session."""
    out = tmp_path_factory.mktemp("template") / "synthetic"
    generate(n=12, seed=7, out_dir=out)
    return out


@pytest.fixture
def env(tmp_path, monkeypatch, synthetic_template):
    """Isolated data dir with its own copy of the synthetic faxes and database."""
    import shutil

    data = tmp_path / "data"
    shutil.copytree(synthetic_template, data / "synthetic")
    monkeypatch.setenv("HEALTHOS_DATA_DIR", str(data))
    conn = db.connect(data / "app.db")
    return {"data": data, "synthetic": data / "synthetic", "conn": conn, "extractor": MockExtractor()}
