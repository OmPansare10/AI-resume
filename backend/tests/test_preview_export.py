import base64
import io
import unittest

import docx
import pymupdf
from fastapi.testclient import TestClient
from PIL import Image

from main import app
from services.resume_generator import render_docx_bytes_from_resume_data


class PreviewExportTests(unittest.TestCase):
    def test_pdf_uses_preview_image_without_an_extra_page(self):
        image = Image.new('RGB', (794, 1123), 'white')
        image.putpixel((100, 100), (255, 0, 0))
        data = io.BytesIO()
        image.save(data, format='PNG')
        preview = 'data:image/png;base64,' + base64.b64encode(data.getvalue()).decode()
        with TestClient(app) as client:
            response = client.post('/api/download-single-page-pdf', json={
                'tailored_content': {'name': 'Candidate'}, 'preview_image': preview,
            })
        self.assertEqual(response.status_code, 200)
        with pymupdf.open(stream=response.content, filetype='pdf') as pdf:
            self.assertEqual(len(pdf), 1)
            self.assertEqual(len(pdf[0].get_images()), 1)

    def test_word_preserves_preview_bullets_and_measured_size(self):
        data = {
            'name': 'Candidate', 'summary': 'Summary',
            'experience': [{'role': 'Developer', 'bullets': [f'Bullet {i}' for i in range(4)]}],
            'preview_typography': {'body_px': 12},
        }
        document = docx.Document(io.BytesIO(render_docx_bytes_from_resume_data(data, single_page=True)))
        self.assertTrue(any('Bullet 3' in p.text for p in document.paragraphs))
        summary = next(p for p in document.paragraphs if p.text == 'Summary')
        self.assertEqual(summary.runs[0].font.size.pt, 9)
