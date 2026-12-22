"""Одноразовый процесс чтения без доступа к настройкам Django."""

import csv
import io
import json
import sys
from pathlib import Path
from zipfile import ZipFile

from defusedxml.ElementTree import fromstring


class Invalid(ValueError):
    pass


def clean(value):
    if value is None:
        return ""
    text = " ".join(str(value).split())
    if "\0" in text or len(text) > 1200:
        raise Invalid("Слишком длинная строка или двоичные данные. Разделите документ.")
    return text


def table(rows, *, sparse=False):
    header = None
    for i, row in enumerate(rows):
        if i >= 1001 or len(row) > 30:
            raise Invalid("В таблице допускается до 1000 строк данных и 30 столбцов.")
        cells = [clean(c) for c in row]
        if not any(cells):
            continue
        if header is None:
            header = cells
            continue
        if sparse and len(cells) < len(header):
            cells.extend([""] * (len(header) - len(cells)))
        if len(cells) != len(header):
            raise Invalid("Проверьте число столбцов и разделитель в таблице.")
        yield " | ".join(
            f"{label or n}: {value}"
            for n, (label, value) in enumerate(zip(header, cells), 1)
            if value
        )


def word(archive):
    root = fromstring(archive.read("word/document.xml"))

    def text(node):
        return "".join(n.text or "" for n in node.findall(".//{*}t"))

    for node in root.find("{*}body"):
        if node.tag.endswith("}p"):
            yield text(node)
        elif node.tag.endswith("}tbl"):
            for row in node.findall("{*}tr"):
                yield " | ".join(text(c) for c in row.findall("{*}tc"))


def sheet_rows(sheet):
    sheet.reset_dimensions()
    for row in sheet.iter_rows():
        if any(c.data_type in ("f", "e") for c in row):
            raise Invalid(
                "В прайсе есть формулы или ошибки. Сохраните таблицу со значениями."
            )
        yield [c.value for c in row]


def sections(data, ext):
    stream = io.BytesIO(data)
    if ext == ".pdf":
        from pypdf import PdfReader

        if not data.startswith(b"%PDF-"):
            raise Invalid("Проверьте формат PDF.")
        doc = PdfReader(stream)
        if doc.is_encrypted or len(doc.pages) > 40:
            raise Invalid("Нужен PDF без пароля, до 40 страниц.")
        for i, page in enumerate(doc.pages, 1):
            content = page.extract_text(extraction_mode="layout")
            if not content.strip():
                raise Invalid(
                    f"На странице {i} нет текста. Распознайте скан или удалите пустую страницу."
                )
            yield f"стр. {i}", content.splitlines()
        return
    if ext == ".csv":
        try:
            raw = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raw = data.decode("cp1251")
        header = raw.splitlines()[0]
        sep = max(";,\t", key=header.count)
        if not header.count(sep):
            raise Invalid("Нужен CSV с заголовками и разделителем в первой строке.")
        yield "CSV", table(csv.reader(io.StringIO(raw), delimiter=sep, strict=True))
        return
    with ZipFile(stream) as archive:
        entries = archive.infolist()
        if (
            len(entries) > 500
            or sum(e.file_size for e in entries) > 20 * 1024**2
            or any(
                e.flag_bits & 1 or e.filename.lower().endswith("vbaproject.bin")
                for e in entries
            )
        ):
            raise Invalid("Архив слишком большой, зашифрован или содержит макросы.")
        if ext == ".docx":
            yield "Word", word(archive)
        elif ext == ".xlsx":
            from openpyxl import load_workbook

            for name in archive.namelist():
                if name.startswith("xl/worksheets/") and name.endswith(".xml"):
                    sheet_xml = fromstring(archive.read(name))
                    if any(
                        node.get("hidden", "0").lower() in {"1", "true"}
                        or node.get("ht") == "0"
                        or node.get("width") == "0"
                        for node in sheet_xml.iter()
                    ):
                        raise Invalid(
                            "Удалите скрытые строки и столбцы перед загрузкой прайса."
                        )

            book = load_workbook(stream, read_only=True, keep_links=False)
            try:
                if len(book.worksheets) > 10:
                    raise Invalid("В прайсе допускается до 10 листов.")
                for sheet in book:
                    if sheet.sheet_state == "visible":
                        yield sheet.title, table(sheet_rows(sheet), sparse=True)
            finally:
                book.close()


def read(data, name):
    path = Path(name)
    result = []
    for section, lines in sections(data, path.suffix.lower()):
        part = ""

        def emit(text):
            if len(result) >= 60:
                raise Invalid("Файл даёт больше 60 фрагментов. Разделите его на части.")
            result.append(
                dict(
                    title=f"{path.stem[:55]} · {section[:31]} · {len(result) + 1}",
                    text=text,
                )
            )

        for line in lines:
            value = clean(line)
            if not value:
                continue
            if len(part) + len(value) + 1 > 1200 and part:
                emit(part)
                part = ""
            part = (part + "\n" + value).strip()
        if part:
            emit(part)
    if not result:
        raise Invalid("Нет текста или строк данных под заголовками таблицы.")
    return result


if __name__ == "__main__":
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (6, 6))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024**2,) * 2)
    try:
        response = {"items": read(sys.stdin.buffer.read(), sys.argv[1])}
    except Invalid as exc:
        response = {"error": str(exc)}
    except Exception:
        response = {
            "error": "Не удалось прочитать документ. Проверьте формат и целостность файла."
        }
    print(json.dumps(response))
