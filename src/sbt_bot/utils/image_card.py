from collections.abc import Sequence
from contextlib import suppress
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

from sbt_bot.db.models import ScheduleEntry
from sbt_bot.utils.week import DAYS_OF_WEEK, LESSON_TIMES


def _font(size: int, *, bold: bool = False):
    for path in (
        f"/usr/share/fonts/truetype/dejavu/DejaVuSans{'-Bold' if bold else ''}.ttf",
        f"/System/Library/Fonts/Supplemental/Arial{' Bold' if bold else ''}.ttf",
        "DejaVuSans.ttf",
        "arial.ttf",
    ):
        with suppress(OSError):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size=size)


def _wrap(text: str, font: ImageFont.FreeTypeFont) -> list[str]:
    lines = []
    line = ""
    for word in text.split():
        candidate = f"{line} {word}" if line else word
        if font.getlength(candidate) <= 510:
            line = candidate
            continue
        if line:
            lines.append(line)
            line = ""
        if font.getlength(word) <= 510:
            line = word
            continue
        # Split unbroken labels that cannot fit on a line by themselves.
        for char in word:
            if font.getlength(line + char) > 510:
                lines.append(line)
                line = ""
            line += char
    if line:
        lines.append(line)
    return lines


def render_week_png(
    entries: Sequence[ScheduleEntry], *, group_name: str, week_number: int
) -> bytes:
    title = _font(36, bold=True)
    heading = _font(26, bold=True)
    subject = _font(22, bold=True)
    detail = _font(19)
    white, muted, accent = "#F4F7FF", "#B1C3DA", "#62E3CF"

    # Measure each day before sizing the two cards in each row.
    days = []
    for index, name in enumerate(DAYS_OF_WEEK):
        lines = [(22, name, heading, white)]
        y = 70
        lessons = [entry for entry in entries if entry.day_of_week == index]
        if not lessons:
            lines.append((y, "Пар нет", detail, muted))
            y += 38
        for lesson in sorted(lessons, key=lambda item: item.lesson_number):
            time = lesson.time_range or LESSON_TIMES.get(lesson.lesson_number, "")
            subgroup = f"{lesson.subgroup} п/г" if lesson.subgroup else ""
            info = "  ·  ".join(filter(None, (time, lesson.lesson_type, subgroup)))
            location = "  ·  ".join(filter(None, (lesson.auditorium, lesson.teacher)))
            for text, font, color, step in (
                (info, detail, accent, 27),
                (lesson.subject, subject, white, 29),
                (location, detail, muted, 26),
            ):
                for line in _wrap(text, font):
                    lines.append((y, line, font, color))
                    y += step
            y += 18
        days.append((y + 6, lines))

    heights = [max(days[i][0], days[i + 1][0]) for i in range(0, 6, 2)]
    image = Image.new("RGB", (1200, 180 + sum(heights)), "#0B1220")
    draw = ImageDraw.Draw(image)
    draw.text((34, 34), group_name, font=title, fill=white)
    draw.text((1166, 40), f"{week_number} неделя", font=heading, fill=accent, anchor="ra")
    top = 108
    for row, height in enumerate(heights):
        for column, left in enumerate((32, 612)):
            draw.rounded_rectangle(
                (left, top, left + 556, top + height), radius=22, fill="#19263B"
            )
            for offset, text, font, color in days[2 * row + column][1]:
                draw.text((left + 23, top + offset), text, font=font, fill=color, anchor="lt")
        top += height + 24
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()
