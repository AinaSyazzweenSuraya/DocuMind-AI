# Spike OI-50: pypdfium2 password-protected and corrupt PDF handling

Pinned version: pypdfium2 5.15.2 (PDFium bundled), Windows, Python venv `backend\.venv-spike-pdfium`. Test files were made from `sample_3_pages.pdf` with pypdf 7.2.0 (AES-256, AES-128, RC4-128; user password `secret`, owner password `owner`) and by truncating or replacing bytes. Throwaway scripts were deleted.

## Results

All failures raise `pypdfium2._helpers.misc.PdfiumError` (subclass of `RuntimeError`). The constructor fails, so no document object exists and the page count cannot be read for any failing file. The error code is in the `err_code` attribute (not in `args`); `args[0]` is the only argument.

| Input | Password given | Result | `err_code` | Message |
|---|---|---|---|---|
| User-password encrypted (AES-256, AES-128, RC4-128) | none | `PdfiumError` | 4 | `Failed to load document (PDFium: Incorrect password error).` |
| same | wrong | `PdfiumError` | 4 | same |
| same | `secret` (user) or `owner` | opens, 3 pages | - | - |
| Owner-password-only (empty user password; AES-256, RC4-128) | none | opens, 3 pages, page size readable | - | - |
| same | `owner` | opens, 3 pages | - | - |
| same | wrong/other | `PdfiumError` | 4 | same as above |
| Truncated to half, truncated to 20 bytes, header only (`%PDF-1.7`) | any | `PdfiumError` | 3 | `Failed to load document (PDFium: Data format error).` |
| Empty (0 bytes), random garbage | any | `PdfiumError` | 3 | same as above |
| Encrypted file truncated (half, or last 60 bytes removed) | any, including correct password | `PdfiumError` | 3 | same as above |

Passing `bytes` or `io.BytesIO` instead of a path gives the same errors.

## Rule for `classify_pdfium_error` (task 13.1)

- `PdfiumError` with `err_code == 4` (PDFium `FPDF_ERR_PASSWORD`) means encrypted. Opening with no password is the check.
- Any other `PdfiumError` (`err_code == 3` format error, or any other code) means corrupt.
- Any other exception type, or a `PdfiumError` without an `err_code` attribute, means corrupt.
- Match on `err_code`, not on the message text. Do not use `str(exc)`.
- Open with no password. Never supply one.

```python
def classify_pdfium_error(exc: Exception) -> type[PdfRejected]:
    if isinstance(exc, pdfium.PdfiumError) and getattr(exc, "err_code", None) == 4:
        return PdfEncrypted
    return PdfCorrupt
```

(`4` can be written as `pdfium_c.FPDF_ERR_PASSWORD` if the raw binding is imported; a plain constant with a comment is also fine.)

## When encrypted cannot be told from corrupt

- An encrypted PDF that is also damaged (truncated, missing trailer or encryption dictionary) fails with code 3, because PDFium cannot parse the file far enough to see the password requirement. It is classified corrupt. Both labels are correct for such a file, and the file is rejected either way.
- Per OI-50 and design D-PDF-ENCRYPTED, any file that cannot be identified as encrypted is rejected as corrupt, never accepted.

## Owner-password-only PDFs (Req 1.10)

PDFium opens them with no password and the page count is readable, so they are not detected as encrypted. They are encrypted on disk but have no password barrier to reading, so the pipeline can render and OCR them. Recommendation: accept them. Req 1.10 targets password-protected files whose page count cannot be read, and this case does not match. Rendering was not tested here (Pillow is not in the spike venv); task 13.1 should include a test that renders page 1 of an owner-only file. If that fails, the failure falls under the corrupt classification at render time.

## Fixture

`backend/tests/fixtures/encrypted_user_password.pdf`: synthetic 3-page content, AES-256, user password `secret`, owner password `owner`. Corrupt, truncated, empty, and over-page-limit PDFs are generated at test time and not committed.
## Decision
`classify_pdfium_error` returns `PdfEncrypted` for a `PdfiumError` with `err_code == 4` and `PdfCorrupt` for everything else. It matches on `err_code`, not on the message, and opens the file with no password. See the Rule section.
