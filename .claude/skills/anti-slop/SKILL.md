---
name: anti-slop
description: Editorial, UI, and code quality rules combining Humanizer, Stop Slop, No Em Dashes, Impeccable, and Deslop. Apply when writing docs, UI copy, or code changes.
---

# Anti-Slop Skill (Writing, Design & Code)

## 1. Writing Rules (Humanizer + Stop Slop + No Em Dashes)
- **Directness**: State the point in the first sentence. Cut throat-clearing intros ("In today's rapidly evolving...", "It's important to note that...").
- **No filler buzzwords**: Avoid *revolutionize*, *supercharge*, *cutting-edge*, *effortless*, *seamless*, *transform your workflow*, *harness the power*, *world-class*, *robust*, *leverage*.
- **Minimize em dashes (`—`)**: Prefer periods, commas, or colons for crisp, readable sentences.
- **Density & rhythm**: Vary sentence length. Every sentence should carry concrete information, a trade-off, or an example.
- **Trust & honesty**: Never invent numbers, benchmarks, or claims. Label illustrative sketches clearly.

## 2. Design Rules (Design Taste + Impeccable + Antislop)
- Flat surfaces, clear hierarchy, single primary typeface (`Geist` + `Geist Mono` for code).
- No gratuitous purple gradients, glowing borders, or decorative card spam.
- Accessible contrast in both Light and Dark modes, plus responsive layouts at `390px`.

## 3. Code Rules (Deslop)
- **Small, scoped changes**: Fix the asked problem; do not refactor unrelated files.
- **Reuse before inventing**: Use existing helpers and standard libraries.
- **Comments explain *why***, never restate obvious code.
- **Verify before done**: Run relevant tests/builds (`go test -race ./...`, `pytest`, `npm run build`).
