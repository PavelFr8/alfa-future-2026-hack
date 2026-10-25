import hashlib

import pytest

pytestmark = pytest.mark.django_db


@pytest.fixture
def bank_pdf(tmp_path, settings, monkeypatch):

    content = b"%PDF-1.4\nVerified bank document"
    path = tmp_path / "research.pdf"
    path.write_bytes(content)
    settings.BANK_MATERIALS_DIR = tmp_path
    source = {
        "source_id": "BANK_TEST",
        "provenance": {
            "original_file": path.name,
            "original_sha256": hashlib.sha256(content).hexdigest(),
        },
    }
    from agent.bank_search import service

    source.update(source_id="BANK_TEST_P1", page_count=2)
    monkeypatch.setattr(service, "registry", lambda: [source])
    return path, content, source


def test_bank_pdf_requires_login(client, bank_pdf):
    assert client.get("/api/v1/bank-materials/BANK_TEST_P1/").status_code == 401


def test_client_can_open_verified_original(client_api, bank_pdf):
    response = client_api.get("/api/v1/bank-materials/BANK_TEST_P1/")
    assert response.status_code == 200
    assert response["Content-Type"] == "application/pdf"
    assert b"".join(response.streaming_content) == bank_pdf[1]
    response.close()


def test_changed_original_and_unknown_material_are_not_served(client_api, bank_pdf):
    bank_pdf[0].write_bytes(b"changed file")
    assert client_api.get("/api/v1/bank-materials/BANK_TEST_P1/").status_code == 404
    assert client_api.get("/api/v1/bank-materials/UNKNOWN/").status_code == 404


def test_catalog_cannot_escape_bank_directory(client_api, bank_pdf):
    bank_pdf[2]["provenance"]["original_file"] = "../outside.pdf"
    assert client_api.get("/api/v1/bank-materials/BANK_TEST_P1/").status_code == 404


def test_atomic_replacement_after_hash_cannot_change_served_document(
    client_api, bank_pdf, monkeypatch
):
    from apps.summaries.api import bank_materials

    original_hash = hashlib.sha256
    replaced = False

    def swapping_hash(*args, **kwargs):
        nonlocal replaced
        digest = original_hash(*args, **kwargs)
        if not replaced:
            replacement = bank_pdf[0].with_name("replacement.pdf")
            replacement.write_bytes(b"%PDF-1.4\nUnverified replacement")
            replacement.replace(bank_pdf[0])
            replaced = True
        return digest

    monkeypatch.setattr(bank_materials.hashlib, "sha256", swapping_hash)
    response = client_api.get("/api/v1/bank-materials/BANK_TEST_P1/")
    assert response.status_code == 200
    assert b"".join(response.streaming_content) == bank_pdf[1]
    response.close()


def test_in_place_edit_after_verification_cannot_change_served_bytes(
    client_api, bank_pdf, monkeypatch
):
    from apps.summaries.api import bank_materials

    original_hash = hashlib.sha256

    class Digest:
        def __init__(self, *args, **kwargs):
            self.digest = original_hash(*args, **kwargs)

        def update(self, chunk):
            self.digest.update(chunk)

        def hexdigest(self):
            result = self.digest.hexdigest()
            bank_pdf[0].write_bytes(b"%PDF-1.4\nChanged in place after verification")
            return result

    monkeypatch.setattr(bank_materials.hashlib, "sha256", Digest)
    response = client_api.get("/api/v1/bank-materials/BANK_TEST_P1/")
    assert response.status_code == 200
    assert b"".join(response.streaming_content) == bank_pdf[1]
    response.close()


def test_fulltext_citation_opens_versioned_pdf_without_loading_models(
    client_api, bank_pdf, monkeypatch
):
    from agent.bank_search import service

    _, content, source = bank_pdf
    source.update(source_id="BANK_TEST_P1", page_count=2)
    monkeypatch.setattr(service, "registry", lambda: [source])
    monkeypatch.setattr(service, "get_index", lambda: pytest.fail("PDF view ran inference"))
    version = source["provenance"]["original_sha256"][:8]
    response = client_api.get(f"/api/v1/bank-materials/BANK_TEST_P2_C0_V{version}/")
    assert response.status_code == 200
    assert b"".join(response.streaming_content) == content
    response.close()
    assert client_api.get("/api/v1/bank-materials/BANK_TEST_P2_C0_V00000000/").status_code == 404
