"""One local job, input from the parent pipe only. Never accept a user-supplied path."""
import io
import json
import re
import sys
from zipfile import ZipFile


def extracted(data, suffix):
    source = io.BytesIO(data)
    if suffix in ("docx", "xlsx", "pptx"):
        # ShyPie's functions accept file objects via python-docx/openpyxl/python-pptx.
        from importlib.util import module_from_spec, spec_from_file_location
        with ZipFile(source) as archive:
            entries = archive.infolist()
            if len(entries) > 3000 or sum(e.file_size for e in entries) > 48 * 1024**2:
                raise ValueError()
        source.seek(0)
        spec = spec_from_file_location("office_text", sys.argv[1])
        mod = module_from_spec(spec)
        spec.loader.exec_module(mod)
        text = getattr(mod, "extract_" + suffix)(source)
        return text, False
    if suffix == "pdf":
        from pypdf import PdfReader
        reader = PdfReader(source)
        if reader.is_encrypted or len(reader.pages) > 150:
            raise ValueError()
        parts = [page.extract_text() or "" for page in reader.pages]
        return "\n".join(parts), any(not s.strip() for s in parts)
    if suffix not in ("txt","md","csv","tsv","log","json","jsonl","yaml","yml","xml","html","ini","rst",""):
        raise ValueError()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16"), False
    if b"\0" in data:
        raise ValueError()
    try:
        return data.decode("utf-8-sig"), False
    except UnicodeDecodeError:
        return data.decode("gb18030"), False


def inspect(meta, stream):
    rules = meta["rules"]
    checks = []
    partial = False
    for word in rules["keywords"]:
        if isinstance(word, str) and word.strip():
            checks.append((word, re.compile(re.escape(word), re.I)))
    for spec in rules["patterns"]:
        try:
            expr = re.compile(spec["pattern"], re.I)
            if not spec["label"] or expr.search(""):
                raise ValueError()
            checks.append((spec["label"], expr))
        except (KeyError, TypeError, ValueError, re.error):
            partial = True
    copy = False
    if "lines" in meta:
        lines = ((line["number"], line["text"]) for line in meta["lines"])
    else:
        data = stream.read()
        suffix = meta["suffix"]
        text, incomplete = extracted(data, suffix)
        partial |= incomplete or not text.strip()
        copy = (suffix in ("txt", "md", "csv", "tsv", "log")
                and text.encode("utf8") == data.removeprefix(b"\xef\xbb\xbf"))
        if len(text) > 2_000_000:
            text, partial = text[:2_000_000], True
        lines = enumerate(text.split("\n"), 1)
    hits, spans = {}, []
    count = 0
    for number, text in lines:
        for label, expr in checks:
            for match in expr.finditer(text):
                if match.start() == match.end():
                    continue
                count += 1
                item = hits.setdefault(label, dict(label=label, lines=[], count=0))
                item["count"] += 1
                if len(item["lines"]) < 5 and number not in item["lines"]:
                    item["lines"].append(number)
                if copy and count <= 1000:
                    spans.append([number, match.start(), match.end()])
    result = dict(hits=list(hits.values()), partial=partial)
    if copy and count and count <= 1000 and not partial:
        result["spans"] = spans
    return result


if __name__ == "__main__":
    try:
        src = sys.stdin.buffer
        report = inspect(json.loads(src.readline()), src)
    except Exception:
        report = {"hits": [], "partial": True}
    print(json.dumps(report, ensure_ascii=True))
