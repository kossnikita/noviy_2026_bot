from __future__ import annotations

import hashlib
import json
import logging
import shutil
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("core.media_processing")

MAX_DIMENSION = 1280
MIN_PHOTO_SHORT_SIDE = 320
MIN_VIDEO_DURATION = 1.0
MAX_VIDEO_DURATION = 15.0
MAX_VIDEO_FILE_SIZE = 15 * 1024 * 1024
TARGET_VIDEO_FPS = 30
MIN_VIDEO_OUTPUT_TOLERANCE = 0.05

HDR_COLOR_TRANSFERS = {"arib-std-b67", "smpte2084"}

HDR_FILTER_PREFIX = (
    "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
    "tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,"
)
VIDEO_SCALE_FILTER = (
    "scale='min(1280,iw)':'min(1280,ih)':"
    "force_original_aspect_ratio=decrease:force_divisible_by=2,"
    "setsar=1,fps=30,format=yuv420p"
)


class MediaError(Exception):
    """Base class for media import errors."""


class MediaRejected(MediaError):
    """Input media does not satisfy the output contract."""


class MediaProcessingError(MediaError):
    """Media tooling failed or produced an invalid result."""


class MediaPathError(MediaError):
    """Local Bot API cache path is invalid or outside the allowed root."""


@dataclass(frozen=True)
class VideoProbe:
    width: int
    height: int
    duration: float
    color_transfer: str = ""
    rotation: int = 0
    codec_name: str = ""
    profile: str = ""
    level: int = 0
    pix_fmt: str = ""
    fps: float = 0.0
    sample_aspect_ratio: str = ""

    @property
    def is_hdr(self) -> bool:
        return self.color_transfer.strip().lower() in HDR_COLOR_TRANSFERS


@dataclass(frozen=True)
class ProcessedMedia:
    path: Path
    media_type: str
    mime_type: str
    extension: str
    width: int
    height: int
    duration: Optional[float]
    source_duration: Optional[float]
    fps: Optional[int]
    file_size: int
    sha256: str


def _parse_fraction(value: Any) -> float:
    raw = str(value or "").strip()
    if not raw or raw in {"N/A", "0/0"}:
        return 0.0
    try:
        if "/" in raw:
            num, den = raw.split("/", 1)
            den_f = float(den)
            if den_f == 0:
                return 0.0
            return float(num) / den_f
        return float(raw)
    except (TypeError, ValueError):
        return 0.0


def _parse_float(value: Any) -> Optional[float]:
    raw = str(value or "").strip()
    if not raw or raw == "N/A":
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _parse_int(value: Any) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def parse_ffprobe_payload(payload: dict[str, Any]) -> VideoProbe:
    streams = payload.get("streams") or []
    stream: Optional[dict[str, Any]] = None
    for candidate in streams:
        if isinstance(candidate, dict) and candidate.get("codec_type") == "video":
            stream = candidate
            break
    if stream is None:
        raise MediaProcessingError("ffprobe: no video stream found")

    fmt = payload.get("format") or {}
    stream_tags = stream.get("tags") or {}
    duration = _parse_float(fmt.get("duration"))
    if duration is None:
        duration = _parse_float(stream.get("duration"))
    if duration is None:
        duration = _parse_float(stream_tags.get("DURATION"))
    if duration is None:
        duration = 0.0

    color_transfer = str(stream.get("color_transfer") or "").strip().lower()

    rotation = 0
    side_data = stream.get("side_data_list") or []
    if isinstance(side_data, list):
        for item in side_data:
            if not isinstance(item, dict):
                continue
            if "rotation" in item:
                try:
                    rotation = int(round(float(item["rotation"])))
                except (TypeError, ValueError):
                    rotation = 0
                break
    if rotation == 0:
        tag_rotate = stream_tags.get("rotate")
        if tag_rotate is not None:
            try:
                rotation = int(round(float(tag_rotate)))
            except (TypeError, ValueError):
                rotation = 0

    fps = _parse_fraction(stream.get("avg_frame_rate"))
    if fps <= 0:
        fps = _parse_fraction(stream.get("r_frame_rate"))

    return VideoProbe(
        width=_parse_int(stream.get("width")),
        height=_parse_int(stream.get("height")),
        duration=duration,
        color_transfer=color_transfer,
        rotation=rotation,
        codec_name=str(stream.get("codec_name") or "").strip().lower(),
        profile=str(stream.get("profile") or "").strip(),
        level=_parse_int(stream.get("level")),
        pix_fmt=str(stream.get("pix_fmt") or "").strip().lower(),
        fps=fps,
        sample_aspect_ratio=str(
            stream.get("sample_aspect_ratio") or ""
        ).strip(),
    )


