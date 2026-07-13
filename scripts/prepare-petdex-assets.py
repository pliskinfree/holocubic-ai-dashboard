#!/usr/bin/env python3
"""Download selected Petdex spritesheets and build ESP32-friendly GIFs.

Generated assets are intentionally local-only. Petdex pet artwork is owned by
its submitter and is not covered by this project's MIT license.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

try:
    from PIL import Image
except ImportError as exc:  # pragma: no cover - depends on local tooling
    raise SystemExit(
        "Pillow is required for pet conversion. Install it with: "
        "python3 -m pip install Pillow"
    ) from exc


FRAME_COLUMNS = 8
FRAME_ROWS = 9
FRAME_WIDTH = 192
FRAME_HEIGHT = 208
OUTPUT_SIZE = (92, 100)
FRAME_DURATION_MS = 150


@dataclass(frozen=True)
class Pet:
    slot: str
    slug: str
    name: str
    submitter: str
    page_url: str
    spritesheet_url: str
    background: tuple[int, int, int]
    # Rows are selected for their visual meaning on the HoloCubic screen.
    state_rows: dict[str, int]


PETS = (
    Pet(
        slot="claude",
        slug="clawd-3",
        name="Clawd",
        submitter="鲲 张.",
        page_url="https://petdex.dev/pets/clawd-3",
        spritesheet_url=(
            "https://assets.petdex.dev/pets/clawd-15b08b326db1/sprite.webp"
        ),
        background=(0x21, 0x18, 0x15),
        state_rows={
            "idle": 0,
            "thinking": 6,
            "working": 7,
            "waiting": 5,
            "complete": 1,
            "error": 3,
        },
    ),
    Pet(
        slot="codex",
        slug="code-default",
        name="codux",
        submitter="duxphp",
        page_url="https://petdex.dev/pets/code-default",
        spritesheet_url=(
            "https://assets.petdex.dev/pets/code-default-b8d1325596f0/sprite.png"
        ),
        background=(0x0A, 0x21, 0x1C),
        state_rows={
            "idle": 0,
            "thinking": 6,
            "working": 8,
            "waiting": 7,
            "complete": 4,
            "error": 5,
        },
    ),
)


def download(url: str) -> bytes:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "holocubic-ai-dashboard pet asset builder"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def opaque_palette_frame(
    frame: Image.Image, background: tuple[int, int, int]
) -> Image.Image:
    """Composite onto the card color to avoid LVGL GIF loop flicker."""
    rgba = frame.convert("RGBA")
    canvas = Image.new("RGB", rgba.size, background)
    canvas.paste(rgba, mask=rgba.getchannel("A"))
    return canvas.quantize(colors=256, method=Image.Quantize.MEDIANCUT)


def extract_state_frames(
    sheet: Image.Image, row: int, background: tuple[int, int, int]
) -> list[Image.Image]:
    frames: list[Image.Image] = []
    for column in range(FRAME_COLUMNS):
        left = column * FRAME_WIDTH
        top = row * FRAME_HEIGHT
        frame = sheet.crop(
            (left, top, left + FRAME_WIDTH, top + FRAME_HEIGHT)
        ).convert("RGBA")
        # Petdex reserves a fixed number of cells per row, but shorter
        # animations leave trailing cells fully transparent. Encoding those
        # cells makes the pet disappear briefly at the end of every loop.
        if frame.getchannel("A").getbbox() is None:
            continue
        frame = frame.resize(OUTPUT_SIZE, Image.Resampling.NEAREST)
        frames.append(opaque_palette_frame(frame, background))
    if not frames:
        raise ValueError(f"spritesheet row {row} does not contain any frames")
    return frames


def build_pet(pet: Pet, output_dir: Path, cache_dir: Path) -> dict[str, object]:
    suffix = Path(urllib.parse.urlparse(pet.spritesheet_url).path).suffix or ".img"
    cached = cache_dir / f"{pet.slug}{suffix}"
    if not cached.exists():
        cached.write_bytes(download(pet.spritesheet_url))

    sheet = Image.open(cached).convert("RGBA")
    expected = (FRAME_COLUMNS * FRAME_WIDTH, FRAME_ROWS * FRAME_HEIGHT)
    if sheet.size != expected:
        raise ValueError(
            f"{pet.slug}: expected spritesheet {expected}, got {sheet.size}"
        )

    pet_dir = output_dir / pet.slot
    pet_dir.mkdir(parents=True, exist_ok=True)
    sizes: dict[str, int] = {}
    for state, row in pet.state_rows.items():
        frames = extract_state_frames(sheet, row, pet.background)
        target = pet_dir / f"{state}.gif"
        frames[0].save(
            target,
            save_all=True,
            append_images=frames[1:],
            duration=FRAME_DURATION_MS,
            loop=0,
            # Keep the current full frame until the next frame is ready.
            # Disposal=2 plus transparency briefly clears LVGL's canvas at
            # the loop boundary on the ESP32 firmware.
            disposal=1,
            optimize=False,
        )
        sizes[state] = target.stat().st_size

    return {
        "slot": pet.slot,
        "slug": pet.slug,
        "name": pet.name,
        "submitter": pet.submitter,
        "source": pet.page_url,
        "spritesheet": pet.spritesheet_url,
        "license": "Not declared by the Petdex package; local use only",
        "state_rows": pet.state_rows,
        "files": sizes,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build local HoloCubic GIFs from selected Petdex pets"
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "package" / "pets",
    )
    parser.add_argument(
        "--cache",
        type=Path,
        default=Path.home() / ".cache" / "holocubic-ai-dashboard" / "petdex",
    )
    args = parser.parse_args(argv)
    args.output.mkdir(parents=True, exist_ok=True)
    args.cache.mkdir(parents=True, exist_ok=True)

    manifest = [build_pet(pet, args.output, args.cache) for pet in PETS]
    (args.output / "attribution.json").write_text(
        json.dumps(
            {
                "generated": True,
                "project_license_applies": False,
                "pets": manifest,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    total = sum(
        size
        for item in manifest
        for size in dict(item["files"]).values()
    )
    print(f"Prepared {len(manifest)} pets in {args.output} ({total} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
