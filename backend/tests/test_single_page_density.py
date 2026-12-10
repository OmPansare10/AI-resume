"""Exercise the actual layout engine in Chromium, using the app's resume CSS."""
import asyncio
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from playwright.sync_api import sync_playwright
import pymupdf

from services.preview_pdf import _browser_executable, render_preview_pdf


FRONTEND = Path(__file__).resolve().parents[2] / 'frontend' / 'src'
ENGINE = (FRONTEND / 'utils' / 'resumeLayoutEngine.js').read_text(encoding='utf-8')
FIT = ENGINE[ENGINE.index('export function computeSinglePageLayout'):ENGINE.index('/**\n * Calculates page breaks')]
FIT = FIT.replace('export function', 'function', 1)
CSS = (FRONTEND / 'App.css').read_text(encoding='utf-8')


class DensityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(executable_path=_browser_executable())

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()

    def fit(self, count):
        page = self.browser.new_page(viewport={'width': 1000, 'height': 1300})
        try:
            blocks = ''.join(
                '<div class="resume-paper-block"><h4 class="resume-sec-title">EXPERIENCE</h4>'
                '<ul class="exp-bullets">' + ''.join(
                    '<li>Built reliable systems and improved the team workflow across projects.</li>'
                    for _ in range(count)
                ) + '</ul></div>' for _ in range(5)
            )
            page.set_content('<style>' + CSS + '</style><div class="single-page-resume-paper">'
                             '<div class="resume-paper-header"><h2 class="candidate-name">Candidate</h2>'
                             '<a href="https://example.com">Profile</a></div>'
                             + blocks + '</div>')
            return page.evaluate('''() => {
                const A4_HEIGHT_PX = 1123;
            ''' + FIT + '''
                const paper = document.querySelector('.single-page-resume-paper');
                const result = computeSinglePageLayout(paper);
                const font = parseFloat(getComputedStyle(paper).getPropertyValue('--body-font-size'));
                const line = parseFloat(getComputedStyle(paper).getPropertyValue('--body-line-height'));
                const saved = paper.style.minHeight;
                paper.style.minHeight = '0px';
                const style = getComputedStyle(paper);
                const padding = parseFloat(style.paddingTop) + parseFloat(style.paddingBottom);
                const measured = Math.round((paper.scrollHeight - padding) / (1123 - padding - 2) * 100);
                paper.style.minHeight = saved;
                const name = paper.querySelector('.candidate-name').getBoundingClientRect();
                return {result, font, line, measured, width: paper.getBoundingClientRect().width,
                        nameTop: name.top - paper.getBoundingClientRect().top, html: paper.outerHTML};
            }''')
        finally:
            page.close()

    def test_medium_content_expands_and_badge_matches_measurement(self):
        value = self.fit(9)
        self.assertGreaterEqual(value['result']['utilizationPct'], 95)
        self.assertLessEqual(value['result']['utilizationPct'], 98)
        self.assertEqual(value['measured'], value['result']['utilizationPct'])
        self.assertGreaterEqual(value['font'], 10.5)
        self.assertLessEqual(value['font'], 11.5)
        self.assertAlmostEqual(value['width'], 794, delta=1)

    def test_fitted_preview_exports_one_page_with_matching_position_and_link(self):
        value = self.fit(9)
        with ThreadPoolExecutor() as executor:
            data = executor.submit(lambda: asyncio.run(render_preview_pdf(value['html'], CSS))).result()
        with pymupdf.open(stream=data, filetype='pdf') as pdf:
            self.assertEqual(len(pdf), 1)
            self.assertIn('CANDIDATE', pdf[0].get_text())
            name = pdf[0].search_for('CANDIDATE')[0]
            self.assertAlmostEqual(name.y0, value['nameTop'] * .75, delta=4)
            self.assertEqual(pdf[0].get_links()[0]['uri'], 'https://example.com/')

    def test_extreme_content_reports_overflow_without_going_below_minimum(self):
        value = self.fit(30)
        self.assertTrue(value['result']['isOverflowing'])
        self.assertEqual(value['font'], 9.5)

    def test_very_short_resume_respects_bounds_and_reports_real_fill(self):
        value = self.fit(1)
        self.assertFalse(value['result']['isOverflowing'])
        self.assertLess(value['result']['utilizationPct'], 95)
        self.assertEqual(value['measured'], value['result']['utilizationPct'])
        self.assertLessEqual(value['font'], 11.5)
