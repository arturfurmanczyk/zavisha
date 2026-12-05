# /// script
# requires-python = ">=3.11"
# dependencies = ["pymupdf", "python-docx", "openpyxl", "python-pptx", "av", "numpy"]
# ///
"""Regenerate the synthetic source fixtures: uv run --script tests/fixtures/sources/make_fixtures.py

Everything here is invented: no real person, company or number. The e-mail address and phone number are
there so tests can see them masked.
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
EMAIL = "jan.testowy@example.com"


def make_pdf(path: Path) -> None:
    import pymupdf

    doc = pymupdf.open()
    for n, line in enumerate(["Fixture Alpha page one", "Fixture Alpha page two"], start=1):
        page = doc.new_page(width=300, height=200)
        page.insert_text((24, 60), line, fontsize=14)
        page.insert_text((24, 90), f"Contact: {EMAIL}" if n == 1 else "Closing remarks", fontsize=10)
    doc.save(path, garbage=4, deflate=True)
    doc.close()


def make_docx(path: Path) -> None:
    import docx

    doc = docx.Document()
    doc.add_heading("Fixture Document", level=1)
    doc.add_paragraph("Paragraph with Polish letters: zażółć gęślą jaźń.")
    table = doc.add_table(rows=2, cols=2)
    for cell, text in zip(table._cells, ["Item", "Quantity", "Widget", "3"]):
        cell.text = text
    doc.add_paragraph(f"Write to {EMAIL} or call +48 600 700 800.")
    doc.core_properties.author = ""
    doc.core_properties.last_modified_by = ""  # the python-docx template names a real person
    doc.save(path)


def make_xlsx(path: Path) -> None:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Orders"
    ws.append(["Order", "Amount"])
    ws.append(["Fixture-1", 100])
    ws2 = wb.create_sheet("Zażółć")
    ws2.append(["Name", "Note"])
    ws2.append(["Gamma", "pipe | inside"])
    wb.save(path)


def make_pptx(path: Path) -> None:
    import pptx

    prs = pptx.Presentation()
    for title, body in [("Slide One Title", "First slide body"), ("Slide Two Title", "Second slide body")]:
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = title
        slide.placeholders[1].text = body
    prs.core_properties.author = ""
    prs.core_properties.last_modified_by = ""
    prs.save(path)


def make_png(path: Path) -> None:
    w, h = 32, 16
    raw = b"".join(b"\x00" + bytes([40, 90, 200]) * w for _ in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    path.write_bytes(png)


def make_clip(path: Path) -> None:
    """6 s silent H.264 clip, 320x180 at 10 fps: red 0-2 s, blue 2-4 s, green 4-6 s (three "slides")."""
    import av
    import numpy as np

    fps, w, h = 10, 320, 180
    colours = [(220, 30, 30), (30, 30, 220), (30, 200, 30)]
    with av.open(str(path), "w") as container:
        stream = container.add_stream("libx264", rate=fps)
        stream.width, stream.height, stream.pix_fmt = w, h, "yuv420p"
        stream.options = {"preset": "veryfast", "crf": "28"}
        for i in range(6 * fps):
            img = np.zeros((h, w, 3), dtype=np.uint8)
            img[:, :] = colours[i // (2 * fps)]
            frame = av.VideoFrame.from_ndarray(img, format="rgb24")
            for packet in stream.encode(frame):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)


def make_tone(path: Path) -> None:
    """1 s 440 Hz sine, 16 kHz mono 16-bit."""
    import math
    import wave

    rate = 16000
    samples = b"".join(struct.pack("<h", int(12000 * math.sin(2 * math.pi * 440 * n / rate))) for n in range(rate))
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(samples)


def main() -> None:
    make_pdf(HERE / "fixture.pdf")
    make_docx(HERE / "fixture.docx")
    make_xlsx(HERE / "fixture.xlsx")
    make_pptx(HERE / "fixture.pptx")
    make_png(HERE / "fixture.png")
    make_clip(HERE / "clip.mp4")
    make_tone(HERE / "tone.wav")


if __name__ == "__main__":
    main()
