import asyncio
import io
import unittest

import docx
import pymupdf

from services.preview_pdf import render_preview_pdf
from services.resume_generator import render_docx_bytes_from_resume_data


class PreviewPdfTests(unittest.TestCase):
    def test_docx_uses_preview_font_size_and_preserves_bullets(self):
        content = {
            'name': 'Candidate',
            'summary': 'A sample summary',
            'experience': [{'role': 'Developer', 'bullets': [f'Bullet {i}' for i in range(4)]}],
            'preview_typography': {'body_px': 12, 'bullet_px': 12, 'line_height': 1.45,
                                   'section_gap_px': 16, 'bullet_gap_px': 3},
        }
        data = render_docx_bytes_from_resume_data(content, single_page=True)
        document = docx.Document(io.BytesIO(data))
        self.assertAlmostEqual(document.sections[0].left_margin.inches, 0.5, places=2)
        self.assertTrue(any('Bullet 3' in p.text for p in document.paragraphs))
        summary = next(p for p in document.paragraphs if 'A sample summary' in p.text)
        self.assertEqual(summary.runs[0].font.size.pt, 9)
        self.assertAlmostEqual(summary.paragraph_format.line_spacing, 1.45, delta=.01)
        heading = next(p for p in document.paragraphs if p.text == 'SUMMARY')
        self.assertEqual(heading.paragraph_format.space_before.pt, 12)
        bullet = next(p for p in document.paragraphs if 'Bullet 3' in p.text)
        self.assertEqual(bullet.paragraph_format.space_after.pt, 2.25)

    def test_download_endpoint_renders_preview(self):
        from fastapi.testclient import TestClient
        from main import app
        with TestClient(app) as client:
            response = client.post('/api/download-single-page-pdf', json={
                'tailored_content': {'name': 'Candidate'},
                'preview_html': '<div class="single-page-resume-paper">Preview only text</div>',
                'preview_css': '.single-page-resume-paper { box-sizing: border-box; }',
            })
        self.assertEqual(response.status_code, 200, response.text if response.status_code != 200 else '')
        with pymupdf.open(stream=response.content, filetype='pdf') as pdf:
            self.assertIn('Preview only text', pdf[0].get_text())

    def test_a4_selectable_text_and_links(self):
        html = ('<div class="single-page-resume-paper"><section class="resume-paper-block">'
                '<a href="mailto:test@example.com">Contact me</a></section></div>')
        css = '.single-page-resume-paper { box-sizing: border-box; padding: 20px 48px; font: 10px Arial; }'
        result = asyncio.run(render_preview_pdf(html, css))
        with pymupdf.open(stream=result, filetype='pdf') as pdf:
            self.assertEqual(len(pdf), 1)
            self.assertAlmostEqual(pdf[0].rect.width, 595.28, delta=1)
            self.assertAlmostEqual(pdf[0].rect.height, 841.89, delta=1)
            self.assertIn('Contact me', pdf[0].get_text())
            self.assertEqual(pdf[0].get_links()[0]['uri'], 'mailto:test@example.com')

    def test_overflow_is_rejected_instead_of_scaled(self):
        html = '<div class="single-page-resume-paper">' + ''.join(
            f'<p>Line {i}</p>' for i in range(100)
        ) + '</div>'
        with self.assertRaisesRegex(ValueError, 'exceeds A4'):
            asyncio.run(render_preview_pdf(html, '.single-page-resume-paper { box-sizing: border-box; }'))
