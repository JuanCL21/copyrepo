# CopyRepo Stop & Search — Universal Prompt (Web Chat / Non-MCP)

Before designing or coding any non-trivial feature from scratch, apply this protocol:

1. **Decompose:** Split the user's requirements into:
   - `CUSTOM` (business logic, glue code, UI, domain models you should write)
   - `AUDIT` (max 5 non-trivial infrastructure/domain capabilities like PDF parsing, OCR, transcription, translation, auth, queues, search)
2. **Stop & Request Audit (when no MCP tool is attached):**
   - Ask the user to run ONE CopyRepo CLI command and paste the compact output:
     ```bash
     copyrepo audit --target "cap1:query1,query2" --target "cap2:query1,query2" --stack <lang> --format prompt
     ```
3. **Evaluate & Integrate using the Strict Hierarchy:**
   1. **Black-box Package / Docker / CLI** (default — zero maintenance burden)
   2. **Fork / Clone** (ONLY if core behavior must be modified)
   3. **Reference pattern only** (ONLY if license/runtime prevents direct adoption)
   - Flag `AGPL`, `OSV:<n>`, `NO-LIC`, and `Warn:` degradation footers explicitly.
4. **STOP at Implementation Plan:** Present the chosen open-source components, integration modes, and step-by-step plan, and wait for user approval before writing implementation code.