def parse_ffprobe_output(output: str) -> VideoProbe:
    try:
        payload = json.loads(output)
    except (TypeError, ValueError) as exc:
        raise MediaProcessingError(f"ffprobe: invalid JSON output: {exc}") from exc
    if not isinstance(payload, dict):
        raise MediaProcessingError("ffprobe: unexpected output")
    return parse_ffprobe_payload(payload)


def build_photo_command(
    input_path: Path | str,
    output_path: Path | str,
    *,
    magick_bin: str = "magick",
) -> list[str]:
    return [
        magick_bin,
        str(input_path),
        "-auto-orient",
        "-resize",
        f"{MAX_DIMENSION}x{MAX_DIMENSION}>",
        "-colorspace",
        "sRGB",
        "-strip",
        "-interlace",
        "none",
        "-quality",
        "85",
        str(output_path),
    ]


def build_video_command(
    input_path: Path | str,
    output_path: Path | str,
    *,
    ffmpeg_bin: str = "ffmpeg",
    is_hdr: bool = False,
) -> list[str]:
    vf = VIDEO_SCALE_FILTER
    if is_hdr:
        vf = HDR_FILTER_PREFIX + vf
    return [
        ffmpeg_bin,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(input_path),
        "-t",
        "15",
        "-map",
        "0:v:0",
        "-an",
        "-sn",
        "-dn",
        "-map_metadata",
        "-1",
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-profile:v",
        "high",
        "-level",
        "4.1",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-maxrate",
        "5M",
        "-bufsize",
        "10M",
        "-g",
        "30",
        "-keyint_min",
        "30",
        "-sc_threshold",
        "0",
        "-color_primaries",
        "bt709",
        "-color_trc",
        "bt709",
        "-colorspace",
        "bt709",
        "-movflags",
        "+faststart",
        str(output_path),
    ]


def build_ffprobe_command(
    input_path: Path | str, *, ffprobe_bin: str = "ffprobe"
) -> list[str]:
    return [
        ffprobe_bin,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(input_path),
    ]


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_jpeg_info(path: Path | str) -> tuple[int, int, bool]:
    """Return (width, height, progressive) for a JPEG file."""
    try:
        data = Path(path).read_bytes()
    except OSError as exc:
        raise MediaProcessingError(f"cannot read JPEG: {exc}") from exc
    if len(data) < 4 or data[0:2] != b"\xff\xd8":
        raise MediaProcessingError("output is not a JPEG file")

    sof_markers = {
        0xC0,
        0xC1,
        0xC2,
        0xC3,
        0xC5,
        0xC6,
        0xC7,
        0xC9,
        0xCA,
        0xCB,
        0xCD,
        0xCE,
        0xCF,
    }
    i = 2
    length_total = len(data)
    while i + 1 < length_total:
        if data[i] != 0xFF:
            i += 1
            continue
        while i < length_total and data[i] == 0xFF:
            i += 1
        if i >= length_total:
            break
        marker = data[i]
        i += 1
        if marker in (0xD8, 0xD9, 0x01) or 0xD0 <= marker <= 0xD7:
            continue
        if marker == 0xDA:
            break
        if i + 2 > length_total:
            break
        segment_len = int.from_bytes(data[i : i + 2], "big")
        if segment_len < 2 or i + segment_len > length_total:
            raise MediaProcessingError("corrupted JPEG segment")
        if marker in sof_markers:
            if segment_len < 7:
                raise MediaProcessingError("corrupted JPEG frame header")
            height = int.from_bytes(data[i + 3 : i + 5], "big")
            width = int.from_bytes(data[i + 5 : i + 7], "big")
            if width <= 0 or height <= 0:
                raise MediaProcessingError("JPEG has invalid dimensions")
            return width, height, marker == 0xC2
        i += segment_len
    raise MediaProcessingError("JPEG dimensions not found")


