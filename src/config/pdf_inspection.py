"""Defaults for the Docling PDF preview command."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PdfInspectionConfig(BaseModel):
    model_config = ConfigDict(validate_default=True, extra="forbid")

    pages: int = Field(default=10, ge=1)
    ocr_enabled: bool = False
    tesseract_cmd: str = Field(
        default=r"C:\Program Files\Tesseract-OCR\tesseract.exe", min_length=1
    )
    ocr_languages: tuple[str, ...] = Field(default=("fra", "ara"), min_length=1)
    ocr_mode: Literal["full_page", "layout_regions", "pdf_aware_layout_regions", "default"] = (
        "full_page"
    )
    extract_tables: bool = True
