"""Draws the Pinwall icon (a tiny masonry grid) so no image files need shipping."""

from PIL import Image, ImageDraw

TILE_COLORS = ["#e9b384", "#c86b5b", "#8fa98a", "#d9cbb0", "#5f7d8c", "#e3a0a0", "#b9c7a5"]


def make_icon(size=256):
    s = size / 64
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, size - 1, size - 1), radius=int(14 * s), fill="#141416")
    # three columns of tiles that all end on the same line, like the wallpaper
    cols = [(6, [20, 28]), (25, [32, 16]), (44, [14, 34])]
    k = 0
    for x, heights in cols:
        y = 6
        for h in heights:
            d.rounded_rectangle((x * s, y * s, (x + 14) * s, (y + h) * s), radius=int(3 * s),
                                fill=TILE_COLORS[k % len(TILE_COLORS)])
            y += h + 4
            k += 1
    return im


def save_ico(path):
    make_icon(256).save(path, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48),
                                                   (64, 64), (128, 128), (256, 256)])


if __name__ == "__main__":
    import sys
    save_ico(sys.argv[1] if len(sys.argv) > 1 else "assets/pinwall.ico")
