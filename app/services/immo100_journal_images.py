"""
Lot 142 — les 2 images carrées (1 080 px) de chaque article, pour les publications de Naomy sur Instagram et Facebook.
Image 1 : le titre et, pour les prix, le graphique des quartiers. Image 2 : le chiffre clé ou les 3 points à retenir.
Dessinées par le serveur (aucune photo prise sur le web), aux couleurs d'Immo100.
"""
import io

from PIL import Image, ImageDraw

from app.services.immo100_journal import KINDS, fmt_int, fmt_m2
from app.services.photo_studio import _font

SIZE = 1080
PINE, PINE_2, LEAF, MINT, SOFT, WHITE = "#0A4F45", "#0F6357", "#2FD16B", "#9FD9B8", "#1C7A6C", "#FFFFFF"
PAD = 84


def _wrap(draw, text: str, font, width: int, max_lines: int) -> list[str]:
    words, lines, line = (text or "").split(), [], ""
    for word in words:
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) <= width:
            line = trial
        else:
            if line:
                lines.append(line)
            line = word
    if line:
        lines.append(line)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip(" ,.;:") + "…"
    return lines


def _frame(article, site: str):
    image = Image.new("RGB", (SIZE, SIZE), PINE)
    draw = ImageDraw.Draw(image)
    # repère du logo : maison stylisée
    draw.rounded_rectangle((PAD, PAD, PAD + 64, PAD + 64), radius=18, fill=PINE_2)
    draw.line([(PAD + 14, PAD + 34), (PAD + 32, PAD + 18), (PAD + 50, PAD + 34)], fill=LEAF, width=6, joint="curve")
    draw.line([(PAD + 20, PAD + 30), (PAD + 20, PAD + 50), (PAD + 44, PAD + 50), (PAD + 44, PAD + 30)], fill=LEAF, width=6)
    draw.text((PAD + 84, PAD + 10), "Immo100", font=_font(40, bold=True), fill=WHITE)
    label = KINDS[article.kind]
    f = _font(28, bold=True)
    draw.text((SIZE - PAD - draw.textlength(label, font=f), PAD + 18), label, font=f, fill=MINT)
    draw.text((PAD, SIZE - PAD - 30), f"Le journal sur {site}", font=_font(26), fill=MINT)
    return image, draw


def _bars(draw, zones: list[dict], top: int, bottom: int) -> None:
    rows = sorted([z for z in zones if z.get("apt")], key=lambda z: -z["apt"]["median"])[:9]
    if not rows:
        return
    step = min(62, (bottom - top) // len(rows))
    high = rows[0]["apt"]["median"]
    label_font, value_font = _font(28, bold=True), _font(28)
    bar_left, bar_right = PAD + 190, SIZE - PAD - 230
    for i, z in enumerate(rows):
        y = top + i * step
        name = z["label"].replace("Lyon ", "").replace("Rennes ", "")
        draw.text((PAD, y), name, font=label_font, fill=WHITE)
        width = int((bar_right - bar_left) * z["apt"]["median"] / high)
        draw.rounded_rectangle((bar_left, y + 6, bar_left + max(width, 12), y + 30), radius=6, fill=LEAF if i == 0 else SOFT)
        value = fmt_m2(z["apt"]["median"])
        draw.text((SIZE - PAD - draw.textlength(value, font=value_font), y), value, font=value_font, fill=WHITE)


def render(article, n: int, site: str) -> bytes:
    image, draw = _frame(article, site)
    facts = article.facts or {}
    if n == 1:
        font = _font(66, bold=True)
        lines = _wrap(draw, article.title, font, SIZE - 2 * PAD, 4 if article.kind == "PRIX" else 6)
        y = 250
        for line in lines:
            draw.text((PAD, y), line, font=font, fill=WHITE)
            y += 80
        if article.kind == "PRIX" and facts.get("zones"):
            _bars(draw, facts["zones"], max(y + 50, 600), SIZE - PAD - 70)
        elif article.summary:
            for line in _wrap(draw, article.summary, _font(36), SIZE - 2 * PAD, 4):
                y += 10
                draw.text((PAD, y + 40), line, font=_font(36), fill=MINT)
                y += 44
    else:
        block = (facts.get("zone") or facts.get("all") or {}) if article.kind != "GUIDE" else {}
        apt = block.get("apt")
        if apt:
            where = (facts.get("zone") or {}).get("label") or facts.get("city_label", "")
            draw.text((PAD, 250), "Le chiffre", font=_font(38, bold=True), fill=MINT)
            draw.text((PAD, 310), fmt_m2(apt["median"]), font=_font(120, bold=True), fill=LEAF)
            caption = f"Prix médian des appartements vendus à {where}, {facts['period']['label']} ({fmt_int(apt['count'])} ventes)."
            y = 470
            for line in _wrap(draw, caption, _font(36), SIZE - 2 * PAD, 3):
                draw.text((PAD, y), line, font=_font(36), fill=WHITE)
                y += 48
            draw.text((PAD, y + 20), "Source : DVF. Ce n'est pas une estimation.", font=_font(26), fill=MINT)
            y += 110
        else:
            draw.text((PAD, 250), "À retenir", font=_font(64, bold=True), fill=WHITE)
            y = 380
        for point in (article.key_points or [])[:3]:
            lines = _wrap(draw, point, _font(34), SIZE - 2 * PAD - 50, 3)
            if y + 46 * len(lines) > SIZE - PAD - 80:
                break
            draw.ellipse((PAD, y + 10, PAD + 20, y + 30), fill=LEAF)
            for line in lines:
                draw.text((PAD + 50, y), line, font=_font(34), fill=WHITE)
                y += 46
            y += 24
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()
