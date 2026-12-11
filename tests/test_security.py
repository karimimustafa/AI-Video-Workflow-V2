import re
import tempfile
import tomllib
import unittest
from pathlib import Path

from tests import fakes
from videoflow import doctor, settings
from videoflow.models.ollama import ModelError, Ollama, local_models, unload_all

ROOT = settings.ROOT
LOCKS = ("mac.txt", "ci.txt", "dev.txt")
PIN = re.compile(r"^([A-Za-z0-9_.\-]+)==([^\s;\\]+)")


def pins(path: Path) -> dict[str, str]:
    return {m.group(1).lower(): m.group(2) for m in map(PIN.match, path.read_text(encoding="utf-8").splitlines()) if m}


class LockTests(unittest.TestCase):
    def test_every_package_pinned_with_hashes(self):
        """spec::002::AC-001"""
        for name in LOCKS:
            text = (ROOT / "requirements" / name).read_text(encoding="utf-8")
            blocks = [b for b in re.split(r"\n(?=[A-Za-z0-9])", text) if b.strip() and not b.startswith("#")]
            self.assertTrue(blocks, name)
            for b in blocks:
                first = b.splitlines()[0]
                self.assertRegex(first, PIN, f"{name}: not an exact pin: {first}")
                self.assertIn("--hash=sha256:", b, f"{name}: no hash for {first}")
                self.assertNotRegex(PIN.match(first).group(2), r"(a|b|rc|dev)\d", f"{name}: pre-release {first}")

    def test_pyproject_pins_match_locks(self):
        """spec::002::AC-001"""
        proj = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        direct = proj["dependencies"] + proj["optional-dependencies"]["mac"]
        mac, ci = pins(ROOT / "requirements" / "mac.txt"), pins(ROOT / "requirements" / "ci.txt")
        for req in direct:
            name, version = req.split("==")
            self.assertEqual(mac[name.lower()], version, req)
            if req in proj["dependencies"]:
                self.assertEqual(ci[name.lower()], version, req)
        for req in proj["optional-dependencies"]["torch"]:
            self.assertIn("==", req)

    def test_ci_actions_pinned_to_commits(self):
        """spec::002::AC-003"""
        ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        uses = re.findall(r"uses:\s*(\S+)", ci)
        self.assertTrue(uses)
        for u in uses:
            self.assertRegex(u, r"@[0-9a-f]{40}$", u)
        self.assertIn("--require-hashes", ci)
        self.assertIn("pip_audit", ci.replace("-", "_"))
        self.assertIn("bandit", ci)

    def test_doctor_reports_lock_differences(self):
        """spec::002::AC-004"""
        with tempfile.TemporaryDirectory() as d:
            lock = Path(d, "l.txt")
            lock.write_text("numpy==0.0.1 \\\n    --hash=sha256:00\nnot-installed-pkg==1.0 \\\n    --hash=sha256:00\n", encoding="utf-8")
            diff = doctor.lock_mismatches(lock)
            self.assertEqual(len(diff), 2)
            self.assertIn("lock: 0.0.1", diff[0])
            self.assertIn("missing", diff[1])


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
            self.assertEqual(Ollama("gemma3:12b", host).text("a into b:\n\n\nx"), "T x")   # 127.0.0.1 is fine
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
