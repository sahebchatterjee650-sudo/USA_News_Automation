"""Offline smoke tests for Digital Orbit long-form/Shorts media rendering."""
import json, subprocess, tempfile, unittest, shutil
from pathlib import Path

class MediaSmokeTests(unittest.TestCase):
    def test_ffmpeg_vertical_short_render_and_probe(self):
        if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
            self.skipTest('FFmpeg is installed in the dedicated smoke workflow only')
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); source=root/"fixture.mp4"; output=root/"vertical.mp4"
            ass=root/"captions.ass"
            ass.write_text("""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,DejaVu Sans,48,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,3,1,5,60,60,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,0:00:07.00,Default,,0,0,0,,{\\an5\\pos(540,1510)}DIGITAL ORBIT SMOKE TEST
""",encoding="utf-8")
            subprocess.run(["ffmpeg","-y","-f","lavfi","-i","testsrc2=size=1280x720:rate=25",
                "-f","lavfi","-i","sine=frequency=440:sample_rate=44100","-t","8",
                "-c:v","libx264","-pix_fmt","yuv420p","-c:a","aac",str(source)],
                check=True,capture_output=True,timeout=120)
            ass_path=str(ass).replace("\\","\\\\").replace(":","\\:")
            vf=("scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,"
                f"ass=filename='{ass_path}'")
            subprocess.run(["ffmpeg","-y","-i",str(source),"-vf",vf,"-c:v","libx264",
                "-preset","ultrafast","-crf","25","-c:a","aac","-movflags","+faststart",str(output)],
                check=True,capture_output=True,timeout=120)
            probe=subprocess.run(["ffprobe","-v","error","-show_entries","stream=codec_type,width,height",
                "-of","json",str(output)],check=True,capture_output=True,text=True,timeout=30)
            streams=json.loads(probe.stdout)["streams"]
            video=next(x for x in streams if x["codec_type"]=="video")
            self.assertEqual((video["width"],video["height"]),(1080,1920))
            self.assertTrue(any(x["codec_type"]=="audio" for x in streams))
            self.assertGreater(output.stat().st_size,50000)


    def test_longform_originality_requires_source_grounding_and_paragraphs(self):
        from longform_daily import originality_gate
        source = ("NASA spacecraft mission telescope orbit science instrument research "
                  "planet observations data launch center engineer operations findings " * 12)
        paragraphs = []
        for i in range(6):
            paragraphs.append(
                f"NASA spacecraft mission phase {i} explains telescope instrument observations "
                "and research findings from the latest orbit review. "
                f"The mission team reported science data for phase {i} and described how "
                "engineers collected measurements during routine operations. "
                f"Engineers reviewing phase {i} explained the technical limits of findings "
                "available in the published source record. "
                f"The source record for phase {i} identifies the spacecraft, instrument, "
                "and mission context without adding unsupported claims. "
                f"During phase {i}, researchers compared instrument readings with earlier "
                "observations and documented the conditions of each measurement. "
                f"The phase {i} briefing outlined the data review process and uncertainties "
                "that remain in the public record for this observation. "
                f"The report for stage {i} describes which procedures were completed and "
                "which measurements still require scientific interpretation. "
                f"NASA's mission team for stage {i} described how the equipment recorded "
                "results and how those results were checked. "
                f"These phase {i} details help readers understand what the equipment measured "
                "while keeping conclusions within published evidence."
            )
        narration = "\n\n".join(paragraphs)
        ok, reason = originality_gate("NASA spacecraft mission", narration, source)
        self.assertTrue(ok, reason)
        weak_ok, weak_reason = originality_gate(
            "NASA spacecraft mission", narration,
            "unrelated cooking recipe ingredients kitchen baking pastry " * 20
        )
        self.assertFalse(weak_ok)
        self.assertIn("grounding", weak_reason)

    def test_workflow_has_upload_gates_and_artifacts(self):
        workflow=Path(".github/workflows/longform-daily.yml").read_text(encoding="utf-8")
        self.assertIn('LONGFORM_UPLOAD_ENABLED: "true"',workflow)
        self.assertIn('LONGFORM_SHORTS_UPLOAD_ENABLED: "true"',workflow)
        self.assertIn("analytics_feedback.py",workflow)
        self.assertIn("shorts_from_longform.py",workflow)
        self.assertIn("longform_output/shorts/*.mp4",workflow)

if __name__=="__main__":
    unittest.main(verbosity=2)
