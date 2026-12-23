# BWA STAGE Bin AI Reviewer - Debug POC

This is a local test project. It monitors individual images inside the Service Events to Review grid only after Start Review, sends them to local LM Studio, and saves one CSV row per card/image hash. It does not alter reviewer decisions.

## Windows setup

1. Extract the ZIP fully. In LM Studio load a vision model and start the local server at `http://127.0.0.1:1234`. Verify its model ID is `qwen/qwen3-vl-30b`, or set `LM_STUDIO_MODEL` to the exact ID.
2. Open Command Prompt in the extracted `backend` folder.
3. Run `python -m pip install -r requirements.txt`.
4. Run `python -m uvicorn main:app --host 127.0.0.1 --port 8000`.
5. Open `http://127.0.0.1:8000/health` and check for `ok: true`.
6. In Chrome open `chrome://extensions`, enable Developer mode, remove the older BWA extension, click Load unpacked, and select this ZIP's extracted `extension` folder.
7. Open or refresh `https://bwa.stage.3rdeyecam.com/`. Go to Service Events to Review, select the Overloaded Container use case, click extension > Start Review. It closes on successful activation.
8. Reopen popup > Refresh Status for Found/Queued/Success/Failed counts and last logs. CSV appears in `backend/bin_results.csv` after successful classification.
9. Click Stop Review to stop new submissions. In-flight requests may finish.

## Debugging path

- BWA tab F12 > Console: filter `[BinAI]`. Check `START accepted`, `SCAN matched=N`, `QUEUED`, `SENDING`, `SUCCESS` or `FAILED`.
- `chrome://extensions` > extension > Service worker > Inspect: filter `[BinAI background]`. Check `RECEIVED`, `IMAGE FETCH`, `POST /analyze`, `BACKEND RESPONSE`.
- Backend terminal: `INBOUND POST /analyze`, `ANALYZE START`, `LM STUDIO REQUEST`, `LM STUDIO RESULT`, `CSV SAVED`.
- `Found 0`: selector mismatch. Current selector: `img[src*="sso-stage-primalgen"], img[src*="s3-accelerate.amazonaws.com"]` based on the supplied HTML.
- `Queued > 0`, no POST: look for image-fetch errors in the extension Service worker console. The approved image host is `sso-stage-primalgen.s3-accelerate.amazonaws.com`.
- POST 400: backend logs print rejection reason. POST 502: inspect LM Studio model/server and output.
- Start rejected: page heading `Service Events to Review` must be present in the document's visible text. Dropdown selection is logged but not required to avoid the previous false negative.

## Constraints

Only the two explicitly approved image hosts are accepted. JPEG/PNG/WebP, 8 MB maximum, minimum natural size 150x120. DOM selectors and screen detection are based on screenshots, not verified against the live app. A page navigation that retains the heading may require manual Stop. Keep company data local and authorized; CSV contains image URLs. Model confidence is not calibrated. Run one backend worker for this POC.

## Stage URL
This package targets https://bwa.stage.3rdeyecam.com/tem/awti/main . Start Review only on the reviewer screen. If the content script is in an iframe, iframe support is enabled for matching BWA Stage frames; cross-origin iframe hosts require separate explicit permission.
