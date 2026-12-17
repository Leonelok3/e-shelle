"""Extract plain text in a bounded child process. No files are retained."""
import io
import sys
import zipfile


def extract(data, kind):
    stream = io.BytesIO(data)
    if kind == "pdf" and data.startswith(b"%PDF-"):
        from pypdf import PdfReader

        reader = PdfReader(stream)
        if reader.is_encrypted or len(reader.pages) > 40:
            raise ValueError
        return "\n\n".join(page.extract_text() for page in reader.pages)
    if kind == "docx" and data.startswith(b"PK"):
        from lxml import etree

        with zipfile.ZipFile(stream) as archive:
            entries = archive.infolist()
            if (len(entries) > 1500 or sum(e.file_size for e in entries) > 40 * 1024**2
                    or len(set(archive.namelist())) != len(entries)
                    or any(e.flag_bits & 1 or e.filename.lower().endswith("vbaproject.bin") for e in entries)):
                raise ValueError
            info = archive.getinfo("word/document.xml")
            if info.file_size > 8 * 1024 * 1024 or len(archive.infolist()) > 1500:
                raise ValueError
            parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
            tree = etree.fromstring(archive.read(info), parser)
            if tree.getroottree().docinfo.doctype:
                raise ValueError
            ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
            return "\n".join("".join(t.text or "" for t in p.iter(ns + "t")) for p in tree.iter(ns + "p"))
    raise ValueError


if __name__ == "__main__":
    if sys.platform == "linux":
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (6, 6))
        resource.setrlimit(resource.RLIMIT_AS, (384 * 1024**2, 384 * 1024**2))
    try:
        text = extract(sys.stdin.buffer.read(5 * 1024**2 + 1), sys.argv[1]).strip()
        if not text or len(text) > 80000 or "\x00" in text:
            raise ValueError
        sys.stdout.buffer.write(text.encode("utf-8"))
    except Exception:
        sys.exit(1)
