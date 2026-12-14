---
name: stop-and-search
description: Deterministically audit open-source repositories via the CopyRepo MCP tool (audit_capabilities) before building non-trivial capabilities from scratch.
---

# Stop & Search Protocol (`copyrepo`)

Before implementing non-trivial capabilities from scratch (transcription, translation, PDF/OCR, auth, queues, scrapers, vector search, media pipelines):

1. **Decompose (`CUSTOM` vs. `AUDIT`):**
   - Mark app-specific business logic and glue as `CUSTOM`.
   - Extract up to **5** reusable infrastructure/domain capabilities as `AUDIT`.
2. **One Batched `audit_capabilities` Call:**
   - Call `audit_capabilities` once with `targets` (1–5 items, each with `name` and 1–3 short English synonym `queries`), `stack`, `allow_agpl`, `prefer_docker`, and `top_k=3`.
3. **Integration Hierarchy (strict order):**
   1. **Black-box Package / Docker / CLI** (`Pkg` / `Docker` / `CLI`)
   2. **Fork / Clone** only if core modifications are strictly required
   3. **Reference pattern only** if license (`AGPL`) or runtime blocks direct use
   - Surface any `AGPL`, `OSV:<n>`, `NO-LIC`, or `Warn:` degradation markers.
4. **STOP at Implementation Plan:**
   - Present the selected open-source repos, scores, integration modes, and step-by-step plan. Wait for user approval before writing implementation code.
