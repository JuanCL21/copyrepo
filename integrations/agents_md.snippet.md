## Stop & Search Protocol (CopyRepo MCP)

Before implementing non-trivial capabilities from scratch:

1. **Decompose** the request into `CUSTOM` (app-specific logic/glue) vs. `AUDIT` (max 5 reusable capabilities).
2. **Batch Audit:** Call the `copyrepo` MCP tool `audit_capabilities` ONCE with all `AUDIT` items (`targets`: 1–5 items with 1–3 concise English synonym `queries`, plus `stack`, `allow_agpl`, `prefer_docker`, `top_k=3`).
3. **Integration Hierarchy (strict preference order):**
   1. **Black-box Package / Docker / CLI** (`Pkg`, `Docker`, `CLI`)
   2. **Fork / Clone** only when core changes are strictly required
   3. **Reference pattern only** when license or runtime blocks adoption
   - Respect `AGPL`, `OSV:<n>`, `NO-LIC`, and `Warn:` footers from the deterministic audit table.
4. **STOP for Approval:** Present the Implementation Plan (selected repos, scores, integration modes, and custom boundaries) and wait for explicit user approval before writing production code.
