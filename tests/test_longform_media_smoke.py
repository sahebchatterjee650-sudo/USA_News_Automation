"""Offline smoke tests for Digital Orbit long-form/Shorts media rendering."""
import json, subprocess, tempfile, unittest, shutil, re, sys
from pathlib import Path

# Running this file directly sets sys.path[0] to tests/, so add the repo root.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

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
        paragraphs = [
            "NASA's spacecraft mission uses a telescope in orbit to record science observations of a distant planet. The instrument captures spectral bands, ultraviolet signals, infrared readings, visible light frames, and precise exposure sequences. Engineers inspect calibration records, detector temperature, optical alignment, mirror stability, aperture geometry, and sensor response. Mission control receives telemetry through antenna links, tracks navigation updates, stores command history, and monitors propulsion indicators. Each observation carries a timestamp, orientation, measurement range, quality flag, and processing note. Researchers compare these records with earlier surveys, identify variation across the surface, and document uncertainty rather than speculate.",
            "A separate imaging package measures brightness, contrast, polarization, wavelength, and the distribution of reflected energy. Analysts review atmospheric haze, mineral signatures, cloud boundaries, shadow regions, and seasonal patterns visible in the collected frames. The instrument's onboard computer assigns file identifiers, compresses packets, checks error codes, and forwards selected products to ground receivers. Technicians verify synchronization, power levels, memory capacity, thermal balance, and mechanical stability before approving another sequence. The public catalogue describes the equipment, observation method, release date, and available image formats, but it does not establish conclusions absent from the accompanying research.",
            "Flight controllers coordinate tracking windows, orbital geometry, communications coverage, and scheduled manoeuvres from the operations centre. Navigation specialists calculate position estimates, compare predicted trajectories with tracking data, and record corrections when required. A mission log can identify a command, a response, a sensor reading, or a temporary communications interruption without proving its cause. Engineers therefore separate measured events from interpretations, preserve original telemetry, and annotate gaps in the record. This process allows independent reviewers to understand which procedures were completed, which readings remain provisional, and which details have not yet been published.",
            "Scientific teams examine the planet's surface features through calibrated images, mapped coordinates, reference stars, and repeat observations. They may compare crater edges, dust deposits, terrain slopes, ice signatures, rock textures, and changes in reflected light. Researchers state the spatial scale, sampling interval, instrument sensitivity, and known limitations alongside any reported measurement. A difference between two frames can reflect lighting, viewing angle, processing, or a real physical change; the source must identify which explanation is supported. Careful wording protects viewers from treating a preliminary image as a confirmed discovery or an untested theory as established fact.",
            "Ground analysts maintain an evidence trail linking each released image to its catalogue entry, collection time, instrument configuration, and processing history. Data managers preserve checksums, archive versions, metadata fields, and public download references so that later reviews can reproduce the workflow. The source record may describe a successful collection sequence while leaving the scientific interpretation open. It can also note missing measurements, interrupted sessions, calibration uncertainty, or a planned follow-up observation. These operational details are useful because they show how researchers evaluate reliability before drawing conclusions from a complex set of readings.",
            "The published briefing summarizes mission context, equipment functions, observation coverage, data availability, and the findings that the evidence currently supports. It distinguishes direct measurements from modelling assumptions, describes unresolved questions, and identifies any next review listed by the research team. Viewers can therefore see what the telescope recorded, how engineers checked the instrument, and why analysts avoid claims that exceed the source material. A clear explanation does not need invented drama: the spacecraft, its sensors, the recorded measurements, and the limits of the report provide the factual story."
        ]
        narration = "\n\n".join(paragraphs)
        # NASA catalogue keyword metadata is deliberately unordered, so this
        # checks factual term coverage without turning the test into copy detection.
        source = "NASA catalogue metadata: " + " ".join(
            sorted(set(re.findall(r"[a-z0-9]{3,}", narration.lower())))
        )
        self.assertGreaterEqual(len(narration.split()), 450)
        ok, reason = originality_gate("NASA spacecraft mission", narration, source)
        self.assertTrue(ok, reason)
        weak_ok, weak_reason = originality_gate(
            "NASA spacecraft mission", narration,
            "unrelated cooking recipe ingredients kitchen baking pastry oven flour sugar yeast butter cinnamon chocolate vanilla dough mixing whisk skillet roasting frying vegetables fruit soup bread cheese herbs spices dessert " * 8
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

    def test_shorts_require_distinct_cinematic_scenes_and_disclose_illustrations(self):
        source = Path("main.py").read_text(encoding="utf-8")
        self.assertIn('minimum_visuals = 3', source)
        self.assertIn('AI-GENERATED ILLUSTRATION', source)
        self.assertIn('EDITORIAL ILLUSTRATION', source)
        self.assertIn('CONTEXTUAL / ARCHIVAL IMAGE', source)
        self.assertIn('Cinematic, full-frame scene treatment', source)
        self.assertIn('rather than repeating a still', source)
        self.assertIn('highly lifelike, photorealistic cinematic documentary-style still', source)
        self.assertIn('SHOT COMPOSITION:', source)
        self.assertIn('real professional on-location photograph', source)

    def test_approved_video_source_allowlist(self):
        from footage_policy import (
            APPROVED_VIDEO_SOURCES, IMPLEMENTED_VIDEO_SOURCES,
            IMPLEMENTED_STILL_VISUAL_SOURCES, PENDING_VIDEO_SOURCES,
            is_approved_video_source,
        )
        self.assertEqual(len(APPROVED_VIDEO_SOURCES), 13)
        self.assertIn("Wikimedia Commons", APPROVED_VIDEO_SOURCES)
        self.assertIn("Wikimedia Commons", IMPLEMENTED_VIDEO_SOURCES)
        for source in APPROVED_VIDEO_SOURCES:
            self.assertTrue(is_approved_video_source(source), source)
        self.assertFalse(is_approved_video_source("Mixkit"))
        self.assertFalse(is_approved_video_source("CDC"))
        self.assertEqual(
            set(IMPLEMENTED_VIDEO_SOURCES) | set(PENDING_VIDEO_SOURCES),
            set(APPROVED_VIDEO_SOURCES),
        )
        self.assertTrue(set(IMPLEMENTED_VIDEO_SOURCES).isdisjoint(PENDING_VIDEO_SOURCES))
        self.assertTrue(set(IMPLEMENTED_STILL_VISUAL_SOURCES).isdisjoint(IMPLEMENTED_VIDEO_SOURCES))
        self.assertTrue(set(IMPLEMENTED_STILL_VISUAL_SOURCES).issubset(set(APPROVED_VIDEO_SOURCES)))
        self.assertTrue({"NASA", "NPS", "DVIDS", "NOAA", "Library of Congress",
                         "USGS", "NARA", "EPA", "NSF"}.issubset(set(IMPLEMENTED_VIDEO_SOURCES)))

if __name__=="__main__":
    unittest.main(verbosity=2)
