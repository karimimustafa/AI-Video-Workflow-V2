import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from tests import fakes
from tests.board_fixture import Board
from videoflow import cli, settings
from videoflow.subtitles import srt


def temp_settings(folder: Path, host: str, **extra) -> Path:
    base = folder / "settings.toml"
    shutil.copy(settings.ROOT / "config" / "settings.toml", base)
    out = folder / "out"
    lines = ["[models]", f'ollama_host = "{host}"', "[paths]", f'output = "{out}"', f'transcripts = "{out}/_transcripts"',
             f'media = "{folder}/media"', f'ledger = "{out}/_ledger.sqlite3"']
    for section, values in extra.items():
        lines.append(f"[{section}]")
        lines += [f"{k} = {json.dumps(v)}" for k, v in values.items()]
    (folder / "settings.local.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return base


def words():
    w, t = [(0.2, 0.6, " Before"), (0.7, 1.2, " excerpt.")], 2.5
    for x in "How is Bukayo Sacca doing? He is fine and he trained with the squad today. We will see tomorrow.".split():
        w.append((t, t + 0.3, " " + x))
        t += 0.4
    return w + [(16.0, 16.5, " After.")]


def quiet(fn, *a, **kw):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        code = fn(*a, **kw)
    return code, buf.getvalue()


class PipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv, cls.host = fakes.ollama()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        fakes.Handler.mode, fakes.Handler.seen = "ok", []

    def test_full_job_resume_redo_and_failure(self):
        """spec::001::AC-003 spec::001::AC-004 spec::001::AC-007 spec::001::AC-009 spec::001::AC-010 spec::005::AC-001 spec::005::AC-003"""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            s = temp_settings(d, self.host)
            src = fakes.video(d / "presser.mp4")
            whisper = fakes.FakeWhisper(words())
            args = ["--settings", str(s), "run", str(src), "--in", "00:00:02", "--out", "00:00:14", "--name", "Arteta-Saka",
                    "--names", "Bukayo Saka", "--questions", "--langs", "en-GB,de,fr", "--formats", "horizontal,vertical,4x5"]
            code, log = quiet(cli.main, args, whisper)
            self.assertEqual(code, 0, log)
            job = d / "out" / "Arteta-Saka"
            master = srt.read(job / "legendas" / "Arteta-Saka_en-GB.srt")
            self.assertTrue(master[0].flat.startswith("How is Bukayo Saka"))
            self.assertAlmostEqual(master[0].start, 0.5, delta=0.01)
            self.assertFalse(any("Before" in c.flat or "After" in c.flat for c in master))
            de = srt.read(job / "legendas" / "Arteta-Saka_de.srt")
            self.assertEqual([(c.start, c.end) for c in de], [(c.start, c.end) for c in master])
            self.assertTrue(de[0].flat.startswith("T "))
            rep = json.loads((job / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(rep["status"], "needs review")
            self.assertEqual(rep["master_language"], "en-GB")
            self.assertEqual(len(rep["videos"]), 3)
            self.assertTrue((job / "4x5" / "Arteta-Saka_en-GB_legendado_4x5.mp4").exists())
            self.assertTrue((job / "vertical" / "Arteta-Saka_thumbnail.jpg").exists())
            self.assertIn("**Título:**", (job / "Arteta-Saka_editorial.md").read_text(encoding="utf-8"))
            self.assertIn("Model suggestions", (job / "review.md").read_text(encoding="utf-8"))
            self.assertEqual(list(rep["models"]), ["llm"])
            self.assertEqual(rep["models"]["llm"]["model"], "gemma3:12b")
            self.assertGreater(rep["models"]["llm"]["calls"], 0)
            self.assertEqual({b["model"] for b in fakes.Handler.seen if "model" in b}, {"gemma3:12b"})
            self.assertEqual(whisper.calls[0]["allowed"], ("pt", "en", "es", "fr", "de", "it"))
            self.assertIsNotNone(whisper.calls[0]["detect_wav"])

            # same job again: every step already done, nothing recomputed
            calls = len(fakes.Handler.seen)
            code, log = quiet(cli.main, args, whisper)
            self.assertEqual(code, 0)
            self.assertEqual(log.count("already done"), 7)
            self.assertEqual(len(fakes.Handler.seen), calls)

            # redo from render: only the videos are made again
            code, log = quiet(cli.main, args + ["--redo", "render"], whisper)
            self.assertEqual(log.count("already done"), 6)

            # another cut of the same video reuses the transcript; a failing step keeps earlier outputs
            fakes.Handler.mode = "not_pulled"
            args2 = args[:5] + ["00:00:03", "--out", "00:00:13", "--name", "Second"] + args[10:]
            code, log = quiet(cli.main, args2, whisper)
            self.assertEqual(code, 2)
            self.assertIn("ollama pull", log)
            self.assertEqual(len(whisper.calls), 1)
            rep2 = json.loads((d / "out" / "Second" / "report.json").read_text(encoding="utf-8"))
            self.assertEqual((rep2["status"], rep2["failed_step"]), ("failed", "master"))
            self.assertTrue(rep2["transcript"]["cached"])
            self.assertTrue((d / "out" / "Second" / "Second.mp4").exists())
            fakes.Handler.mode = "ok"
            code, log = quiet(cli.main, args2, whisper)
            self.assertEqual(code, 0, log)
            self.assertIn("cut: already done", log)

    def test_language_free_job(self):
        """spec::001::AC-009 spec::001::AC-010"""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            s = temp_settings(d, self.host)
            src = fakes.video(d / "match.mp4", seconds=6)
            whisper = fakes.FakeWhisper([])
            code, log = quiet(cli.main, ["--settings", str(s), "run", str(src), "--in", "1", "--out", "5", "--name", "Goal",
                                         "--no-subtitles", "--formats", "horizontal,vertical"], whisper)
            self.assertEqual(code, 0, log)
            self.assertEqual(whisper.calls, [])
            self.assertEqual(fakes.Handler.seen, [])
            self.assertTrue((d / "out" / "Goal" / "vertical" / "Goal_vertical.mp4").exists())
            self.assertTrue((d / "out" / "Goal" / "horizontal" / "Goal.mp4").exists())


class WorkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv, cls.host = fakes.ollama()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def test_dry_run_then_go_then_idle(self):
        """spec::001::AC-012"""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            s = temp_settings(d, self.host)
            b = Board()
            export = d / "board.json"
            export.write_text(json.dumps(b.export(b.card(subtitles_required="True"))), encoding="utf-8")
            base = ["--settings", str(s), "worker", "--export", str(export)]
            code, log = quiet(cli.main, base, fakes.FakeWhisper(words()))
            self.assertEqual(code, 0)
            self.assertIn("[missing-media]", log)
            (d / "media").mkdir()
            fakes.video(d / "media" / "654321.mp4")
            code, log = quiet(cli.main, base, fakes.FakeWhisper(words()))
            self.assertIn("[dry-run]", log)
            self.assertFalse((d / "out").exists() and any((d / "out").glob("Goal*")))
            code, log = quiet(cli.main, base + ["--write"], fakes.FakeWhisper(words()))
            self.assertEqual(code, 2)          # writes are off in settings
            code, log = quiet(cli.main, base + ["--go"], fakes.FakeWhisper(words()))
            self.assertEqual(code, 0, log)
            self.assertIn("[done]", log)
            self.assertIn("AI draft ready for review (not delivered)", log)
            self.assertIn("(not posted)", log)
            jobs = list((d / "out").glob("Goal-of-the-week-*"))
            self.assertEqual(len(jobs), 1)
            rep = json.loads((jobs[0] / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(rep["status"], "needs review")
            self.assertEqual(rep["job"]["card"]["source"], "654321")
            code, log = quiet(cli.main, base + ["--go"], fakes.FakeWhisper(words()))
            self.assertIn("[idle]", log)
            code, log = quiet(cli.main, ["--settings", str(s), "ledger"])
            self.assertIn("done", log)

    def test_board_listing(self):
        """spec::001::AC-011"""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            s = temp_settings(d, self.host)
            b = Board()
            export = d / "board.json"
            export.write_text(json.dumps(b.export(b.card(), b.card(name="Graphics | X | y"))), encoding="utf-8")
            code, log = quiet(cli.main, ["--settings", str(s), "board", "--export", str(export)])
            self.assertEqual(code, 0)
            self.assertIn("[ready]", log)
            self.assertIn("1 cards out of scope", log)
            code, log = quiet(cli.main, ["--settings", str(s), "board", "--export", str(export), "--json"])
            self.assertEqual(len(json.loads(log)["jobs"]), 2)


if __name__ == "__main__":
    unittest.main()
