import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import fakes
from videoflow import house_rules
from videoflow.subtitles.srt import Cue
from videoflow.video import ffmpeg, reframe, render

R = house_rules.get()


class EncoderTests(unittest.TestCase):
    def test_attempt_order(self):
        """spec::001::AC-009"""
        with mock.patch.object(ffmpeg, "available_encoders", return_value="libx264"):
            self.assertEqual([n for n, _ in ffmpeg.Encoder("auto").attempts()], ["libx264"])
        with mock.patch.object(ffmpeg, "available_encoders", return_value="h264_nvenc libx264"):
            self.assertEqual([n for n, _ in ffmpeg.Encoder("auto").attempts()], ["h264_nvenc", "libx264"])
        vt = ffmpeg.Encoder("videotoolbox", vt_bitrate="10M").attempts()
        self.assertEqual([n for n, _ in vt], ["h264_videotoolbox", "libx264"])
        self.assertIn("10M", vt[0][1])
        self.assertIn("18", ffmpeg.Encoder("libx264").attempts()[0][1])
        with self.assertRaises(ValueError):
            ffmpeg.Encoder("prores").attempts()


class LayoutTests(unittest.TestCase):
    def test_ass_and_geometry(self):
        """spec::001::AC-009"""
        cues = [Cue(0, 2, "How is Bukayo Saka?", "FFF000"),
                Cue(2, 6, "They pressed very high in the first half\nand we lost too many second balls.")]
        h = render.build_ass(cues, render.FORMATS["horizontal"], R)
        self.assertIn("PlayResX: 1920", h)
        self.assertIn("\\c&H00F0FF&", h)                  # question colour in BGR
        v = render.build_ass(cues, render.FORMATS["vertical"], R)
        self.assertGreater(v.count("Dialogue: 1"), h.count("Dialogue: 1"))   # narrow: more, shorter sub-blocks
        info = {"w": 1920, "h": 1080}
        self.assertIn("crop=trunc(ih*1080/1350/2)*2:ih", render.geometry(info, render.FORMATS["4x5"]))
        self.assertIn("pad=1920:1080", render.geometry(info, render.FORMATS["horizontal"]))
        self.assertIn("iw*0.3", render.geometry(info, render.FORMATS["vertical"], focus_x=0.3))

    def test_shot_plan(self):
        """spec::001::AC-009"""
        times = [i / 4 for i in range(40)]
        faces = [[(0.3, 0.05)]] * 20 + [[]] * 4 + [[(0.7, 0.05)]] * 16
        shots = reframe.plan_shots(times, faces, [20, 24], 10.0)
        self.assertEqual([s["focus_x"] for s in shots], [0.3, 0.7])
        self.assertAlmostEqual(shots[0]["end"], 6.0)
        self.assertIn("if(lt(t,6.000),0.3,0.7)", reframe.crop_x_expr(shots))


class RenderTests(unittest.TestCase):
    def test_burn_formats_on_synthetic_video(self):
        """spec::001::AC-009"""
        with tempfile.TemporaryDirectory() as d:
            src = fakes.video(Path(d, "src.mp4"), seconds=4)
            cues = [Cue(0.5, 2.5, "Subtitle test line")]
            for name in ("horizontal", "vertical", "4x5"):
                fmt = render.FORMATS[name]
                dst = Path(d, f"{name}.mp4")
                out = render.burn(src, cues, dst, fmt, R, ffmpeg.Encoder("libx264"), focus_x=0.4)
                info = ffmpeg.probe(dst)
                self.assertEqual((info["w"], info["h"]), (fmt.w, fmt.h))
                self.assertEqual(out["encoder"], "libx264")
                self.assertFalse(out["font_found"])
            render.thumbnail(src, Path(d, "t.jpg"), render.FORMATS["vertical"], focus_x=0.5)
            self.assertTrue(os.path.getsize(Path(d, "t.jpg")) > 0)
            shots, info = reframe.follow_speaker(str(src))
            self.assertIsNone(shots)                   # test pattern has no faces: centre crop
            self.assertIn("reason", info)


if __name__ == "__main__":
    unittest.main()
