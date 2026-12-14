## Stop & Search Protocol (CopyRepo MCP)

When tasked with building non-trivial functionality:

1. **Classify Requirements:** Separate `CUSTOM` (domain glue/business logic) from `AUDIT` (up to 5 reusable open-source capabilities).
2. **Single Batched Audit:** Invoke `mcp__copyrepo__audit_capabilities` (or `audit_capabilities`) once for all `AUDIT` items (`targets`, `stack`, `allow_agpl=false`, `prefer_docker`, `top_k=3`).
3. **Apply Integration Hierarchy:**
   - **1st choice:** Black-box `Pkg` / `Docker` / `CLI` integration
   - **2nd choice:** Fork / Clone only if core internals must be patched
   - **3rd choice:** Reference pattern only when licensing (`AGPL`) or constraints block reuse
   - Note any `OSV:<n>`, `NO-LIC`, or `Warn:` provider degradation markers.
4. **Plan Gate:** Stop after presenting the Implementation Plan with selected repositories and wait for user confirmation before coding.
