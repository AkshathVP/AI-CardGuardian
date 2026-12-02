import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict
import pymupdf
from app.core.config import get_settings

settings = get_settings()


class DocumentParserService:
    """Extracts text and structured purchase metadata from uploaded receipts/invoices."""

    def save_and_parse(self, filename: str, file_bytes: bytes) -> Dict[str, Any]:
        ext = os.path.splitext(filename)[1].lower() or ".bin"
        stored_name = f"{uuid.uuid4().hex}{ext}"
        stored_path = os.path.join(settings.UPLOAD_DIR, stored_name)

        with open(stored_path, "wb") as f:
            f.write(file_bytes)

        extracted_text = ""
        if ext == ".pdf":
            doc = pymupdf.open(stream=file_bytes, filetype="pdf")
            extracted_text = "\n".join(page.get_text("text") for page in doc).strip()
            doc.close()
        elif ext in {".txt", ".md", ".csv", ".json"}:
            extracted_text = file_bytes.decode("utf-8", errors="ignore").strip()

        parsed_fields = self._extract_structured_fields(extracted_text)

        return {
            "document_id": uuid.uuid4().hex[:12],
            "original_filename": filename,
            "stored_path": stored_path,
            "file_type": ext,
            "uploaded_at": datetime.now(timezone.utc).isoformat(),
            "ocr_status": "PARSED" if extracted_text else "STORED_IMAGE_BINARY",
            "extracted_text_preview": extracted_text[:600],
            "extracted_fields": parsed_fields,
        }

    def _extract_structured_fields(self, text: str) -> Dict[str, Any]:
        if not text:
            return {}

        amount_match = re.search(
            r"(?:total|amount|grand total|paid)[^\d$]*\$?\s*(\d+(?:,\d{3})*(?:\.\d{2})?)",
            text,
            re.IGNORECASE,
        )
        date_match = re.search(
            r"\b(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4})\b",
            text,
        )
        serial_match = re.search(
            r"(?:serial|s/n|sku|model)[\s:#-]*([A-Z0-9-]{5,25})",
            text,
            re.IGNORECASE,
        )
        warranty_match = re.search(
            r"(\d+)\s*(?:year|yr|month|day)s?\s*(?:limited\s*)?warranty",
            text,
            re.IGNORECASE,
        )

        return {
            "detected_total": float(amount_match.group(1).replace(",", "")) if amount_match else None,
            "detected_date": date_match.group(1) if date_match else None,
            "detected_serial_or_model": serial_match.group(1) if serial_match else None,
            "detected_warranty_term": warranty_match.group(0) if warranty_match else None,
        }


document_parser_service = DocumentParserService()
