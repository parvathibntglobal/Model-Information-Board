# The home page's pictures

Every `.webp` here is an AI-generated illustration, and each is captioned as one where it is shown. The pictures were made once, by hand, on 2026-12-14, on the board's OpenRouter key. Nothing calls a model when the site runs.

`manifest.json` holds one entry per call, in order: the picture's `name`, the `prompt`, the `model_asked` and `model_served`, `ref` (the earlier picture given as a style reference, or null), the `aspect`, the HTTP `status`, the time `at`, `seconds` taken, and `reported_usd` (the cost OpenRouter reported for that call). It holds no key.

There are 14 calls for 11 pictures. `tile-compare`, `tile-cost` and `tile-essays` were made twice, and the later call is the picture used. **Total: $0.555 as OpenRouter reported**, all from google/gemini-nano-banana-3.

The same calls are rows in `spend_ledger`, stage `site_picture`, written from this manifest by `scripts/record_site_pictures_spend.py` (one row per call, at the reported cost, outside the daily cap). The manifest kept no token counts, so each row has 0 tokens. The ledger's read side treats a zero-token row as unmetered, so the December `site_picture` total is shown as a floor, although $0.555 is the exact cost OpenRouter reported. To remake a picture, start from its prompt here, add the new call to the manifest with its reported cost, and run that script with `--apply`.
