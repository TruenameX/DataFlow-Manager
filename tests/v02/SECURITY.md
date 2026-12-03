# Security validation v0.2

Модель: доверенный локальный браузер, loopback same-origin FastAPI, без public deployment/multi-user. Fernet/TLS verify-full/network allowlist/process isolation/recovery не менялись.

- Host: exact localhost/127.0.0.1/[::1], canonical port; чужой Host, DNS-rebinding suffixes, ambiguous authorities rejected403.
- Browser Origin: exact current Host/scheme/port; null/foreign/same-site-other-port rejected403. Sec-Fetch-Site cross-site/same-site rejected даже без Origin. Native API без Origin сохраняется; CORS allow-* отсутствует.
- POST/PATCH content type остаётся application/json; check/delete не принимают body. Изменяющие операции без auto retry.
- CSP self scripts/styles/connect, no base/object/frame; nosniff/referrer no-referrer/no-store. React text escaping, no dangerous HTML, CDN/analytics/runtime third parties отсутствуют в Console.
- Password: только RHF form/необходимый request; явный password opt-in PATCH; поле очищается после success/failure/cancel/unmount; query cache только SourceRead, mutations не используют Query cache. Нет localStorage/sessionStorage/session events credentials. Browser memory guaranteed erasure не обещается.
- Safe output: только фиксированные события и API категории, без raw exception/headers/server logs. /health не readiness.
- Playwright failure reports owner-only private directory (umask0077), no trace/video/auto failure screenshot. Публичные screenshots сделаны без заполненного password. R5 исправлен и независимо проверен.

Evidence: test_browser_security.py (19 checks), backend.xml, frontend/tests/console.test.tsx, review-reproduction.test.tsx, real E2E live_results.json, independent REVIEW.md. Уязвимости toolchain: первоначальный Vitest3 заменён Vitest5; npm audit после установки —0. Backend lock кроме версии проекта не изменён.
