"""Read the text of your resume.

Two ways to provide it (see SETUP_GUIDE.md, step 2):
  1. a file in the resume/ folder: resume.pdf, resume.docx, resume.txt or resume.md
  2. the RESUME_TEXT GitHub secret (plain text), if you prefer not to commit a file

Only text is extracted; nothing is uploaded anywhere. PDF reading needs the
small 'pypdf' package (installed by the workflow); Word files need nothing extra.
"""
import os
import re
import zipfile
from pathlib import Path

RESUME_DIR = Path(os.getenv("RESUME_DIR", "resume"))
SUPPORTED = (".pdf", ".docx", ".txt", ".md")
MAX_FILE_BYTES = 5_000_000
MAX_TEXT_CHARS = 100_000


class ResumeError(ValueError):
    pass


def find_resume(folder=None):
    folder = Path(folder or RESUME_DIR)
    if not folder.is_dir():
        return None
    files = sorted(p for p in folder.iterdir()
                   if p.is_file() and p.suffix.lower() in SUPPORTED and p.name.lower() != "readme.md")
    if len(files) > 1:
        raise ResumeError("More than one resume in resume/: " + ", ".join(p.name for p in files)
                          + ". Keep only the one you want to use.")
    return files[0] if files else None


def _pdf_text(path):
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ResumeError("Reading a PDF needs pypdf: pip install pypdf") from exc
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            raise ResumeError("The PDF is password-protected. Save it without a password, or use a .docx/.txt file.")
        return "\n".join(page.extract_text() or "" for page in reader.pages[:10])
    except ResumeError:
        raise
    except Exception as exc:
        raise ResumeError(f"Could not read the PDF ({type(exc).__name__}). Try saving it again, or use .docx/.txt.") from exc


def _docx_text(path):
    try:
        with zipfile.ZipFile(path) as archive:
            xml = archive.read("word/document.xml").decode("utf-8", errors="ignore")
    except (zipfile.BadZipFile, KeyError) as exc:
        raise ResumeError("The .docx file could not be opened. Save it again from Word or Google Docs.") from exc
    xml = re.sub(r"</w:p>|<w:br/>|<w:tab/>", "\n", xml)
    text = re.sub(r"<[^>]+>", "", xml)
    for entity, char in (("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&apos;", "'")):
        text = text.replace(entity, char)
    return text


def read_file(path):
    path = Path(path)
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ResumeError(f"{path.name} is larger than 5 MB. Use a smaller file.")
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        text = _pdf_text(path)
    elif suffix == ".docx":
        text = _docx_text(path)
    else:
        text = path.read_text(encoding="utf-8", errors="ignore")
    return text[:MAX_TEXT_CHARS]


def read_resume(folder=None):
    """Return (text, source_label). Raises ResumeError with a clear instruction."""
    secret = os.getenv("RESUME_TEXT", "").strip()
    if secret:
        return secret[:MAX_TEXT_CHARS], "RESUME_TEXT secret"
    path = find_resume(folder)
    if path is None:
        raise ResumeError("No resume found. Put resume.pdf, resume.docx or resume.txt in the resume/ folder, "
                          "or add your resume text as the RESUME_TEXT secret.")
    text = read_file(path)
    if len(re.sub(r"\s+", "", text)) < 200:
        raise ResumeError(f"Very little text could be read from {path.name}. If it is a scanned image, "
                          "upload a text-based PDF, a .docx or a .txt version instead.")
    return text, f"resume/{path.name}"
