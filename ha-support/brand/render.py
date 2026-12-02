"""Render the Domova marks to PNG: add-on icon/logo, portal logo/icon, and a preview sheet.
Run in a container: python:3.13-alpine + apk cairo + pip cairosvg pillow; Montserrat.ttf next to this file."""
import io, sys
import cairosvg
from PIL import Image, ImageDraw, ImageFont
W = sys.argv[1] if len(sys.argv) > 1 else "/w"
BRONZE = (92, 65, 0)

def png(svg, size):
    return Image.open(io.BytesIO(cairosvg.svg2png(url=f"{W}/{svg}", output_width=size, output_height=size))).convert("RGBA")

def trimmed(svg, size):
    im = png(svg, size * 2); im = im.crop(im.getbbox()); im.thumbnail((size, size), Image.LANCZOS); return im

def font(px):
    f = ImageFont.truetype(f"{W}/Montserrat.ttf", px)
    try: f.set_variation_by_axes([600])
    except Exception: pass
    return f

def wordmark(svg, w, h, card=True, ink=BRONZE):
    S = 4; img = Image.new("RGBA", (w * S, h * S), (0, 0, 0, 0)); d = ImageDraw.Draw(img)
    if card: d.rounded_rectangle([0, 0, w * S - 1, h * S - 1], radius=12 * S, fill=(251, 250, 247, 255))
    pad = int(h * S * 0.12); mk = trimmed(svg, h * S - 2 * pad)
    img.alpha_composite(mk, (pad, (h * S - mk.height) // 2))
    tx = pad + mk.width + int(h * S * 0.14); avail = w * S - tx - pad
    px = int(h * S * 0.40); f = font(px); bb = d.textbbox((0, 0), "DOMOVA", font=f)
    if bb[2] - bb[0] > avail: f = font(int(px * avail / (bb[2] - bb[0]))); bb = d.textbbox((0, 0), "DOMOVA", font=f)
    d.text((tx - bb[0], (h * S - (bb[3] - bb[1])) // 2 - bb[1]), "DOMOVA", font=f, fill=ink + (255,))
    return img.resize((w, h), Image.LANCZOS)

def sheet(svgs, out):
    rows = []
    for svg in svgs:
        for bg in ((255, 255, 255), (28, 28, 28)):
            row = Image.new("RGBA", (1180, 540), bg + (255,)); x = 20
            for s in (512, 128, 64, 32):
                row.alpha_composite(trimmed(svg, s), (x, (540 - s) // 2 if s < 512 else 14)); x += s + 30
            row.alpha_composite(wordmark(svg, 250, 100), (x - 10, 60))
            rows.append(row)
    sh = Image.new("RGBA", (1180, 540 * len(rows))); [sh.alpha_composite(r, (0, 540 * i)) for i, r in enumerate(rows)]
    sh.convert("RGB").save(out)

if __name__ == "__main__":
    if sys.argv[2:3] == ["sheet"]:
        sheet(sys.argv[3:], f"{W}/preview.png")
    else:                                    # build the final set from one mark
        svg = sys.argv[2]
        ic = Image.new("RGBA", (128, 128), (0, 0, 0, 0)); mk = trimmed(svg, 120); ic.alpha_composite(mk, ((128 - mk.width) // 2, (128 - mk.height) // 2))
        ic.save(f"{W}/out-icon.png", optimize=True)                       # add-on store icon 128x128
        wordmark(svg, 250, 100).save(f"{W}/out-logo.png", optimize=True)   # add-on page logo 250x100
        wordmark(svg, 222, 54, card=False).save(f"{W}/out-portal-logo.png", optimize=True)
        trimmed(svg, 64).save(f"{W}/out-portal-icon.png", optimize=True)
