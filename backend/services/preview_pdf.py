"""Render the single-page browser preview as a text-based PDF."""

import os
from pathlib import Path

import pymupdf
from playwright.async_api import async_playwright


def _browser_executable():
    """Use a configured browser or the Playwright-managed Chromium installation."""
    configured = os.environ.get("RESUME_CHROMIUM_PATH")
    if configured:
        return configured
    # Development on Windows can use an existing Edge installation.
    if os.name == "nt":
        edge = Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe"
        if edge.is_file():
            return str(edge)
    return None


async def render_preview_pdf(preview_html: str, preview_css: str) -> bytes:
    # JavaScript is disabled and all network requests are blocked: preview content
    # is user supplied. Data-URL photos remain available without network access.
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path=_browser_executable())
        try:
            context = await browser.new_context(viewport={"width": 794, "height": 1123}, java_script_enabled=False)
            await context.route("**/*", lambda route: route.abort())
            page = await context.new_page()
            await page.emulate_media(media="screen")
            await page.set_content(
                '<!doctype html><html><head><meta charset="utf-8"><style>'
                + preview_css.replace('</style', '<\\/style')
                + '''\n@page { size: A4; margin: 0; }
                html, body { margin: 0 !important; padding: 0 !important; background: white !important; }
                .single-page-resume-paper { width: 210mm !important; max-width: none !important;
                  min-height: 297mm !important; margin: 0 !important; border: 0 !important;
                  border-radius: 0 !important; box-shadow: none !important; }
                .single-page-resume-paper .resume-paper-block { break-inside: avoid; page-break-inside: avoid; }
                </style></head><body>'''
                + preview_html + '</body></html>', wait_until="load"
            )
            await page.evaluate("document.fonts.ready")
            # The browser preview supplies its fitted CSS variables. Do not apply
            # a second, export-only zoom: that would change the PDF typography.
            height = await page.locator('.single-page-resume-paper').evaluate(
                '(el) => Math.max(el.scrollHeight, el.getBoundingClientRect().height)'
            )
            if height > 1123:
                raise ValueError("Preview exceeds A4 on the export server; check its fonts or shorten the resume")
            pdf = await page.pdf(format="A4", print_background=True, prefer_css_page_size=True,
                                 margin={"top": "0", "right": "0", "bottom": "0", "left": "0"})
            with pymupdf.open(stream=pdf, filetype="pdf") as doc:
                if len(doc) != 1:
                    raise ValueError("Preview does not fit on one A4 page on the export server")
            return pdf
        finally:
            await browser.close()
