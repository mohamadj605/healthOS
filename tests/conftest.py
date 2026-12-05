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


def sign_in(client, conn, role="owner", username=None):
    """Create an account with this role (if needed) and sign the test client in."""
    from pharmafax import auth

    username = username or role
    if conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone() is None:
        auth.create_user(conn, "system:test", username, username.title(), role, "test-password")
    r = client.post("/login", data={"username": username, "password": "test-password"}, follow_redirects=False)
    assert r.status_code == 303 and "err=" not in r.headers["location"], r.headers.get("location")
    return client