class MediaProcessor:
    def __init__(
        self,
        *,
        magick_bin: Optional[str] = None,
        ffmpeg_bin: Optional[str] = None,
        ffprobe_bin: Optional[str] = None,
        timeout: float = 180.0,
        max_concurrency: int = 2,
        max_video_file_size: int = MAX_VIDEO_FILE_SIZE,
    ) -> None:
        self._magick_bin = magick_bin
        self._ffmpeg_bin = ffmpeg_bin
        self._ffprobe_bin = ffprobe_bin
        self._timeout = float(timeout)
        self._max_video_file_size = int(max_video_file_size)
        self._semaphore = threading.BoundedSemaphore(
            max(1, int(max_concurrency))
        )

    def _resolve_magick(self) -> str:
        if self._magick_bin:
            return self._magick_bin
        found = shutil.which("magick") or shutil.which("convert")
        if not found:
            raise MediaProcessingError("ImageMagick (magick/convert) not found")
        return found

    def _resolve_binary(self, name: str, override: Optional[str]) -> str:
        if override:
            return override
        found = shutil.which(name)
        if not found:
            raise MediaProcessingError(f"{name} not found")
        return found

    def _run(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        try:
            proc = subprocess.run(
                args,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=self._timeout,
                check=False,
            )
        except FileNotFoundError as exc:
            raise MediaProcessingError(
                f"{args[0]} not found"
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise MediaProcessingError(
                f"{args[0]} timed out after {self._timeout:.0f}s"
            ) from exc
        except OSError as exc:
            raise MediaProcessingError(f"{args[0]} failed: {exc}") from exc
        if proc.returncode != 0:
            stderr = (proc.stderr or proc.stdout or "").strip()
            if len(stderr) > 500:
                stderr = stderr[-500:]
            raise MediaProcessingError(
                f"{args[0]} exited with {proc.returncode}: {stderr}"
            )
        return proc

    def _probe(self, path: Path, *, ffprobe_bin: str) -> VideoProbe:
        proc = self._run(
            build_ffprobe_command(path, ffprobe_bin=ffprobe_bin)
        )
        return parse_ffprobe_output(proc.stdout or "")

    def process(
        self,
        input_path: Path | str,
        media_type: str,
        output_dir: Path | str,
    ) -> ProcessedMedia:
        if media_type not in {"photo", "video", "video_note"}:
            raise MediaRejected(f"unsupported media_type: {media_type}")
        source = Path(input_path)
        if not source.is_file():
            raise MediaProcessingError("input file does not exist")
        out_dir = Path(output_dir)
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise MediaProcessingError(
                f"cannot create temp directory: {exc}"
            ) from exc
        with self._semaphore:
            if media_type == "photo":
                return self.process_photo(source, out_dir)
            return self.process_video(source, media_type, out_dir)

    def process_photo(
        self, input_path: Path, output_dir: Path
    ) -> ProcessedMedia:
        magick_bin = self._resolve_magick()
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / "output.jpg"
        self._run(
            build_photo_command(
                input_path, output_path, magick_bin=magick_bin
            )
        )
        if not output_path.is_file() or output_path.stat().st_size == 0:
            raise MediaProcessingError("ImageMagick produced no output")
        width, height, progressive = read_jpeg_info(output_path)
        if progressive:
            raise MediaProcessingError("output JPEG must be baseline")
        short_side = min(width, height)
        if short_side < MIN_PHOTO_SHORT_SIDE:
            raise MediaRejected(
                f"photo short side {short_side}px is below "
                f"{MIN_PHOTO_SHORT_SIDE}px"
            )
        long_side = max(width, height)
        if long_side > MAX_DIMENSION:
            raise MediaProcessingError(
                f"photo long side {long_side}px exceeds {MAX_DIMENSION}px"
            )
        return ProcessedMedia(
            path=output_path,
            media_type="photo",
            mime_type="image/jpeg",
            extension="jpg",
            width=width,
            height=height,
            duration=None,
            source_duration=None,
            fps=None,
            file_size=output_path.stat().st_size,
            sha256=_sha256_file(output_path),
        )

    def process_video(
        self, input_path: Path, media_type: str, output_dir: Path
    ) -> ProcessedMedia:
        ffmpeg_bin = self._resolve_binary("ffmpeg", self._ffmpeg_bin)
        ffprobe_bin = self._resolve_binary("ffprobe", self._ffprobe_bin)
        source_probe = self._probe(input_path, ffprobe_bin=ffprobe_bin)
        if source_probe.duration <= 0:
            raise MediaProcessingError("cannot determine source duration")
        if source_probe.duration < MIN_VIDEO_DURATION:
            raise MediaRejected(
                f"video duration {source_probe.duration:.2f}s is below "
                f"{MIN_VIDEO_DURATION:.0f}s"
            )

        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / "output.mp4"
        logger.debug(
            "processing %s: duration=%.2fs hdr=%s rotation=%s",
            media_type,
            source_probe.duration,
            source_probe.is_hdr,
            source_probe.rotation,
        )
        self._run(
            build_video_command(
                input_path,
                output_path,
                ffmpeg_bin=ffmpeg_bin,
                is_hdr=source_probe.is_hdr,
            )
        )
        if not output_path.is_file() or output_path.stat().st_size == 0:
            raise MediaProcessingError("ffmpeg produced no output")

        out_probe = self._probe(output_path, ffprobe_bin=ffprobe_bin)
        self._validate_video_output(out_probe, output_path)

        file_size = output_path.stat().st_size
        if file_size > self._max_video_file_size:
            raise MediaRejected(
                f"processed video is {file_size} bytes, limit is "
                f"{self._max_video_file_size} bytes"
            )

        source_duration = (
            source_probe.duration
            if source_probe.duration > MAX_VIDEO_DURATION
            else None
        )
        return ProcessedMedia(
            path=output_path,
            media_type=media_type,
            mime_type="video/mp4",
            extension="mp4",
            width=out_probe.width,
            height=out_probe.height,
            duration=out_probe.duration,
            source_duration=source_duration,
            fps=int(round(out_probe.fps)),
            file_size=file_size,
            sha256=_sha256_file(output_path),
        )

    def _validate_video_output(
        self, probe: VideoProbe, output_path: Path
    ) -> None:
        if probe.codec_name != "h264":
            raise MediaProcessingError(
                f"unexpected video codec: {probe.codec_name or 'unknown'}"
            )
        profile = probe.profile.strip().lower()
        if profile and profile != "high":
            raise MediaProcessingError(
                f"unexpected H.264 profile: {probe.profile}"
            )
        if probe.level and probe.level > 41:
            raise MediaProcessingError(
                f"H.264 level {probe.level} exceeds 4.1"
            )
        if probe.pix_fmt and probe.pix_fmt != "yuv420p":
            raise MediaProcessingError(
                f"unexpected pixel format: {probe.pix_fmt}"
            )
        if probe.width <= 0 or probe.height <= 0:
            raise MediaProcessingError("invalid output dimensions")
        if probe.width % 2 or probe.height % 2:
            raise MediaProcessingError(
                f"odd output dimensions: {probe.width}x{probe.height}"
            )
        if max(probe.width, probe.height) > MAX_DIMENSION:
            raise MediaProcessingError(
                f"output dimensions {probe.width}x{probe.height} "
                f"exceed {MAX_DIMENSION}px"
            )
        if probe.sample_aspect_ratio and probe.sample_aspect_ratio not in {
            "1:1",
            "0:1",
            "0:0",
            "N/A",
        }:
            raise MediaProcessingError(
                f"non-square pixels: {probe.sample_aspect_ratio}"
            )
        if abs(probe.fps - TARGET_VIDEO_FPS) > 0.5:
            raise MediaProcessingError(
                f"unexpected frame rate: {probe.fps:.2f} fps"
            )
        if probe.duration <= 0:
            raise MediaProcessingError("cannot determine output duration")
        if probe.duration > MAX_VIDEO_DURATION + 0.1:
            raise MediaProcessingError(
                f"output duration {probe.duration:.2f}s exceeds "
                f"{MAX_VIDEO_DURATION:.0f}s"
            )
        if probe.duration < MIN_VIDEO_DURATION - MIN_VIDEO_OUTPUT_TOLERANCE:
            raise MediaRejected(
                f"processed video duration {probe.duration:.2f}s is below "
                f"{MIN_VIDEO_DURATION:.0f}s"
            )
        if not output_path.is_file():
            raise MediaProcessingError("processed video file disappeared")
