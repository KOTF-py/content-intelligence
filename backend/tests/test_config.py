import pytest

from config import Settings


def _production_s3_settings(**overrides):
    kwargs = {
        "debug": False,
        "openai_api_key": "sk-proj-test",
        "default_llm": "gpt-4o-mini",
        "database_url": "postgresql+asyncpg://csip:strong-password@postgres:5432/csip",
        "document_storage_backend": "s3",
        "document_storage_s3_bucket": "csip-documents",
        "document_storage_recovery_strategy": "bucket-versioning",
    }
    kwargs.update(overrides)
    return Settings(**kwargs)


def test_production_settings_reject_private_s3_document_storage_endpoint():
    with pytest.raises(ValueError, match="CSIP_DOCUMENT_STORAGE_S3_ENDPOINT_URL"):
        _production_s3_settings(document_storage_s3_endpoint_url="https://10.0.0.12")


def test_production_settings_reject_credentialed_s3_document_storage_endpoint_without_leaking_secret():
    with pytest.raises(ValueError) as exc:
        _production_s3_settings(
            document_storage_s3_endpoint_url="https://access:source-secret@s3.example.com",
        )

    assert "CSIP_DOCUMENT_STORAGE_S3_ENDPOINT_URL" in str(exc.value)
    assert "credentials" in str(exc.value)
    assert "source-secret" not in str(exc.value)


def test_production_settings_allow_default_public_s3_endpoint_configuration():
    settings = _production_s3_settings(document_storage_s3_endpoint_url=None)

    assert settings.document_storage_backend == "s3"
    assert settings.document_storage_s3_endpoint_url is None


def test_local_settings_allow_http_s3_document_storage_endpoint():
    settings = Settings(
        debug=True,
        document_storage_backend="s3",
        document_storage_s3_bucket="csip-documents",
        document_storage_s3_endpoint_url="http://localhost:9000",
    )

    assert settings.document_storage_s3_endpoint_url == "http://localhost:9000"
