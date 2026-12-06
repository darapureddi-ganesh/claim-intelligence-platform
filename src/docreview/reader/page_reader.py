"""Reads one page in two passes (SPEC 8): classify + transcribe, then extract with the transcript.

The model only reads. Its output is validated as data; nothing it says is acted on.
Nothing here logs page text.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from PIL import Image
from pydantic import BaseModel, ValidationError

from src.docreview.reader import ollama_client
from src.docreview.reader.ollama_client import OllamaError
from src.docreview.reader.preprocess import page_images, png_base64
from src.docreview.reader.prompts import PASS1_USER, PASS2_USER, SYSTEM
from src.docreview.schemas import DocType, ExtractedField, LineItem, PageRead


class _Pass1(BaseModel):
    doc_class: DocType
    class_confidence: float
    transcript: str


class _Pass2(BaseModel):
    fields: list[ExtractedField]
    line_items: list[LineItem] = []


class ReadFailed(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code  # invalid_output or an OllamaError code; never page text


@dataclass
class ReadResult:
    page: PageRead
    seconds: float
    model: str


class PageReader:
    def __init__(self, model: str = "qwen3-vl:4b-instruct", fallback_model: str | None = "qwen3-vl:2b-instruct",
                 url: str = "http://localhost:11434", num_ctx: int = 4096, timeout_s: float = 180,
                 max_side: int = 1280) -> None:
        self.model, self.fallback_model = model, fallback_model
        self.url, self.num_ctx, self.timeout_s, self.max_side = url, num_ctx, timeout_s, max_side

    def read_file(self, path: str | Path) -> list[ReadResult]:
        """Every page of a PNG, JPEG or PDF file, in order."""
        return [self.read(image) for image in page_images(path, self.max_side)]

    def read(self, image: Image.Image) -> ReadResult:
        start = time.perf_counter()
        b64 = png_base64(image)
        p1 = self._ask(PASS1_USER, b64, _Pass1)
        p2 = self._ask(PASS2_USER.replace("{transcript}", p1.transcript), b64, _Pass2)
        page = PageRead(doc_class=p1.doc_class, class_confidence=min(max(p1.class_confidence, 0), 1),
                        transcript=p1.transcript, fields=p2.fields, line_items=p2.line_items)
        return ReadResult(page=page, seconds=time.perf_counter() - start, model=self.model)

    def _ask(self, user: str, b64: str, shape: type[BaseModel]) -> BaseModel:
        for _attempt in range(2):  # one retry on bad output, then the page fails
            try:
                raw = ollama_client.chat(model=self.model, system=SYSTEM, user=user, image_b64=b64,
                                         schema=shape.model_json_schema(), url=self.url,
                                         num_ctx=self.num_ctx, timeout_s=self.timeout_s)
            except OllamaError as e:
                if e.code == "out_of_memory" and self.fallback_model and self.model != self.fallback_model:
                    self.model = self.fallback_model  # stays on the fallback for the rest of this run
                    continue
                raise ReadFailed(e.code) from None
            try:
                return shape.model_validate_json(raw)
            except ValidationError:
                continue
        raise ReadFailed("invalid_output")
