import http.client
import io
import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from pypdf import PdfReader

REMOTE_HTML_LIMIT = 8 * 1024 * 1024
UPLOAD_MIB = 50
UPLOAD_LIMIT = UPLOAD_MIB * 1024 * 1024

PDF_PAGE_LIMIT = 600
PDF_TEXT_LIMIT = 1_500_000
TEXT_LIMIT = 600_000


def html_text(data):
    soup = BeautifulSoup(data, "html.parser")
    for tag in soup(["script", "style", "template", "noscript", "nav", "footer"]):
        tag.decompose()
    content = soup.find("main") or soup.body or soup
    return content.get_text(" ", strip=True)


def pdf_text(data):
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        raise ValueError("PDF is encrypted. Upload an unencrypted copy.")
    if len(reader.pages) > PDF_PAGE_LIMIT:
        raise ValueError(f"PDF exceeds {PDF_PAGE_LIMIT} pages. Upload it in smaller sections.")

    with io.StringIO() as output:
        for index, page in enumerate(reader.pages):
            text = (page.extract_text() or "").replace("\x00", "")
            separator = "\n\n" if index else ""
            if output.tell() + len(separator) + len(text) > PDF_TEXT_LIMIT:
                raise ValueError(f"PDF text exceeds {PDF_TEXT_LIMIT:,} characters. Upload it in smaller sections.")
            output.write(separator)
            output.write(text)
        return output.getvalue()


def extract(data, kind):
    if kind == "html":
        body = html_text(data)
    elif kind == "pdf":
        body = pdf_text(data)
    else:
        body = data.decode("utf-8-sig")
    body = body.replace("\x00", "").strip()
    if len(body) < 20:
        raise ValueError("No readable material. Scanned PDFs require OCR before import.")
    if kind != "pdf" and len(body) > TEXT_LIMIT:
        raise ValueError("Extracted text exceeds the import limit")
    return body


def public_html(url):
    for _ in range(4):
        parsed = urlsplit(url)
        if (len(url) > 2048 or any(ord(char) < 33 for char in url)
                or parsed.scheme not in {"http", "https"} or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or parsed.port not in {None, 80 if parsed.scheme == "http" else 443}):
            raise ValueError("Use a public HTTP or HTTPS URL with its default port")
        host = parsed.hostname.encode("idna").decode("ascii")
        port = 443 if parsed.scheme == "https" else 80
        addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        if not addresses or any(
            not ipaddress.ip_address(record[4][0]).is_global
            or ipaddress.ip_address(record[4][0]).is_multicast
            or getattr(ipaddress.ip_address(record[4][0]), "ipv4_mapped", None) is not None
            for record in addresses
        ):
            raise ValueError("Only public destinations are permitted")
        cls = http.client.HTTPSConnection if port == 443 else http.client.HTTPConnection
        conn = cls(host, port, timeout=8)
        ip = addresses[0][4][0]
        conn._create_connection = lambda _address, timeout, source_address: socket.create_connection(
            (ip, port), timeout, source_address
        )
        try:
            target = parsed.path or "/"
            if parsed.query:
                target += "?" + parsed.query
            conn.request("GET", target, headers={"User-Agent": "AIuto syllabus importer/1"})
            response = conn.getresponse()
            if response.status in {301, 302, 303, 307, 308}:
                location = response.getheader("Location")
                if not location:
                    raise ValueError("Redirect has no destination")
                url = urljoin(url, location)
                continue
            if response.status != 200 or "text/html" not in response.getheader("Content-Type", "").lower():
                raise ValueError("The URL did not return public HTML")
            data = response.read(REMOTE_HTML_LIMIT + 1)
            if len(data) > REMOTE_HTML_LIMIT:
                raise ValueError("HTML exceeds the upload limit")
            return data, url
        finally:
            conn.close()
    raise ValueError("Too many redirects")
