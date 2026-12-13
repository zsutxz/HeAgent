# Domain Docs

How the engineering skills should consume this repo's domain documentation when exploring the codebase.

## Before exploring, read these

- **`docs/GLOSSARY.md`**: project domain terminology and terms to avoid.
- **`docs/decisions/`**: approved Architecture Decision Records (`adr-<4-digit>-<decision-slug>.md`, indexed in `docs/decisions/README.md`). Read ADRs that touch the area you're about to work in.

If a relevant ADR doesn't exist yet, **proceed silently**. Don't flag its absence; don't suggest creating one upfront. New ADRs must follow the bar and naming convention in `docs/decisions/README.md` (`adr-000N-<slug>.md`, one-section Context / Decision / Why citing plan and commit).

## File structure

Single-context repo (existing HeAgent layout):

```
/
├── docs/
│   ├── GLOSSARY.md
│   └── decisions/
│       ├── README.md
│       ├── adr-0001-benchmark-regression-gate.md
│       └── ...
└── src/
```

## Use the glossary's vocabulary

When your output names a domain concept (in a ticket title, a refactor proposal, a hypothesis, a test name), use the term as defined in `docs/GLOSSARY.md`. Don't drift to synonyms the glossary explicitly avoids (`_Avoid_`).

If the concept you need isn't in the glossary yet, that's a signal: either you're inventing language the project doesn't use (reconsider) or there's a real gap (note it for `/domain-modeling`).

## Flag ADR conflicts

If your output contradicts an existing ADR in `docs/decisions/`, surface it explicitly rather than silently overriding:

> _Contradicts ADR-0004 (WS TLS install-time trust), but worth reopening because…_
