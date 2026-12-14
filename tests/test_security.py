import re
import tempfile
import tomllib
import unittest
from pathlib import Path

from tests import fakes
from videoflow import doctor, settings
from videoflow.models.ollama import ModelError, Ollama, local_models, unload_all

ROOT = settings.ROOT
LOCK = ROOT / "pixi.lock"
EXACT = re.compile(r"^==\d+(\.\d+)*$")


def lock_blocks() -> list[str]:
    text = LOCK.read_text(encoding="utf-8")
    return re.split(r"\n(?=- (?:conda|pypi): )", text.split("\npackages:\n", 1)[1])


class LockTests(unittest.TestCase):
    def test_every_package_locked_with_hash(self):
        """spec::003::AC-001"""
        blocks = lock_blocks()
        self.assertGreater(len(blocks), 100)
        for b in blocks:
            first = b.splitlines()[0]
            if first.startswith("- pypi: ./"):
                continue                              # videoflow itself, from this checkout
            self.assertRegex(b, r"\n  sha256: [0-9a-f]{64}", f"no hash: {first}")
            if first.startswith("- pypi:"):
                version = re.search(r"\n  version: (\S+)", b).group(1)
                self.assertNotRegex(version, r"(a|b|rc|dev)\d", f"pre-release: {first}")
        self.assertIn("- conda: https://conda.anaconda.org/conda-forge/osx-arm64/ffmpeg-9.1.0-gpl", LOCK.read_text(encoding="utf-8"))

    def test_only_ready_made_packages(self):
        """spec::003::AC-007"""
        text = LOCK.read_text(encoding="utf-8")
        pixi = tomllib.loads((ROOT / "pixi.toml").read_text(encoding="utf-8"))
        mac = next(p for p in pixi["workspace"]["platforms"] if isinstance(p, dict) and p["subdir"] == "osx-arm64")
        minimum = tuple(int(x) for x in mac["macos"].split("."))
        urls = re.findall(r"^- pypi: (https://\S+)$", text, re.M)
        self.assertTrue(urls)
        for url in urls:
            self.assertTrue(url.endswith(".whl"), f"source package, would be compiled on install: {url}")
            for major, minor in re.findall(r"macosx_(\d+)_(\d+)_", url):
                self.assertLessEqual((int(major), int(minor)), minimum, f"wheel needs a newer macOS than {mac['macos']}: {url}")

    def test_pins_exact_and_consistent(self):
        """spec::003::AC-001"""
        pixi = tomllib.loads((ROOT / "pixi.toml").read_text(encoding="utf-8"))
        specs = [pixi["dependencies"]["python"], pixi["dependencies"]["ffmpeg"]["version"],
                 *pixi["target"]["mac"]["pypi-dependencies"].values(), *pixi["feature"]["dev"]["pypi-dependencies"].values()]
        for spec in specs:
            self.assertRegex(spec, EXACT, spec)
        self.assertEqual(pixi["workspace"]["channels"], ["https://conda.anaconda.org/conda-forge"])
        proj = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        locked = doctor.locked_pypi(LOCK)
        wanted = proj["dependencies"] + [f"mlx-whisper{pixi['target']['mac']['pypi-dependencies']['mlx-whisper']}"]
        for req in wanted:
            name, version = req.split("==")
            self.assertEqual(locked[name.lower()], {version}, req)
        for req in proj["optional-dependencies"]["torch"]:
            self.assertIn("==", req)

    def test_ci_actions_pinned_and_locked(self):
        """spec::003::AC-003"""
        ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        uses = re.findall(r"uses:\s*(\S+)", ci)
        self.assertTrue(uses)
        for u in uses:
            self.assertRegex(u, r"@[0-9a-f]{40}$", u)
        self.assertIn("locked: true", ci)
        self.assertEqual(ci.count("pixi run --locked"), 3)
        self.assertIn("security", ci)
        setup = (ROOT / "scripts" / "setup_mac.sh").read_text(encoding="utf-8")
        self.assertIn("pixi install --locked", setup)
        self.assertNotIn("curl -fsSL", setup)               # no piped installers

    def test_doctor_reports_lock_differences(self):
        """spec::003::AC-004"""
        with tempfile.TemporaryDirectory() as d:
            lock = Path(d, "pixi.lock")
            lock.write_text("version: 7\npackages:\n- pypi: https://x/numpy-0.0.1.whl\n  name: numpy\n  version: 0.0.1\n"
                            "  sha256: 00\n- pypi: ./\n  name: videoflow\n- pypi: https://x/n.whl\n  name: not-installed-pkg\n"
                            "  version: '1.0'\n  sha256: 00\n", encoding="utf-8")
            self.assertEqual(doctor.locked_pypi(lock), {"numpy": {"0.0.1"}, "not-installed-pkg": {"1.0"}})
            diff = doctor.lock_mismatches(lock)
            self.assertEqual(len(diff), 1)
            self.assertIn("lock: 0.0.1", diff[0])

    def test_audit_tool_reads_lock(self):
        """spec::003::AC-002"""
        import importlib.util
        spec = importlib.util.spec_from_file_location("audit_lock", ROOT / "tools" / "audit_lock.py")
        try:
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        except ModuleNotFoundError:
            self.skipTest("pyyaml is only in the dev environment")
        packages = mod.load()
        self.assertEqual(mod.unhashed(packages), [])
        req = mod.pypi_requirements(packages)
        self.assertIn("numpy==2.5.5 --hash=sha256:", req)
        self.assertNotIn("videoflow", req)


class LocalOnlyTests(unittest.TestCase):
    def test_ollama_host_must_be_local(self):
        """spec::002::AC-002"""
        for ok in ("http://localhost:11434", "http://127.0.0.1:11434", "https://[::1]:11434"):
            self.assertEqual(settings.check_host(ok), ok)
        for bad in ("file:///etc/passwd", "ftp://localhost", "http://ollama.example.com:11434", "http://10.0.0.5:11434", "localhost:11434"):
            with self.assertRaises(settings.SettingsError, msg=bad):
                settings.check_host(bad)
        self.assertEqual(settings.check_host("http://10.0.0.5:11434", remote_ok=True), "http://10.0.0.5:11434")
        with self.assertRaises(ModelError):
            Ollama("gemma3:12b", "http://ollama.example.com:11434")
        with self.assertRaises(settings.SettingsError):
            local_models("file:///etc/passwd")
        with self.assertRaises(settings.SettingsError):
            unload_all("http://evil.example.com")
        srv, host = fakes.ollama()
        try:
            self.assertEqual(Ollama("gemma3:12b", host).json("s", "1: x", {"required": ["issues"]})["issues"][0]["block"], 1)   # 127.0.0.1 is fine
        finally:
            srv.shutdown()
            srv.server_close()

    def test_settings_refuse_remote_host(self):
        """spec::002::AC-002"""
        with tempfile.TemporaryDirectory() as d:
            base = Path(d, "settings.toml")
            base.write_text((ROOT / "config" / "settings.toml").read_text(encoding="utf-8"), encoding="utf-8")
            Path(d, "settings.local.toml").write_text('[models]\nollama_host = "http://192.168.1.20:11434"\n', encoding="utf-8")
            with self.assertRaisesRegex(settings.SettingsError, "not on this machine"):
                settings.load(base)
            Path(d, "settings.local.toml").write_text('[models]\nollama_host = "http://192.168.1.20:11434"\n'
                                                      'ollama_remote_ok = true\n', encoding="utf-8")
            self.assertEqual(settings.load(base).get("models", "ollama_host"), "http://192.168.1.20:11434")


if __name__ == "__main__":
    unittest.main()
