from pathlib import Path
import pytest
from PIL import Image
from openpyxl import Workbook
from api.upload_validation import validate_upload

def test_valid_png_signature_and_payload(tmp_path):
    p=tmp_path/"drawing.png";Image.new("RGB",(5,5)).save(p)
    validate_upload(p,".png",{".png"})

def test_spoofed_png_rejected(tmp_path):
    p=tmp_path/"spoof.png";p.write_bytes(b"not-an-image")
    with pytest.raises(ValueError):validate_upload(p,".png",{".png"})

def test_valid_pdf_signature(tmp_path):
    p=tmp_path/"drawing.pdf";p.write_bytes(b"%PDF-1.4\n% test")
    validate_upload(p,".pdf",{".pdf"})

def test_spoofed_pdf_rejected(tmp_path):
    p=tmp_path/"spoof.pdf";p.write_bytes(b"hello world")
    with pytest.raises(ValueError):validate_upload(p,".pdf",{".pdf"})

def test_valid_xlsx_container(tmp_path):
    p=tmp_path/"register.xlsx";wb=Workbook();wb.save(p)
    validate_upload(p,".xlsx",{".xlsx"})

def test_invalid_xlsx_container_rejected(tmp_path):
    p=tmp_path/"fake.xlsx";p.write_bytes(b"PK\x03\x04garbage")
    with pytest.raises(ValueError):validate_upload(p,".xlsx",{".xlsx"})
