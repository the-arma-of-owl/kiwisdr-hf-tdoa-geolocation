# CLAUDE.md

All instructions for this repo are in **[AGENTS.md](AGENTS.md)** — read it first.

In short:
- First `bin/grgn doctor` (`--fix` on warnings), then `bin/grgn test`.
- Benchmark before/after any algorithm change (`bin/grgn bench --tag ...`); changes that make it worse stay off by default.
- At most 6 KiwiSDRs per measurement; never locate private individuals or pirate/hobby operators; report error + 95 % region.
- Answer in the user's language; no AI signatures in commits; never push unless the maintainer asks.
- MCP tools are ready via `.mcp.json` (`bin/grgn mcp`).
