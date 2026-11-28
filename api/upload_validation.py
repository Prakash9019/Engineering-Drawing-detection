"""Content validation for PDF, raster and XLSX/XLSM uploads."""
from __future__ import annotations
import zipfile
from pathlib import Path

def validate_upload(path:Path,suffix:str,allowed:set[str])->None:
 if suffix not in allowed:raise ValueError("Unsupported file extension.")
 with path.open("rb") as f:head=f.read(16)
 if suffix==".pdf":
  if not head.startswith(b"%PDF-") or path.stat().st_size<16:raise ValueError("File content is not a valid PDF.")
  return
 if suffix in {".png",".jpg",".jpeg",".tif",".tiff"}:
  sigs={".png":(b"\x89PNG\r\n\x1a\n",),".jpg":(b"\xff\xd8\xff",),".jpeg":(b"\xff\xd8\xff",),
   ".tif":(b"II*\x00",b"MM\x00*"),".tiff":(b"II*\x00",b"MM\x00*")}
  if not any(head.startswith(x) for x in sigs[suffix]):raise ValueError("Image signature does not match extension.")
  try:
   from PIL import Image
   with Image.open(path) as image:image.verify()
  except Exception as exc:raise ValueError("Raster image is malformed or unsupported.") from exc
  return
 if suffix in {".xlsx",".xlsm"}:
  if not zipfile.is_zipfile(path):raise ValueError("Excel workbook is not a valid ZIP container.")
  try:
   with zipfile.ZipFile(path) as archive:
    names=set(archive.namelist())
    if not {"[Content_Types].xml","xl/workbook.xml"}.issubset(names):raise ValueError("ZIP is not an Office workbook.")
    bad=archive.testzip()
    if bad:raise ValueError(f"Workbook ZIP has corrupt member: {bad}")
    size=sum(i.file_size for i in archive.infolist())
    if size>250*1024*1024 or size/max(1,path.stat().st_size)>200:raise ValueError("Workbook exceeds archive expansion limits.")
  except zipfile.BadZipFile as exc:raise ValueError("Malformed workbook ZIP.") from exc
