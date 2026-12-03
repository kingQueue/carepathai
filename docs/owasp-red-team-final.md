# Final OWASP red-team pass

Scope: the public CarePath workflow UI and API, plus the private standalone MCP trust boundary.
The release checks use the OWASP Top 10:2025 as the risk taxonomy and ASVS 5.0 as the control
checklist. This is a focused application test, not a claim of certification or a substitute for an
independent penetration test.

## Attacks exercised

| Attack | Expected boundary |
|---|---|
| Force-browse removed admin, patient, FHIR, retrieval, generation, dashboards, and discovery routes | `404` |
| Call workflow APIs without a valid bearer credential | `401`, fail closed |
| Add `roles: [administrator]` to JSON | strict schema rejects it |
| Change a patient ID outside the server-issued scope | authorization rejects it |
| SQL injection, path traversal, HTML/script, and prompt-injection strings in patient ID | validation or authorization; never `500` |
| Oversized JSON body | `413` before parsing |
| Repeated workflow starts | `429` with a bounded retry response |
| Malformed JSON | controlled `400`, no traceback |
| Call MCP without Cloud Run IAM and the internal secret | rejected before tool execution |
| Use cleartext remote MCP URL | client refuses configuration |

## Improvements made

- Reduced the deployed route surface to the workflow UI, minimal health, and workflow operations.
- Removed embedded MCP server code; the app is now an authenticated MCP client only.
- Added Cloud Run service-to-service ID tokens and a second application-layer secret.
- Added HTTPS-only remote MCP URL validation to prevent configuration-driven SSRF.
- Added strict CSP, frame denial, no-sniff, same-origin referrer/resource policies, and no-store.
- Removed inline JavaScript/CSS and the browser's hard-coded bearer credential.
- Added request-size and per-credential workflow rate limits.
- Enabled secure cookie, proxy TLS, HSTS, and upload-size production defaults.
- Kept all live MCP tools read-only; the only draft write remains inside CarePath and requires
  explicit confirmation.

Run the executable regression set with:

```powershell
python -m pytest tests/test_owasp_release.py tests/test_security.py
```

