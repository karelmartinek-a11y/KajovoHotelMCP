# Voice memory impact matrix

Current transport/invalidation changes and validation are specified in [Lístečky integration impact matrix](listecky-integration-impact-matrix.md). Public HTTP schemas, UI, shared database and the portable Voice Core boundary stay compatible.

| Category | Action |
|---|---|
| Production source | Update API models, services, sideband and host UI; portable lifecycle only. |
| Tests | Add API, curator, protocol, migration and real-API browser coverage; retain existing assertions. |
| Gates/workflows | Add memory browser/migration coverage to existing gates; keep jobs and deploy chain. |
| Current documentation | Update voice, API and testing contracts; add voice-memory.md. |
| Comments and examples | Synchronize voice capability descriptions and safe error logging boundaries. |
| Instructions | Update AGENTS.md host capability boundary. |
| Fixtures and selectors | Add isolated memory fixtures and accessible Czech UI. |
| Build/generated/runtime | Regenerate OpenAPI/client; verify production images and PostgreSQL. |
