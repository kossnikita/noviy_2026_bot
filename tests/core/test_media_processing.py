from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from core.media_processing import (
    HDR_COLOR_TRANSFERS,
    MediaProcessingError,
    MediaProcessor,
    MediaRejected,
    build_ffprobe_command,
    build_photo_command,
    build_video_command,
    parse_ffprobe_output,
    parse_ffprobe_payload,
    read_jpeg_info,
)


def _jpeg_bytes(width: int, height: int, *, progressive: bool = False) -> bytes:
    marker = 0xC2 if progressive else 0xC0
    sof_payload = bytes(
        [
            0x08,
            (height >> 8) & 0xFF,
            height & 0xFF,
            (width >> 8) & 0xFF,
            width & 0xFF,
            0x03,
            0x01,
            0x22,
            0x00,
            0x02,
            0x11,
            0x01,
            0x03,
            0x11,
            0x01,
        ]
    )
    sof = (
        bytes([0xFF, marker])
        + (len(sof_payload) + 2).to_bytes(2, "big")
        + sof_payload
    )
    return b"\xff\xd8" + sof + b"\xff\xd9"


def _probe_payload(
    *,
    width: int = 1280,
    height: int = 720,
    duration: float = 5.0,
    color_transfer: str = "bt709",
    rotation: int = 0,
    codec_name: str = "h264",
    profile: str = "High",
    level: int = 41,
    pix_fmt: str = "yuv420p",
    fps: str = "30/1",
    sample_aspect_ratio: str = "1:1",
) -> dict:
    stream = {
        "codec_type": "video",
        "codec_name": codec_name,
        "profile": profile,
        "level": level,
        "pix_fmt": pix_fmt,
        "width": width,
        "height": height,
        "color_transfer": color_transfer,
        "avg_frame_rate": fps,
        "r_frame_rate": fps,
        "sample_aspect_ratio": sample_aspect_ratio,
    }
    if rotation:
        stream["side_data_list"] = [
            {"side_data_type": "Display Matrix", "rotation": rotation}
        ]
    return {
        "streams": [stream],
        "format": {"duration": str(duration)},
    }


def test_parse_ffprobe_payload_hdr_and_rotation():
    for transfer in ("arib-std-b67", "smpte2084"):
        probe = parse_ffprobe_payload(
            _probe_payload(
                color_transfer=transfer,
                rotation=-90,
                fps="30000/1001",
                duration=12.5,
            )
        )
        assert probe.is_hdr is True
        assert probe.color_transfer == transfer
        assert probe.rotation == -90
        assert probe.fps == pytest.approx(29.97, abs=0.01)
        assert probe.duration == 12.5
        assert probe.width == 1280
        assert probe.height == 720

    sdr = parse_ffprobe_payload(_probe_payload(color_transfer="bt709"))
    assert sdr.is_hdr is False
    assert sdr.rotation == 0


def test_parse_ffprobe_payload_rotation_from_tags_and_errors():
    payload = _probe_payload()
    payload["streams"][0]["tags"] = {"rotate": "180"}
    assert parse_ffprobe_payload(payload).rotation == 180

    with pytest.raises(MediaProcessingError):
        parse_ffprobe_payload({"streams": [], "format": {}})
    with pytest.raises(MediaProcessingError):
        parse_ffprobe_output("not json")


def test_build_photo_command_matches_contract_flags():
    cmd = build_photo_command(
        Path("/in/a.jpg"),
        Path("/out/b.jpg"),
        magick_bin="magick",
    )
    assert cmd[0] == "magick"
    assert cmd[1] == "/in/a.jpg"
    assert cmd[-1] == "/out/b.jpg"
    assert "-auto-orient" in cmd
    resize_idx = cmd.index("-resize")
    assert cmd[resize_idx + 1] == "1280x1280>"
    cs_idx = cmd.index("-colorspace")
    assert cmd[cs_idx + 1] == "sRGB"
    assert "-strip" in cmd
    interlace_idx = cmd.index("-interlace")
    assert cmd[interlace_idx + 1] == "none"
    quality_idx = cmd.index("-quality")
    assert cmd[quality_idx + 1] == "85"


