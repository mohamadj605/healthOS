import json

from pharmafax.schema import DOCUMENT_TYPES, FIELD_NAMES, is_fake_health_card, is_fake_phone
from pharmafax.synthetic import generate


def test_generates_images_answers_and_manifest(synthetic_template):
    manifest = json.loads((synthetic_template / "manifest.json").read_text())
    assert len(manifest["files"]) == 12
    for name in manifest["files"]:
        assert (synthetic_template / name).exists()
        answer = json.loads((synthetic_template / "answers" / name.replace(".png", ".json")).read_text())
        assert answer["document_type"] in DOCUMENT_TYPES
        assert set(answer["fields"]) == set(FIELD_NAMES)


def test_all_identifiers_are_obviously_fake(synthetic_template):
    for path in (synthetic_template / "answers").glob("*.json"):
        f = json.loads(path.read_text())["fields"]
        assert is_fake_health_card(f["patient_health_card"])
        for name in ("patient_phone", "prescriber_phone", "prescriber_fax"):
            assert is_fake_phone(f[name]), (path.name, name, f[name])


def test_generation_is_reproducible(tmp_path):
    a = generate(n=3, seed=99, out_dir=tmp_path / "a")
    b = generate(n=3, seed=99, out_dir=tmp_path / "b")
    assert (a / "manifest.json").read_text() == (b / "manifest.json").read_text()


def test_real_looking_numbers_are_not_fake():
    assert not is_fake_health_card("1234-567-890-AB")
    assert not is_fake_phone("416-123-4567")
