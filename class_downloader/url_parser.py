"""Parse Adobe Connect session URLs into downloadable ZIP URLs."""

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, quote, urlencode, urlparse


@dataclass
class ParsedSessionURL:
    original_url: str
    protocol: str
    domain: str
    session_id: str
    file_name: str
    zip_url: str
    has_session_param: bool


def sanitize_filename(name: str, fallback: str = "session") -> str:
    """Make a safe cross-platform filename while keeping Persian/Unicode letters."""
    cleaned = name.strip()
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", cleaned)
    cleaned = re.sub(r"\s+", "_", cleaned).strip("._")
    return cleaned or fallback


def parse_adobe_connect_url(raw_url: str, custom_name: str = "") -> ParsedSessionURL:
    """
    Convert an Adobe Connect recording URL into its downloadable ZIP URL.

    Examples:
        https://my-uni.com/p1a2b3c4d5/
        -> https://my-uni.com/p1a2b3c4d5/output/session.zip?download=zip

        https://my-uni.com/p1a2b3c4d5/?session=breez12345
        -> https://my-uni.com/p1a2b3c4d5/output/session.zip?download=zip&session=breez12345
    """
    url_text = raw_url.strip()
    if not url_text:
        raise ValueError("لطفاً آدرس جلسه را وارد کنید.")

    if not re.match(r"^https?://", url_text, re.IGNORECASE):
        url_text = "https://" + url_text

    parsed = urlparse(url_text)
    if not parsed.netloc:
        raise ValueError("فرمت آدرس وارد شده معتبر نیست.")

    path_parts = [p for p in parsed.path.split("/") if p]
    if not path_parts:
        raise ValueError("شناسه جلسه (Session ID) در آدرس پیدا نشد.")

    session_id = path_parts[0]
    safe_name = sanitize_filename(custom_name, fallback=session_id)

    # Preserve query params such as ?session=... or ?pbMode=... if present
    query_params = parse_qs(parsed.query, keep_blank_values=False)
    out_params = {"download": "zip"}
    has_session_param = False

    if "session" in query_params and query_params["session"]:
        out_params["session"] = query_params["session"][0]
        has_session_param = True

    # If the user already pasted a direct /output/*.zip link, keep it tidy
    if len(path_parts) >= 3 and path_parts[1].lower() == "output" and path_parts[2].lower().endswith(".zip"):
        zip_path = f"/{session_id}/output/{path_parts[2]}"
    else:
        zip_path = f"/{session_id}/output/{safe_name}.zip"

    encoded_zip_path = quote(zip_path, safe="/")
    zip_url = f"{parsed.scheme}://{parsed.netloc}{encoded_zip_path}?{urlencode(out_params)}"

    return ParsedSessionURL(
        original_url=raw_url.strip(),
        protocol=parsed.scheme,
        domain=parsed.netloc,
        session_id=session_id,
        file_name=safe_name,
        zip_url=zip_url,
        has_session_param=has_session_param,
    )