def test_build_video_command_matches_contract_flags():
    cmd = build_video_command(
        Path("/in/a.mov"),
        Path("/out/b.mp4"),
        ffmpeg_bin="ffmpeg",
        is_hdr=False,
    )
    assert cmd[0] == "ffmpeg"
    assert cmd[cmd.index("-i") + 1] == "/in/a.mov"
    assert cmd[cmd.index("-t") + 1] == "15"
    assert cmd[cmd.index("-map") + 1] == "0:v:0"
    for flag in ("-an", "-sn", "-dn"):
        assert flag in cmd
    assert cmd[cmd.index("-map_metadata") + 1] == "-1"
    vf = cmd[cmd.index("-vf") + 1]
    assert "scale='min(1280,iw)':'min(1280,ih)'" in vf
    assert "force_original_aspect_ratio=decrease" in vf
    assert "force_divisible_by=2" in vf
    assert "setsar=1" in vf
    assert "fps=30" in vf
    assert "format=yuv420p" in vf
    assert "zscale" not in vf
    assert cmd[cmd.index("-c:v") + 1] == "libx264"
    assert cmd[cmd.index("-profile:v") + 1] == "high"
    assert cmd[cmd.index("-level") + 1] == "4.1"
    assert cmd[cmd.index("-crf") + 1] == "23"
    assert cmd[cmd.index("-maxrate") + 1] == "5M"
    assert cmd[cmd.index("-bufsize") + 1] == "10M"
    assert cmd[cmd.index("-g") + 1] == "30"
    assert cmd[cmd.index("-keyint_min") + 1] == "30"
    assert cmd[cmd.index("-sc_threshold") + 1] == "0"
    assert cmd[cmd.index("-movflags") + 1] == "+faststart"
    assert cmd[-1] == "/out/b.mp4"


def test_build_video_command_adds_hdr_tonemap_prefix():
    cmd = build_video_command(
        Path("/in/a.mov"), Path("/out/b.mp4"), is_hdr=True
    )
    vf = cmd[cmd.index("-vf") + 1]
    assert vf.startswith(
        "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
        "tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,"
    )
    assert "scale='min(1280,iw)'" in vf


def test_build_ffprobe_command():
    cmd = build_ffprobe_command(Path("/in/a.mp4"), ffprobe_bin="ffprobe")
    assert cmd[0] == "ffprobe"
    assert "-print_format" in cmd
    assert "json" in cmd
    assert cmd[-1] == "/in/a.mp4"
    assert HDR_COLOR_TRANSFERS == {"arib-std-b67", "smpte2084"}


def test_read_jpeg_info_reads_dimensions_and_progressive():
    w, h, progressive = read_jpeg_info_bytes(
        _jpeg_bytes(640, 480)
    )
    assert (w, h, progressive) == (640, 480, False)
    _, _, progressive = read_jpeg_info_bytes(
        _jpeg_bytes(640, 480, progressive=True)
    )
    assert progressive is True


def read_jpeg_info_bytes(data: bytes, tmp_path=None):
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "test.jpg"
        p.write_bytes(data)
        return read_jpeg_info(p)


def test_read_jpeg_info_rejects_non_jpeg(tmp_path):
    path = tmp_path / "x.jpg"
    path.write_bytes(b"not image")
    with pytest.raises(MediaProcessingError):
        read_jpeg_info(path)


class _FakeRunProcessor(MediaProcessor):
    def __init__(self, outputs: dict[str, dict], *, write_file=None, **kwargs):
        super().__init__(
            magick_bin="magick",
            ffmpeg_bin="ffmpeg",
            ffprobe_bin="ffprobe",
            **kwargs,
        )
        self.outputs = outputs
        self.write_file = write_file
        self.calls: list[list[str]] = []

    def _run(self, args: list[str]):
        self.calls.append(list(args))
        if args[0] == "ffprobe":
            name = Path(args[-1]).name
            data = self.outputs.get(name, self.outputs.get("default"))
            return subprocess.CompletedProcess(
                args, 0, stdout=json.dumps(data), stderr=""
            )
        out_path = Path(args[-1])
        content = None
        if self.write_file is not None:
            content = self.write_file(out_path, args)
        if content is not None:
            out_path.write_bytes(content)
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")


def test_process_photo_rejects_short_side(tmp_path):
    source = tmp_path / "in.jpg"
    source.write_bytes(_jpeg_bytes(2000, 1000))
    processor = _FakeRunProcessor(
        outputs={},
        write_file=lambda _p, _a: _jpeg_bytes(300, 500),
    )
    with pytest.raises(MediaRejected, match="short side"):
        processor.process_photo(source, tmp_path / "out")


def test_process_photo_rejects_progressive_output(tmp_path):
    source = tmp_path / "in.jpg"
    source.write_bytes(_jpeg_bytes(2000, 1000))
    processor = _FakeRunProcessor(
        outputs={},
        write_file=lambda _p, _a: _jpeg_bytes(800, 600, progressive=True),
    )
    with pytest.raises(MediaProcessingError, match="baseline"):
        processor.process_photo(source, tmp_path / "out")


