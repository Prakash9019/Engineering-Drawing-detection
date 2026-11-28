from pathlib import Path
import pytest
from PIL import Image
from openpyxl import Workbook
from api.upload_validation import validate_upload

def test_valid_png_signature_and_payload(tmp_path):
    path=tmp_path/"drawing.png"; Image.new("RGB",(8,8)).save(path)
    validate_upload(path,".png",{".png"})

def test_spoofed_png_rejected(tmp_path):
    path=tmp_path/"spoof.png"; path.write_bytes(b"not image")
    with pytest.raises(ValueError): validate_upload(path,".png",{".png"})

def test_valid_pdf_signature(tmp_path):
    path=tmp_path/"drawing.pdf"; path.write_bytes(b"%PDF-1.4\n% test")
    validate_upload(path,".pdf",{".pdf"})

def test_spoofed_pdf_rejected(tmp_path):
    path=tmp_path/"spoof.pdf"; path.write_bytes(b"hello")
    with pytest.raises(ValueError): validate_upload(path,".pdf",{".pdf"})

def test_valid_xlsx_container(tmp_path):
    path=tmp_path/"register.xlsx"; Workbook().save(path)
    validate_upload(path,".xlsx",{".xlsx"})

def test_invalid_xlsx_container_rejected(tmp_path):
    path=tmp_path/"fake.xlsx"; path.write_bytes(b"PK\x03\x04garbage")
    with pytest.raises(ValueError): validate_upload(path,".xlsx",{".xlsx"})
