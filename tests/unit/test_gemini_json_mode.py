from types import SimpleNamespace

from infrastructure.services import gemini_service
from infrastructure.services.ai_output_schemas import OUTPUT_SCHEMAS
from infrastructure.services.gemini_service import GeminiService


def _sent_config(monkeypatch, **kwargs):
    sent = {}

    class Models:
        def generate_content(self, model, contents, config):
            sent["config"] = config
            return SimpleNamespace(text="{}", usage_metadata=None)

    monkeypatch.setattr(gemini_service.genai, "Client", lambda api_key: SimpleNamespace(models=Models()))
    service = GeminiService.__new__(GeminiService)
    service.api_key, service.model_name = "x", "m"
    service.generate_text_tracked(prompt="p", **kwargs)
    return sent["config"]


def test_json_mode_asks_the_api_for_json(monkeypatch):
    for extra in ({}, {"system_instruction": "s"}, {"cached_content": "c"}):
        assert _sent_config(monkeypatch, json_mode=True, **extra).response_mime_type == "application/json"


def test_text_generation_is_unchanged(monkeypatch):
    assert _sent_config(monkeypatch).response_mime_type is None


def test_response_schema_reaches_the_api(monkeypatch):
    for operation, schema in OUTPUT_SCHEMAS.items():
        config = _sent_config(monkeypatch, response_schema=schema)
        assert config.response_mime_type == "application/json", operation
        assert config.response_schema, operation
