"""Generate the fictional sample documents used by the ClaimDesk demo.

Everything here is made up and matches the seeded policy MP-1001:
Arjun Sharma / Hyundai i20 / KA-01-AB-1234 / Bengaluru.

Run from the project root:
    python sample_docs/generate.py

Outputs:
    registration-certificate.png
    driving-licence.png
    repair-estimate.png   (plus repair-estimate.pdf for the upload path)
    damage-photo-1.png
    damage-photo-2.png
"""
import math
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = Path(__file__).resolve().parent
FONT_DIR = Path("C:/Windows/Fonts")

INK = (26, 34, 46)
MUTED = (94, 105, 118)
FAINT = (150, 158, 168)
LINE = (198, 205, 214)
PAPER = (252, 250, 244)
BRAND = (15, 103, 96)
SAFFRON = (222, 132, 48)
GREEN = (32, 122, 74)
RED = (176, 46, 46)
BLUE = (36, 76, 140)


def font(size, weight="regular"):
    names = {
        "regular": "segoeui.ttf",
        "semibold": "seguisb.ttf",
        "bold": "seguisb.ttf",
        "mono": "consola.ttf",
        "monob": "consolab.ttf",
        "serif": "georgia.ttf",
    }
    name = names.get(weight, "segoeui.ttf")
    path = FONT_DIR / name
    if not path.exists():
        path = FONT_DIR / "segoeui.ttf"
    return ImageFont.truetype(str(path), size)


def text(draw, xy, value, size=28, weight="regular", fill=INK, anchor="la"):
    draw.text(xy, value, font=font(size, weight), fill=fill, anchor=anchor)


def label_value(draw, x, y, label, value, label_w=0, size=25):
    text(draw, (x, y), label.upper(), 15, "semibold", MUTED)
    text(draw, (x + label_w, y + 20), value, size, "semibold", INK)


def guilloche(img, box, color=(205, 210, 205), alpha=26, rings=26, seed=1):
    """Very light security-style line pattern."""
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    rnd = random.Random(seed)
    x0, y0, x1, y1 = box
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    for i in range(rings):
        rx = (x1 - x0) * (0.18 + 0.8 * i / rings)
        ry = (y1 - y0) * (0.1 + 0.8 * i / rings)
        pts = []
        for step in range(181):
            a = math.radians(step * 2)
            wob = 1 + 0.045 * math.sin(a * 5 + i)
            pts.append((cx + math.cos(a) * rx * wob, cy + math.sin(a) * ry * wob))
        d.line(pts, fill=color + (alpha,), width=1)
    img.alpha_composite(layer)


def qr_block(draw, x, y, size, seed=7):
    rnd = random.Random(seed)
    cell = size // 25
    draw.rectangle([x - 6, y - 6, x + size + 6, y + size + 6], fill=(255, 255, 255), outline=LINE)
    for row in range(25):
        for col in range(25):
            finder = (
                row < 7 and col < 7
                or row < 7 and col >= 18
                or row >= 18 and col < 7
            )
            on = finder and (row in (0, 6) or col in (0, 6) or (2 <= row <= 4 and 2 <= col <= 4))
            if not finder and rnd.random() < 0.44:
                on = True
            if on:
                draw.rectangle(
                    [x + col * cell, y + row * cell, x + (col + 1) * cell - 1, y + (row + 1) * cell - 1],
                    fill=(30, 36, 44),
                )


