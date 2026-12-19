import re
from datetime import datetime
from io import BytesIO
from urllib.parse import unquote, urljoin, urlsplit
from xml.etree import ElementTree
from zipfile import ZipFile

import httpx
from bs4 import BeautifulSoup

from sbt_bot.db.repositories import ParsedSessionDTO
from sbt_bot.parser.bsac_pdf import normalize_group_name

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_EVENT = re.compile(
    r"(\d{2}\.\d{2}\.\d{4})\s*(?:г\.?\s*)?(\d{1,2}[:.]\d{2})\s*,?\s*"
    r"(экзамен|консультация|зач[её]т)?\s*[,.:–-]?\s*(.*?)"
    r"(?=\d{2}\.\d{2}\.\d{4}|$)",
    re.I,
)


def _cells(row: ElementTree.Element) -> list[str]:
    cells = []
    for cell in row.findall(f"{_W}tc"):
        paragraphs = [
            "".join(node.text or "" for node in paragraph.iter(f"{_W}t"))
            for paragraph in cell.iter(f"{_W}p")
        ]
        value = " ".join(" ".join(paragraphs).split())
        span = cell.find(f"{_W}tcPr/{_W}gridSpan")
        width = int(span.get(f"{_W}val", "1")) if span is not None else 1
        cells.extend([value] * width)
    return cells


def parse_session_docx_bytes(data: bytes) -> list[ParsedSessionDTO]:
    with ZipFile(BytesIO(data)) as archive:
        root = ElementTree.fromstring(archive.read("word/document.xml"))
    entries = []
    for table in root.iter(f"{_W}tbl"):
        rows = iter(table.findall(f"{_W}tr"))
        header = next(rows, None)
        if header is None:
            continue
        groups = [normalize_group_name(cell) for cell in _cells(header)]
        for row in rows:
            for group, value in zip(groups, _cells(row), strict=False):
                if not group:
                    continue
                for date, time, kind, details in _EVENT.findall(value):
                    try:
                        dt = datetime.strptime(f"{date} {time.replace('.', ':')}", "%d.%m.%Y %H:%M")
                    except ValueError:
                        continue
                    room = re.search(r"\bауд\.?\s*([^,]+)", details, re.I)
                    if room:
                        details = details[:room.start()]
                    subject, _, teacher = details.strip(" ,").partition(",")
                    if subject.strip():
                        entries.append(
                            ParsedSessionDTO(
                                group_name=group,
                                event_date=date,
                                event_time=dt.strftime("%H:%M"),
                                kind=(kind or "Зачёт").capitalize().replace("Зачет", "Зачёт"),
                                subject=subject.strip(),
                                teacher=teacher.strip() or None,
                                auditorium=room[1].strip() if room else None,
                            )
                        )
    return list(dict.fromkeys(entries))


class BsacSessionSource:
    async def fetch_entries(self) -> list[ParsedSessionDTO]:
        async with httpx.AsyncClient(follow_redirects=True, timeout=30) as client:
            page = await client.get("http://bsac.by/students")
            page.raise_for_status()
            links = set()
            for anchor in BeautifulSoup(page.content, "html.parser").select("a[href]"):
                url = urljoin(str(page.url), str(anchor["href"]))
                path = unquote(urlsplit(url).path).lower()
                label = re.sub(r"[\W_]", "", path + anchor.get_text().lower())
                if path.endswith(".docx") and any(
                    term in label for term in (
                        "ekzamenacionnayasessiya", "zachetnayanedelya",
                        "экзаменационнаясессия", "зачетнаянеделя", "зачётнаянеделя",
                    )
                ):
                    links.add(url)
            entries = []
            for url in sorted(links):
                response = await client.get(url)
                response.raise_for_status()
                parsed = parse_session_docx_bytes(response.content)
                if not parsed:
                    raise ValueError(f"No session entries in {url}")
                entries.extend(parsed)
            return list(dict.fromkeys(entries))
