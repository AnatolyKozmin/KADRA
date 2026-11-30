import io
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["KADRA_DATA"] = tempfile.mkdtemp(prefix="kadra-test-")
from fastapi.testclient import TestClient
from docx import Document as Word
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas
from kadra.app import app
from kadra.engine import extract
from kadra.models import Session, User
from kadra.worker import run_one

class Flow(unittest.TestCase):
    def test_contract_to_pdf_and_access(self):
        with TestClient(app) as client:
            def account(email):
                body = {"email":email,"password":"secure-test-password"}
                self.assertEqual(client.post("/api/register",json=body).status_code,200)
                self.assertEqual(client.post("/api/login",json=body).status_code,200)
            account("client@example.org")
            doc = Word()
            doc.add_paragraph("Работодатель: Тест")
            stream = io.BytesIO()
            doc.save(stream)
            headers={"X-File-Extension":"docx"}
            self.assertEqual(client.post("/api/documents",content=stream.getvalue(),headers=headers).status_code,400)
            client.post("/api/intake",json=dict(size=2,industry="Тест",schedule="5/2",has_remote=True,has_part_time=False,consent=True))
            index = client.post("/api/documents",content=stream.getvalue(),headers=headers).json()["id"]
            self.assertTrue(run_one())
            payload = client.get(f"/api/documents/{index}").json()["extracted"]
            self.assertIn("Тест",payload["text"])
            account("lawyer1@example.org")
            with Session.begin() as db:
                user = db.query(User).filter_by(email="lawyer1@example.org").one()
                user.role="lawyer"
            rule = dict(code="TEST-R1",title="Учебное условие",severity="high",condition={},assertion={"field":"document.work_mode","op":"present"},article="Тестовый источник",source="https://example.org/test",excerpt="Учебный текст",consequence="Учебное последствие",remedy="Добавить поле")
            rid = client.post("/api/rules",json=rule).json()["id"]
            self.assertEqual(client.post(f"/api/rules/{rid}/approve").status_code,409)
            account("lawyer2@example.org")
            with Session.begin() as db:
                db.query(User).filter_by(email="lawyer2@example.org").one().role="lawyer"
            self.assertEqual(client.post(f"/api/rules/{rid}/approve").status_code,200)
            self.assertEqual(client.get(f"/api/documents/{index}").status_code,404)
            client.post("/api/login",json={"email":"client@example.org","password":"secure-test-password"})
            result = client.post(f"/api/documents/{index}/check",json={**payload,"uncertain":[]})
            self.assertEqual(result.status_code,200,result.text)
            report = client.get(f"/api/documents/{index}").json()["report"]
            self.assertEqual(len(report["findings"]),1)
            self.assertTrue(client.get(f"/api/documents/{index}/pdf").content.startswith(b"%PDF"))
            self.assertEqual(client.delete(f"/api/documents/{index}").status_code,200)
            self.assertEqual(client.get(f"/api/documents/{index}/pdf").status_code,404)

    def test_mixed_pdf_reports_unreadable_page_and_keeps_native_text(self):
        data = io.BytesIO()
        pdf = Canvas(data, pagesize=(300, 400))
        pdf.drawString(40, 350, "Appendix")
        pdf.showPage()
        pdf.drawImage(ImageReader(Image.new("RGB", (300, 400), "white")), 0, 0)
        pdf.drawString(140, 20, "2")
        pdf.save()

        with patch("kadra.ocr.recognize", return_value="") as recognize:
            result = extract(data.getvalue(), "pdf")
        recognize.assert_called_once()
        self.assertEqual(result["text"], "Appendix\n2")
        self.assertEqual(result["unreadable_pages"], [2])

    def test_tesseract_uploads_open_for_review(self):
        tesseract = shutil.which("tesseract")
        font_path = Path(os.getenv("KADRA_FONT", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"))
        if not tesseract or not font_path.is_file():
            self.skipTest("Tesseract and a Cyrillic font are needed for the OCR integration test")
        languages = subprocess.check_output([tesseract, "--list-langs"], text=True, timeout=10)
        if not {"rus", "eng", "osd"}.issubset(languages.splitlines()):
            self.skipTest("Tesseract language data rus, eng and osd are needed")

        page = Image.new("RGB", (1200, 1500), "white")
        font = ImageFont.truetype(str(font_path), size=42)
        text = "\n".join([
            "Трудовой договор", "Работодатель: ООО Вектор", "Работник: Иван Иванов",
            "Должность: Инженер", "Оклад: 80000 рублей", "График работы: пять дней в неделю",
            "Contract reference: VECTOR",
        ])
        ImageDraw.Draw(page).multiline_text((80, 100), text, fill="black", font=font, spacing=24)
        sideways = page.transpose(Image.Transpose.ROTATE_90)
        png = io.BytesIO()
        sideways.save(png, format="PNG")
        jpeg = io.BytesIO()
        exif = page.getexif()
        exif[274] = 6
        sideways.save(jpeg, format="JPEG", exif=exif)

        mixed = io.BytesIO()
        pdf = Canvas(mixed, pagesize=(600, 750))
        pdf.drawString(40, 680, "Native PDF text on the first page")
        pdf.showPage()
        pdf.drawImage(ImageReader(page), 0, 0, width=600, height=750)
        pdf.drawString(290, 20, "2")
        pdf.save()

        with TestClient(app) as client:
            credentials = {"email": "ocr@example.org", "password": "secure-test-password"}
            self.assertEqual(client.post("/api/register", json=credentials).status_code, 200)
            self.assertEqual(client.post("/api/login", json=credentials).status_code, 200)
            intake = dict(size=2, industry="Тест", schedule="5/2", has_remote=False, has_part_time=False, consent=True)
            self.assertEqual(client.post("/api/intake", json=intake).status_code, 200)

            for suffix, data in [("png", png), ("jpeg", jpeg), ("pdf", mixed)]:
                with self.subTest(suffix=suffix):
                    response = client.post("/api/documents", content=data.getvalue(), headers={"X-File-Extension": suffix})
                    self.assertEqual(response.status_code, 200, response.text)
                    index = response.json()["id"]
                    self.assertTrue(run_one())
                    doc = client.get(f"/api/documents/{index}").json()
                    self.assertEqual(doc["state"], "review", doc["error"])
                    self.assertEqual(doc["extracted"]["fields"]["salary"], "80000 рублей", doc["extracted"]["text"])
                    self.assertIn("VECTOR", doc["extracted"]["text"])
                    if suffix == "pdf":
                        self.assertTrue(doc["extracted"]["text"].startswith("Native PDF text on the first page\n"))

if __name__=="__main__":
    unittest.main()