def circular_stamp(img, center, radius, line1, line2, color=(150, 60, 60, 150)):
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    cx, cy = center
    d.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], outline=color, width=4)
    d.ellipse([cx - radius + 10, cy - radius + 10, cx + radius - 10, cy + radius - 10],
              outline=color, width=2)
    f = font(max(12, radius // 5), "bold")
    d.text((cx, cy - radius * 0.18), line1, font=f, fill=color, anchor="mm")
    d.text((cx, cy + radius * 0.24), line2, font=f, fill=color, anchor="mm")
    img.alpha_composite(layer)


def paper(width, height, tint=PAPER):
    img = Image.new("RGBA", (width, height), tint + (255,))
    # Faint paper grain.
    noise = Image.effect_noise((width, height), 12).convert("L")
    grain = Image.new("RGBA", (width, height), (255, 255, 255, 0))
    grain.putalpha(noise.point(lambda v: int(v * 0.055)))
    img.alpha_composite(grain)
    return img


def watermark(img, value, size=150, angle=24, alpha=26, center=None):
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    f = font(size, "bold")
    bbox = d.textbbox((0, 0), value, font=f)
    tmp = Image.new("RGBA", (bbox[2] + 40, bbox[3] + 40), (0, 0, 0, 0))
    td = ImageDraw.Draw(tmp)
    td.text((20, 20), value, font=f, fill=(90, 100, 110, alpha))
    tmp = tmp.rotate(angle, expand=True, resample=Image.BICUBIC)
    cx, cy = center or (img.width // 2, img.height // 2)
    layer.alpha_composite(tmp, (int(cx - tmp.width / 2), int(cy - tmp.height / 2)))
    img.alpha_composite(layer)


# --------------------------------------------------------------------------
# Registration certificate
# --------------------------------------------------------------------------

def registration_certificate():
    W, H = 1400, 900
    img = paper(W, H)
    guilloche(img, (40, 40, W - 40, H - 40), seed=11)
    d = ImageDraw.Draw(img)

    d.rectangle([0, 0, W, 12], fill=SAFFRON)
    d.rectangle([0, 12, W, 22], fill=(255, 255, 255))
    d.rectangle([0, 22, W, 32], fill=GREEN)

    # Emblem
    ex, ey, er = 112, 122, 44
    d.ellipse([ex - er, ey - er, ex + er, ey + er], outline=BLUE, width=3)
    for i in range(24):
        a = i * math.tau / 24
        d.line([ex, ey, ex + math.cos(a) * (er - 8), ey + math.sin(a) * (er - 8)],
               fill=BLUE, width=1)
    text(d, (ex, ey), "INDIA", 13, "bold", BLUE, "mm")

    text(d, (185, 74), "GOVERNMENT OF KARNATAKA", 32, "bold", INK)
    text(d, (185, 116), "TRANSPORT DEPARTMENT  ·  REGISTRATION CERTIFICATE", 22, "semibold", MUTED)
    text(d, (185, 152), "Form 23A  ·  Central Motor Vehicles Rules, 1989", 16, "regular", FAINT)

    # Registration number plate
    d.rounded_rectangle([60, 205, 740, 292], radius=10, fill=(255, 255, 255), outline=(40, 46, 56), width=3)
    text(d, (80, 222), "REGISTRATION NUMBER", 15, "semibold", MUTED)
    text(d, (80, 244), "KA 01 AB 1234", 54, "monob", INK)
    text(d, (700, 258), "IND", 22, "bold", BLUE, "ra")

    qr_block(d, 1150, 106, 150, seed=23)
    text(d, (1225, 272), "Scan to verify", 14, "regular", MUTED, "ma")

    rows = [
        ("Owner name", "ARJUN SHARMA"),
        ("Father's name", "RAMESH SHARMA"),
        ("Address", "42, 3rd Cross, Indiranagar, Bengaluru – 560038"),
        ("Vehicle class", "PASSENGER CAR (LMV)"),
        ("Make / model", "Hyundai Motor India Ltd  ·  i20 Sportz"),
        ("Fuel / cubic capacity", "Petrol  ·  1197 cc"),
        ("Chassis number", "MALBB51CLPM123456"),
        ("Engine number", "G4LA1234567"),
        ("Colour / seating", "Polar White  ·  5 seats"),
    ]
    y = 326
    for label, value in rows:
        text(d, (62, y), label.upper(), 15, "semibold", MUTED)
        text(d, (330, y - 2), value, 23, "semibold", INK)
        y += 42

    # Dates panel
    d.rounded_rectangle([850, 326, 1340, 514], radius=10, fill=(255, 255, 255, 230), outline=LINE)
    dates = [
        ("Date of registration", "10-08-2024"),
        ("Registration valid up to", "09-08-2039"),
        ("Fitness valid up to", "09-08-2039"),
        ("Tax paid up to", "09-08-2039"),
    ]
    yy = 348
    for label, value in dates:
        text(d, (872, yy), label, 17, "regular", MUTED)
        text(d, (1316, yy), value, 20, "semibold", INK, "ra")
        d.line([872, yy + 31, 1316, yy + 31], fill=(226, 230, 236), width=1)
        yy += 42

    text(d, (62, 700), "HYPOTHECATION", 15, "semibold", MUTED)
    text(d, (62, 722), "HDFC Bank Ltd, Indiranagar Branch, Bengaluru", 21, "semibold", INK)
    text(d, (62, 756), "Hypothecation termination, if any, must be recorded with the Registering Authority.",
         16, "regular", MUTED)

    # Signature + stamp
    d.line([960, 790, 1280, 790], fill=LINE, width=1)
    text(d, (1120, 802), "Registering Authority", 19, "semibold", INK, "ma")
    text(d, (1120, 828), "Bengaluru (Central)  ·  KA-01", 15, "regular", MUTED, "ma")
    circular_stamp(img, (1090, 745), 58, "RTO KA-01", "BENGALURU")

    text(d, (62, 838), "This is a computer-generated sample document for the ClaimDesk demo. "
                       "The person, vehicle and numbers are fictional.", 14, "regular", FAINT)
    d.rectangle([40, 40, W - 40, H - 40], outline=(120, 128, 138), width=2)

    img.convert("RGB").save(OUT / "registration-certificate.png", optimize=True)


# --------------------------------------------------------------------------
# Driving licence
# --------------------------------------------------------------------------

def driving_licence():
    W, H = 1400, 900
    img = paper(W, H, tint=(248, 249, 246))
    guilloche(img, (40, 40, W - 40, H - 40), color=(190, 198, 208), alpha=30, seed=5)
    d = ImageDraw.Draw(img)

    d.rectangle([0, 0, W, 12], fill=SAFFRON)
    d.rectangle([0, 12, W, 22], fill=(255, 255, 255))
    d.rectangle([0, 22, W, 32], fill=GREEN)

    d.ellipse([70, 66, 148, 144], outline=BLUE, width=3)
    for i in range(24):
        a = i * math.tau / 24
        d.line([109, 105, 109 + math.cos(a) * 31, 105 + math.sin(a) * 31], fill=BLUE, width=1)
    text(d, (109, 105), "INDIA", 12, "bold", BLUE, "mm")

    text(d, (172, 66), "UNION OF INDIA", 34, "bold", INK)
    text(d, (172, 110), "MINISTRY OF ROAD TRANSPORT & HIGHWAYS", 18, "semibold", MUTED)
    text(d, (172, 142), "STATE OF KARNATAKA  ·  TRANSPORT DEPARTMENT", 18, "semibold", MUTED)

    text(d, (1050, 72), "FORM 6", 20, "semibold", BLUE)
    text(d, (1050, 100), "DRIVING LICENCE", 30, "bold", BLUE)
    text(d, (1050, 140), "MOTOR VEHICLES ACT, 1988", 14, "regular", MUTED)

    # Portrait
    d.rounded_rectangle([70, 196, 346, 524], radius=12, fill=(226, 234, 238), outline=LINE, width=2)
    d.ellipse([150, 242, 266, 358], fill=(150, 165, 176))
    d.rounded_rectangle([112, 380, 304, 500], radius=70, fill=(150, 165, 176))
    d.rectangle([70, 470, 346, 524], fill=(220, 228, 232, 220))
    text(d, (208, 498), "SAMPLE PHOTO", 15, "semibold", MUTED, "ma")

    # Licence number
    d.rounded_rectangle([378, 196, 1030, 280], radius=8, fill=(255, 255, 255), outline=LINE, width=2)
    text(d, (398, 208), "DRIVING LICENCE NUMBER", 14, "semibold", MUTED)
    text(d, (398, 230), "KA0120240012345", 46, "monob", INK)

    left = [
        ("Name", "ARJUN SHARMA"),
        ("Son of", "RAMESH SHARMA"),
        ("Date of birth", "12-04-1990"),
        ("Blood group", "B+"),
        ("Address", "42, 3rd Cross, Indiranagar"),
        ("", "Bengaluru – 560038, Karnataka"),
    ]
    y = 312
    for label, value in left:
        if label:
            text(d, (378, y), label.upper(), 14, "semibold", MUTED)
        text(d, (378, y + (18 if label else 0)), value, 22, "semibold", INK)
        y += 56 if label else 30

    # Right data card
    d.rounded_rectangle([1030, 196, 1340, 700], radius=10, fill=(255, 255, 255, 220), outline=LINE)
    right = [
        ("Date of issue", "15-08-2019"),
        ("Valid till", "14-08-2039"),
        ("Authority", "RTO Bengaluru Central"),
        ("Class of vehicle", "LMV, MCWG"),
        ("COV", "LMV-NT"),
        ("Badge no.", "—"),
    ]
    yy = 216
    for label, value in right:
        text(d, (1050, yy), label.upper(), 13, "semibold", MUTED)
        text(d, (1050, yy + 18), value, 19, "semibold", INK)
        yy += 76

    # Hologram
    hx, hy, hr = 1185, 640, 46
    d.ellipse([hx - hr, hy - hr, hx + hr, hy + hr], fill=(210, 232, 226), outline=(120, 170, 160), width=2)
    text(d, (hx, hy - 8), "KA-01", 18, "bold", (40, 110, 100), "mm")
    text(d, (hx, hy + 18), "RTO", 12, "semibold", (60, 120, 110), "mm")

    # MRZ-like strip
    d.rectangle([70, 720, 1050, 800], fill=(244, 246, 243), outline=LINE)
    text(d, (84, 730), "KA0120240012345<<SHARMA<<ARJUN<<<<<<<<<<<<<<<<", 20, "mono", (60, 70, 80))
    text(d, (84, 760), "9004124M3908148KA01LMVMCWG<<<<<<<<<<<<<<<<<<<<<", 20, "mono", (60, 70, 80))

    d.line([70, 816, 470, 816], fill=LINE, width=1)
    text(d, (270, 826), "Signature of holder", 14, "regular", MUTED, "ma")
    d.line([960, 816, 1330, 816], fill=LINE, width=1)
    text(d, (1145, 826), "Licensing Authority  ·  KA-01", 14, "regular", MUTED, "ma")
    circular_stamp(img, (1180, 760), 40, "RTO KA-01", "ISSUED", (40, 100, 90, 130))

    text(d, (70, 852), "Fictional sample document for the ClaimDesk demo.", 13, "regular", FAINT)
    d.rectangle([40, 40, W - 40, 882], outline=(130, 138, 148), width=2)

    img.convert("RGB").save(OUT / "driving-licence.png", optimize=True)


# --------------------------------------------------------------------------
# Repair estimate
# --------------------------------------------------------------------------

def repair_estimate():
    W, H = 1000, 1320
    img = paper(W, H)
    d = ImageDraw.Draw(img)

    d.rectangle([0, 0, W, 126], fill=(20, 40, 44))
    d.rounded_rectangle([44, 34, 100, 90], radius=12, fill=(230, 240, 236))
    text(d, (72, 62), "H", 34, "bold", (20, 40, 44), "mm")
    text(d, (118, 34), "HEBBAL CAR CLINIC", 27, "bold", (245, 248, 246))
    text(d, (118, 68), "Multi-brand car repair  ·  Insurance approved", 14, "regular", (190, 205, 200))
    text(d, (118, 90), "2nd Main Road, Hebbal, Bengaluru 560024  ·  +91 80 4123 8899", 13, "regular", (190, 205, 200))
    text(d, (952, 34), "GSTIN", 12, "semibold", (160, 180, 174), "ra")
    text(d, (952, 52), "29ABCDE1234F1Z5", 15, "mono", (235, 242, 239), "ra")
    text(d, (952, 82), "EST-2026-1842", 15, "mono", (235, 242, 239), "ra")

    text(d, (52, 158), "REPAIR ESTIMATE", 34, "bold", INK)
    text(d, (52, 200), "Estimate no.", 13, "semibold", MUTED)
    text(d, (52, 218), "HC-2026-1842", 20, "semibold", INK)
    text(d, (280, 200), "Date", 13, "semibold", MUTED)
    text(d, (280, 218), "02-12-2026", 20, "semibold", INK)
    text(d, (452, 200), "Valid for", 13, "semibold", MUTED)
    text(d, (452, 218), "15 days", 20, "semibold", INK)
    text(d, (620, 200), "Prepared by", 13, "semibold", MUTED)
    text(d, (620, 218), "R. Kulkarni", 20, "semibold", INK)

    d.rounded_rectangle([52, 264, 948, 432], radius=10, fill=(255, 255, 255), outline=LINE)
    label_value(d, 72, 280, "Customer", "Arjun Sharma", 0, 22)
    label_value(d, 72, 328, "Vehicle", "Hyundai i20  ·  KA-01-AB-1234", 0, 22)
    label_value(d, 520, 280, "Phone", "+91 98450 22117", 0, 22)
    label_value(d, 520, 328, "Odometer", "24,318 km", 0, 22)
    text(d, (72, 378), "INCIDENT", 12, "semibold", MUTED)
    text(d, (72, 396), "Rear-end collision  ·  rear bumper and left tail lamp damaged", 17, "semibold", INK)

    # Table header
    ty = 448
    d.rectangle([52, ty, 948, ty + 44], fill=(232, 238, 235))
    text(d, (68, ty + 13), "#", 14, "bold", MUTED)
    text(d, (108, ty + 13), "DESCRIPTION", 14, "bold", MUTED)
    text(d, (598, ty + 13), "TYPE", 14, "bold", MUTED)
    text(d, (748, ty + 13), "QTY", 14, "bold", MUTED)
    text(d, (808, ty + 13), "RATE", 14, "bold", MUTED)
    text(d, (922, ty + 13), "AMOUNT", 14, "bold", MUTED, "ra")

    rows = [
        ("1", "Rear bumper assembly", "Plastic", "1", "9,500", "9,500"),
        ("2", "Tail lamp assembly (LH)", "Plastic", "1", "4,200", "4,200"),
        ("3", "Bumper painting & blending", "Paint", "1", "3,000", "3,000"),
        ("4", "Labour – refit, alignment", "Labour", "1", "1,300", "1,300"),
    ]
    y = ty + 44
    for i, (num, desc, part, qty, rate, amount) in enumerate(rows):
        if i % 2 == 0:
            d.rectangle([52, y, 948, y + 58], fill=(250, 251, 249))
        text(d, (68, y + 18), num, 17, "regular", MUTED)
        text(d, (108, y + 18), desc, 19, "semibold", INK)
        text(d, (598, y + 18), part, 17, "regular", MUTED)
        text(d, (754, y + 18), qty, 17, "regular", INK)
        text(d, (812, y + 18), "₹" + rate, 18, "regular", INK)
        text(d, (930, y + 18), "₹" + amount, 18, "semibold", INK, "ra")
        d.line([52, y + 58, 948, y + 58], fill=(232, 236, 240), width=1)
        y += 58

    d.rectangle([52, ty, 948, y], outline=LINE)

    # Totals
    d.rounded_rectangle([560, y + 24, 948, y + 150], radius=10, fill=(247, 249, 246), outline=LINE)
    text(d, (580, y + 38), "Taxable value", 16, "regular", MUTED)
    text(d, (928, y + 38), "₹15,254", 18, "semibold", INK, "ra")
    text(d, (580, y + 70), "GST @ 18%", 16, "regular", MUTED)
    text(d, (928, y + 70), "₹2,746", 18, "semibold", INK, "ra")
    d.line([580, y + 102, 928, y + 102], fill=LINE)
    text(d, (580, y + 112), "TOTAL (incl. GST)", 17, "bold", INK)
    text(d, (928, y + 112), "₹18,000", 26, "bold", INK, "ra")

    text(d, (72, y + 34), "Amount in words", 13, "semibold", MUTED)
    text(d, (72, y + 54), "Rupees Eighteen Thousand Only", 20, "semibold", INK)
    text(d, (72, y + 96), "All amounts are inclusive of GST.", 14, "regular", MUTED)

    # Notes
    d.rounded_rectangle([52, y + 180, 948, y + 332], radius=10, fill=(255, 255, 255), outline=LINE)
    text(d, (72, y + 196), "TERMS", 13, "semibold", MUTED)
    notes = [
        "Estimate is valid for 15 days from the date above.",
        "Repair work begins only after the insurer approves the claim.",
        "Parts are subject to availability; prices may change after strip-down.",
        "Painting includes blending on adjacent panels.",
    ]
    ny = y + 220
    for note in notes:
        d.ellipse([74, ny + 7, 82, ny + 15], fill=BRAND)
        text(d, (94, ny), note, 16, "regular", INK)
        ny += 27

    # Signature
    d.line([650, y + 436, 930, y + 436], fill=LINE)
    text(d, (790, y + 446), "For Hebbal Car Clinic", 15, "semibold", INK, "ma")
    text(d, (790, y + 470), "Authorised signatory", 14, "regular", MUTED, "ma")
    circular_stamp(img, (790, y + 386), 46, "HEBBAL CAR", "CLINIC · BLR", (60, 100, 90, 140))

    watermark(img, "SAMPLE ESTIMATE", 92, 18, 20, (500, 1010))
    text(d, (500, 1280), "Fictional sample document for the ClaimDesk demo. Not a real invoice.",
         13, "regular", FAINT, "ma")

    img.convert("RGB").save(OUT / "repair-estimate.png", optimize=True)
    # The customer estimate uploader also accepts PDFs, so ship the same sheet
    # as a PDF for testing that path.
    img.convert("RGB").save(
        OUT / "repair-estimate.pdf", "PDF", resolution=150.0, title="Repair estimate"
    )


# --------------------------------------------------------------------------
# Damage photos (illustrative phone-style shots)
# --------------------------------------------------------------------------

def sky_and_road(W, H, horizon=0.42):
    img = Image.new("RGB", (W, H))
    px = img.load()
    hz = int(H * horizon)
    for y in range(H):
        if y < hz:
            t = y / max(hz, 1)
            top = (126, 168, 196)
            bottom = (206, 220, 226)
            colour = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
        else:
            t = (y - hz) / max(H - hz, 1)
            top = (96, 98, 100)
            bottom = (54, 56, 58)
            colour = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
        for x in range(W):
            px[x, y] = colour
    return img


def car_rear(draw, x, y, w, h, colour=(232, 236, 238)):
    body = (196, 202, 206)
    dark = (36, 42, 48)
    # Shadow
    draw.ellipse([x - w * 0.12, y + h * 0.86, x + w * 1.12, y + h * 1.02], fill=(30, 32, 34))
    # Roof / rear glass
    draw.rounded_rectangle([x + w * 0.12, y, x + w * 0.88, y + h * 0.4], radius=int(h * 0.07), fill=colour)
    draw.rounded_rectangle([x + w * 0.18, y + h * 0.05, x + w * 0.82, y + h * 0.3], radius=int(h * 0.04), fill=dark)
    # Body
    draw.rounded_rectangle([x, y + h * 0.3, x + w, y + h * 0.88], radius=int(h * 0.07), fill=colour)
    # Tail lights
    draw.rounded_rectangle([x + w * 0.035, y + h * 0.38, x + w * 0.19, y + h * 0.52], radius=8, fill=(150, 34, 34))
    draw.rounded_rectangle([x + w * 0.81, y + h * 0.38, x + w * 0.965, y + h * 0.52], radius=8, fill=(150, 34, 34))
    # Bumper
    draw.rounded_rectangle([x, y + h * 0.72, x + w, y + h * 0.88], radius=int(h * 0.05), fill=body)
    # Exhaust
    draw.ellipse([x + w * 0.74, y + h * 0.84, x + w * 0.8, y + h * 0.89], fill=(70, 72, 74))
    # Number plate (sits on the bumper)
    draw.rounded_rectangle([x + w * 0.36, y + h * 0.735, x + w * 0.64, y + h * 0.845], radius=4,
                           fill=(248, 248, 240), outline=(60, 64, 68), width=2)


def damage_photo_one():
    W, H = 1200, 900
    img = sky_and_road(W, H)
    d = ImageDraw.Draw(img)

    # Road markings
    d.rectangle([0, int(H * 0.42), W, int(H * 0.425)], fill=(70, 74, 78))
    for i in range(0, W, 160):
        d.rectangle([i, int(H * 0.78), i + 90, int(H * 0.795)], fill=(190, 190, 182))

    # Distant trees / buildings
    rnd = random.Random(9)
    for i in range(16):
        bx = rnd.randint(0, W)
        bh = rnd.randint(40, 130)
        d.rectangle([bx, int(H * 0.42) - bh, bx + rnd.randint(28, 70), int(H * 0.42)],
                    fill=(92 + i * 2, 108, 98))

    car_rear(d, 250, 330, 700, 360)
    # Registration plate text
    text(d, (600, 615), "KA 01 AB 1234", 28, "monob", (40, 46, 52), "mm")

    # Dent and scrapes on the bumper (left of the plate)
    dent = [(300, 616), (330, 598), (395, 594), (432, 612),
            (424, 640), (340, 646)]
    d.polygon(dent, fill=(176, 180, 182))
    for i in range(5):
        d.line([(316 + i * 22, 606 + (i % 2) * 8), (342 + i * 22, 638 - (i % 2) * 6)],
               fill=(120, 124, 128), width=2)
    # Cracked left tail lamp
    d.line([(300, 470), (340, 500), (320, 535), (360, 560)], fill=(245, 245, 235), width=3)
    d.line([(330, 480), (310, 530)], fill=(245, 245, 235), width=2)
    # Scratches on paint
    for i in range(4):
        d.line([(690 + i * 14, 520), (760 + i * 10, 610)], fill=(190, 194, 196), width=2)

    # Phone-photo overlays
    d.rounded_rectangle([28, 28, 250, 74], radius=10, fill=(0, 0, 0))
    text(d, (44, 38), "SAMPLE PHOTO", 20, "semibold", (255, 255, 255))
    text(d, (W - 36, H - 58), "12/01/2026  14:32", 22, "semibold", (255, 255, 255), "ra")
    text(d, (W - 36, H - 28), "Hebbal, Bengaluru  ·  HDR", 16, "regular", (230, 230, 230), "ra")

    # Vignette + grain
    vignette = Image.new("L", (W, H), 0)
    vd = ImageDraw.Draw(vignette)
    vd.ellipse([-W * 0.25, -H * 0.25, W * 1.25, H * 1.25], fill=255)
    vignette = vignette.filter(ImageFilter.GaussianBlur(120))
    black = Image.new("RGB", (W, H), (10, 12, 14))
    img = Image.composite(img, black, vignette)
    noise = Image.effect_noise((W, H), 20).convert("L")
    grain = Image.merge("RGB", (noise, noise, noise))
    img = Image.blend(img, grain, 0.045)

    img.save(OUT / "damage-photo-1.png", optimize=True)


def damage_photo_two():
    W, H = 1200, 900
    img = sky_and_road(W, H, horizon=0.5)
    d = ImageDraw.Draw(img)

    # Closer framing: one corner of the car fills the shot.
    d.rounded_rectangle([40, 210, 1160, 860], radius=60, fill=(224, 229, 231))
    d.rounded_rectangle([40, 210, 1160, 330], radius=40, fill=(208, 214, 216))
    # Rear window
    d.rounded_rectangle([170, 250, 1030, 470], radius=30, fill=(34, 40, 46))
    d.rounded_rectangle([200, 270, 1000, 440], radius=22, fill=(52, 62, 72))
    # Tail lamp
    d.rounded_rectangle([70, 500, 360, 650], radius=26, fill=(148, 30, 30))
    d.rounded_rectangle([95, 525, 335, 625], radius=18, fill=(186, 44, 44))
    # Crack
    d.line([(110, 520), (210, 600), (170, 650)], fill=(246, 246, 236), width=4)
    d.line([(210, 600), (330, 540)], fill=(246, 246, 236), width=3)
    d.line([(210, 600), (250, 640)], fill=(246, 246, 236), width=2)
    # Bumper scuff
    d.rounded_rectangle([40, 650, 1160, 860], radius=40, fill=(198, 204, 206))
    scuff = [(520, 700), (700, 675), (820, 710), (800, 810), (600, 830), (500, 780)]
    d.polygon(scuff, fill=(168, 172, 174))
    for i in range(12):
        d.line([(520 + i * 24, 706 + (i % 3) * 9), (560 + i * 24, 800 - (i % 4) * 8)],
               fill=(130, 134, 136), width=2)
    # Number plate partly visible
    d.rounded_rectangle([430, 560, 740, 630], radius=6, fill=(248, 248, 240), outline=(60, 64, 68), width=2)
    text(d, (585, 595), "KA 01 AB 1234", 26, "monob", (40, 46, 52), "mm")

    d.rounded_rectangle([28, 28, 250, 74], radius=10, fill=(0, 0, 0))
    text(d, (44, 38), "SAMPLE PHOTO", 20, "semibold", (255, 255, 255))
    text(d, (W - 36, H - 58), "12/01/2026  14:33", 22, "semibold", (255, 255, 255), "ra")
    text(d, (W - 36, H - 28), "Hebbal, Bengaluru  ·  2x", 16, "regular", (230, 230, 230), "ra")

    vignette = Image.new("L", (W, H), 0)
    vd = ImageDraw.Draw(vignette)
    vd.ellipse([-W * 0.3, -H * 0.3, W * 1.3, H * 1.3], fill=255)
    vignette = vignette.filter(ImageFilter.GaussianBlur(110))
    black = Image.new("RGB", (W, H), (12, 14, 16))
    img = Image.composite(img, black, vignette)
    noise = Image.effect_noise((W, H), 20).convert("L")
    grain = Image.merge("RGB", (noise, noise, noise))
    img = Image.blend(img, grain, 0.045)

    img.save(OUT / "damage-photo-2.png", optimize=True)


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    registration_certificate()
    driving_licence()
    repair_estimate()
    damage_photo_one()
    damage_photo_two()
    for path in sorted(OUT.glob("*.png")):
        print(f"{path.name:<32} {path.stat().st_size / 1024:6.1f} KB")
