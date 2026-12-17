"""
BRO character importer for Windows.
Usage:
  python import_character.py denim "C:\Users\YourName\Desktop\bro-poses"
Optional:
  python import_character.py denim "C:\path\bro-poses" --fps 24
  python import_character.py --find-loop "C:\path\bro-poses\walk.mp4"

Creates:
  stickers/denim/idle.png
  stickers/denim/warn.png
  stickers/denim/angry.png
  stickers/denim/walk/0001.png ...
  stickers/denim/water/0001.png ...
  stickers/denim/happy/0001.png ...
"""
import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image
from rembg import remove, new_session


def require_ffmpeg():
    if shutil.which("ffmpeg") is None:
        raise SystemExit(
            "FFmpeg was not found. Install it with: winget install Gyan.FFmpeg\n"
            "Then close and reopen PowerShell and run ffmpeg -version."
        )


def cutout_image(source: Path, destination: Path, session):
    with Image.open(source) as im:
        rgba = im.convert("RGBA")
        result = remove(rgba, session=session)
        if not isinstance(result, Image.Image):
            from io import BytesIO
            result = Image.open(BytesIO(result)).convert("RGBA")
        else:
            result = result.convert("RGBA")
        destination.parent.mkdir(parents=True, exist_ok=True)
        result.save(destination, "PNG")
    print(f"Saved: {destination}")


def extract_video_frames(video: Path, output_dir: Path, fps: int, session):
    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="bro_frames_") as temp:
        temp_dir = Path(temp)
        pattern = temp_dir / "frame_%06d.png"
        command = [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(video), "-vf", f"fps={fps}", "-an", str(pattern)
        ]
        subprocess.run(command, check=True)
        frames = sorted(temp_dir.glob("frame_*.png"))
        if not frames:
            raise RuntimeError(f"No frames extracted from {video.name}")
        for index, frame in enumerate(frames, start=1):
            with Image.open(frame) as im:
                rgba = im.convert("RGBA")
                result = remove(rgba, session=session)
                if not isinstance(result, Image.Image):
                    from io import BytesIO
                    result = Image.open(BytesIO(result)).convert("RGBA")
                else:
                    result = result.convert("RGBA")
                result.save(output_dir / f"{index:04d}.png", "PNG")
            if index % 25 == 0 or index == len(frames):
                print(f"{video.name}: processed {index}/{len(frames)} frames")
    print(f"Saved {len(frames)} frames: {output_dir}")


def suggest_loop(video: Path):
    require_ffmpeg()
    if not video.is_file():
        raise SystemExit(f"Video not found: {video}")
    print("Video found. A seamless loop needs visual inspection; this script does not guess a trim point.")
    print("You can preview the clip and choose a matching start/end point before trimming.")


def main():
    parser = argparse.ArgumentParser(description="Import BRO character images and videos.")
    parser.add_argument("character", nargs="?", help="Character folder name, e.g. denim")
    parser.add_argument("source", nargs="?", help="Folder containing the six character files")
    parser.add_argument("--fps", type=int, default=24, help="Frames per second for MP4 conversion")
    parser.add_argument("--find-loop", dest="find_loop", help="Check a walk video before loop trimming")
    args = parser.parse_args()

    if args.find_loop:
        suggest_loop(Path(args.find_loop).expanduser())
        return

    if not args.character or not args.source:
        parser.error("Provide character and source folder, e.g. denim C:\\Users\\You\\Desktop\\bro-poses")

    require_ffmpeg()
    source = Path(args.source).expanduser().resolve()
    if not source.is_dir():
        raise SystemExit(f"Character folder does not exist: {source}")

    required = ["idle.png", "walk.mp4", "water.mp4", "happy.mp4", "warn.png", "angry.png"]
    missing = [name for name in required if not (source / name).is_file()]
    if missing:
        raise SystemExit("Missing files: " + ", ".join(missing))

    project_root = Path(__file__).resolve().parent.parent
    output = project_root / "stickers" / args.character
    output.mkdir(parents=True, exist_ok=True)

    print("Loading background-removal model (first run may download model files)...")
    session = new_session("u2net")

    for name in ["idle.png", "warn.png", "angry.png"]:
        cutout_image(source / name, output / name, session)

    for name in ["walk.mp4", "water.mp4", "happy.mp4"]:
        pose = Path(name).stem
        extract_video_frames(source / name, output / pose, args.fps, session)

    print("\nBRO character import completed.")
    print(f"Output folder: {output}")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        print(f"Command failed: {exc}", file=sys.stderr)
        sys.exit(exc.returncode or 1)
    except Exception as exc:
        print(f"Import failed: {exc}", file=sys.stderr)
        sys.exit(1)
