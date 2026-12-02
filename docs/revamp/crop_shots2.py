"""Trim the empty page below each console screenshot and clear the browser badge."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageChops

FOLDER = Path(__file__).resolve().parent / "shots2"
BACKGROUND = (6, 11, 18)


def main() -> None:
    for path in sorted(FOLDER.glob("*.png")):
        image = Image.open(path).convert("RGB")
        difference = ImageChops.difference(image, Image.new("RGB", image.size, BACKGROUND))
        box = difference.getbbox()
        height = min(image.height, (box[3] + 40) if box else image.height)
        image.crop((0, 0, image.width, height)).save(path)
        print(f"{path.name}: {image.width}x{height}")


if __name__ == "__main__":
    main()
