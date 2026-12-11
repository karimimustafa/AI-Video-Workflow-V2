import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from tests import fakes
from videoflow import house_rules, settings
from videoflow.models.ollama import ModelError, Models, Ollama, local_models, unload_all
from videoflow.speech import whisper


class SettingsTests(unittest.TestCase):
    def test_roles_and_local_override(self):
        """spec::001::AC-001"""
        with tempfile.TemporaryDirectory() as d:
            base = Path(d, "settings.toml")
            shutil.copy(settings.ROOT / "config" / "settings.toml", base)
            Path(d, "settings.local.toml").write_text('[models]\nreviewer = "gemma3:27b"\n', encoding="utf-8")
            s = settings.load(base)
            self.assertEqual(s.get("models", "translator"), "translategemma:12b")
            self.assertEqual(s.get("models", "reviewer"), "gemma3:27b")
            self.assertEqual(s.get("speech", "backend"), "auto")     # untouched keys kept
            m = Models.from_settings(s)
            self.assertEqual((m.translator.model, m.reviewer.model), ("translategemma:12b", "gemma3:27b"))
            self.assertEqual(m.reviewer.num_ctx, 8192)

    def test_cloud_models_refused(self):
        """spec::001::AC-001"""
        with tempfile.TemporaryDirectory() as d:
            base = Path(d, "settings.toml")
            shutil.copy(settings.ROOT / "config" / "settings.toml", base)
            Path(d, "settings.local.toml").write_text('[models]\ntranslator = "gpt-oss:120b-cloud"\n', encoding="utf-8")
            with self.assertRaises(settings.SettingsError):
                settings.load(base)
        with self.assertRaises(ModelError):
            Ollama("gemma3:27b:cloud")


class HouseRulesTests(unittest.TestCase):
    def test_load_tags_and_version(self):
        """spec::001::AC-002"""
        r = house_rules.get()
        self.assertEqual(r.tags, ("pt-BR", "en-GB", "es", "fr", "de", "it"))
        self.assertEqual(r.tag("PT"), "pt-BR")
        self.assertEqual(r.whisper_code("en-GB"), "en")
        self.assertIn("Länderspielpause", r.jargon_for("de"))
        self.assertEqual(len(r.version), 12)
        with self.assertRaises(house_rules.RulesError):
            r.tag("ja")

    def test_broken_file_named(self):
        """spec::001::AC-002"""
        with tempfile.TemporaryDirectory() as d:
            for f in house_rules.FILES:
                shutil.copy(house_rules.rules_dir() / f, Path(d, f))
            style = json.loads(Path(d, "house_style.json").read_text(encoding="utf-8"))
            del style["subtitles"]["max_chars"]
            Path(d, "house_style.json").write_text(json.dumps(style), encoding="utf-8")
            with self.assertRaisesRegex(house_rules.RulesError, "house_style.json: missing 'max_chars'"):
                house_rules.load(d)


class OllamaClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv, cls.host = fakes.ollama()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        fakes.Handler.mode, fakes.Handler.seen = "ok", []

    def test_translator_gets_plain_prompt_reviewer_gets_schema(self):
        """spec::001::AC-001 spec::001::AC-005"""
        t = Ollama("translategemma:12b", self.host)
        self.assertEqual(t.text("x into German:\n\n\nHello"), "T Hello")
        body = fakes.Handler.seen[-1]
        self.assertEqual([m["role"] for m in body["messages"]], ["user"])
        self.assertNotIn("format", body)
        self.assertEqual(body["options"]["num_ctx"], 8192)
        r = Ollama("gemma3:12b", self.host)
        d = r.json("sys", "1: Hi", {"type": "object", "required": ["issues"], "properties": {}})
        self.assertEqual(d["issues"][0]["block"], 1)
        self.assertEqual([m["role"] for m in fakes.Handler.seen[-1]["messages"]], ["system", "user"])
        self.assertEqual(t.usage.calls, 1)

    def test_errors_are_plain(self):
        """spec::001::AC-001"""
        fakes.Handler.mode = "not_pulled"
        with self.assertRaisesRegex(ModelError, "ollama pull gemma3:12b"):
            Ollama("gemma3:12b", self.host).json("s", "u", {"required": ["x"]})
        fakes.Handler.mode = "bad_json"
        self.assertEqual(Ollama("gemma3:12b", self.host).json("s", "u", {"required": ["x"]}), {})
        with self.assertRaisesRegex(ModelError, "Start the Ollama app"):
            Ollama("m", "http://127.0.0.1:9", timeout=2).text("x")
        self.assertEqual(local_models(self.host), ["translategemma:12b", "gemma3:12b"])
        self.assertEqual(unload_all("http://127.0.0.1:9"), [])


class WhisperBackendTests(unittest.TestCase):
    def test_backend_choice(self):
        """spec::001::AC-003"""
        s = settings.load()
        t = whisper.from_settings(s)
        self.assertEqual(t.name, "mlx" if whisper.apple_silicon() else "openai")
        s2 = s.with_overrides(speech={"backend": "mlx"})
        self.assertEqual(whisper.from_settings(s2).repo, "mlx-community/whisper-large-v3-turbo")
        with self.assertRaises(ValueError):
            whisper.from_settings(s.with_overrides(speech={"backend": "cloud"}))

    def test_language_restricted_to_house_languages(self):
        """spec::001::AC-003"""
        self.assertEqual(whisper._pick({"ja": 0.9, "pt": 0.1, "en": 0.05}, ("pt", "en")), "pt")
        self.assertEqual(whisper._pick([{"de": 0.6, "en": 0.4}], ("de", "en")), "de")
        self.assertEqual(whisper._words({"segments": [{"words": [{"start": 0, "end": 1, "word": " Hi"},
                                                                 {"start": 1, "end": 1.2, "word": " "}]}]}),
                         [(0.0, 1.0, " Hi")])


if __name__ == "__main__":
    unittest.main()
