# Single-page PDF export

Install the backend requirements and a Playwright Chromium browser:

```sh
pip install -r requirements.txt
python -m playwright install chromium
```

On Windows, the exporter also detects a standard Microsoft Edge installation.
Set `RESUME_CHROMIUM_PATH` to use another compatible Chromium executable.
The browser process needs the same fonts as the browser displaying the preview;
system fonts are not transferable from a visitor's machine. Install the chosen
fonts on the server as well. The export deliberately blocks network access from
the supplied preview, so remote font and image URLs must be made available as
local/data assets. Candidate photos supplied by the app as data URLs work.

The website submits the rendered preview to the single-page PDF endpoint. Older
API clients that submit only resume data still use the legacy PDF renderer.