def test_process_photo_success(tmp_path):
    source = tmp_path / "in.jpg"
    source.write_bytes(_jpeg_bytes(2000, 1000))
    data = _jpeg_bytes(1280, 640)
    processor = _FakeRunProcessor(
        outputs={},
        write_file=lambda _p, _a: data,
    )
    result = processor.process_photo(source, tmp_path / "out")
    assert result.width == 1280
    assert result.height == 640
    assert result.mime_type == "image/jpeg"
    assert result.extension == "jpg"
    assert result.file_size == len(data)
    assert result.duration is None
    assert result.fps is None


def test_process_video_rejects_too_short_source(tmp_path):
    source = tmp_path / "in.mp4"
    source.write_bytes(b"in")
    processor = _FakeRunProcessor(
        outputs={"in.mp4": _probe_payload(duration=0.5)}
    )
    with pytest.raises(MediaRejected, match="duration"):
        processor.process_video(source, "video", tmp_path / "out")
    assert len(processor.calls) == 1


def test_process_video_rejects_file_over_limit(tmp_path):
    source = tmp_path / "in.mp4"
    source.write_bytes(b"in")
    processor = _FakeRunProcessor(
        outputs={
            "in.mp4": _probe_payload(duration=5.0),
            "output.mp4": _probe_payload(duration=5.0),
        },
        write_file=lambda _p, _a: b"x" * 200,
        max_video_file_size=100,
    )
    with pytest.raises(MediaRejected, match="limit"):
        processor.process_video(source, "video", tmp_path / "out")


def test_process_video_sets_source_duration_when_truncated(tmp_path):
    source = tmp_path / "in.mp4"
    source.write_bytes(b"in")
    processor = _FakeRunProcessor(
        outputs={
            "in.mp4": _probe_payload(duration=42.0),
            "output.mp4": _probe_payload(duration=15.0),
        },
        write_file=lambda _p, _a: b"x" * 50,
    )
    result = processor.process_video(source, "video_note", tmp_path / "out")
    assert result.media_type == "video_note"
    assert result.source_duration == 42.0
    assert result.duration == 15.0
    assert result.fps == 30
    assert result.width == 1280
    assert result.height == 720
    assert result.mime_type == "video/mp4"
    assert result.extension == "mp4"


def test_process_video_uses_hdr_filter(tmp_path):
    source = tmp_path / "in.mp4"
    source.write_bytes(b"in")
    processor = _FakeRunProcessor(
        outputs={
            "in.mp4": _probe_payload(
                duration=5.0, color_transfer="smpte2084"
            ),
            "output.mp4": _probe_payload(duration=5.0),
        },
        write_file=lambda _p, _a: b"x" * 50,
    )
    processor.process_video(source, "video", tmp_path / "out")
    ffmpeg_call = processor.calls[1]
    vf = ffmpeg_call[ffmpeg_call.index("-vf") + 1]
    assert vf.startswith("zscale=t=linear:npl=100")


def test_process_video_rejects_bad_output_profile(tmp_path):
    source = tmp_path / "in.mp4"
    source.write_bytes(b"in")
    processor = _FakeRunProcessor(
        outputs={
            "in.mp4": _probe_payload(duration=5.0),
            "output.mp4": _probe_payload(duration=5.0, profile="Main"),
        },
        write_file=lambda _p, _a: b"x" * 50,
    )
    with pytest.raises(MediaProcessingError, match="profile"):
        processor.process_video(source, "video", tmp_path / "out")


def test_missing_tool_raises_processing_error(tmp_path):
    source = tmp_path / "in.jpg"
    source.write_bytes(b"x")
    processor = MediaProcessor(magick_bin="/nonexistent/magick")
    with pytest.raises(MediaProcessingError):
        processor.process_photo(source, tmp_path / "out")


@pytest.mark.skipif(
    not (
        shutil.which("ffmpeg")
        and shutil.which("ffprobe")
        and (shutil.which("magick") or shutil.which("convert"))
    ),
    reason="ffmpeg/ImageMagick not installed",
)
def test_integration_real_photo_and_video(tmp_path):
    magick = shutil.which("magick") or shutil.which("convert")
    src_img = tmp_path / "big.jpg"
    subprocess.run(
        [magick, "-size", "2000x1000", "gradient:blue-red", str(src_img)],
        check=True,
        capture_output=True,
    )
    src_video = tmp_path / "in.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=1920x1080:rate=60:duration=2",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(src_video),
        ],
        check=True,
        capture_output=True,
    )
    processor = MediaProcessor()
    photo = processor.process(src_img, "photo", tmp_path / "out_photo")
    assert max(photo.width, photo.height) == 1280
    assert min(photo.width, photo.height) >= 320
    assert photo.width % 2 == 0 and photo.height % 2 == 0
    video = processor.process(src_video, "video", tmp_path / "out_video")
    assert (video.width, video.height) == (1280, 720)
    assert video.fps == 30
    assert 1.0 <= video.duration <= 15.0
    assert video.source_duration is None
