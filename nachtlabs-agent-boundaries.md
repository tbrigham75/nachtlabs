# 🛡️ Nachtlabs Agent Boundaries Document

## Purpose
This document defines **what agents CAN and CANNOT access** in the Nachtlabs codebase. This is a lightweight, human-readable guardrail that agents should respect without needing complex permission systems.

---

## ✅ Safe to Access (Agent White-list)

These directories/files are generally safe for agents to read/write:

```
~/projects/nachtlabs/
├── src/
│   ├── components/      # Frontend components — agents can modify
│   ├── hooks/           # Custom hooks — agents can create
│   ├── pages/           # Route pages — agents can generate
│   └── utils/           # Helper functions — agents can write
├── tests/               # Test files — agents should write here
├── docs/                # Documentation — agents can update
├── public/              # Static assets (images, fonts) — read-only
├── scripts/             # Build/deploy scripts — read, maybe modify with approval
└── types/               # TypeScript type definitions — agents can maintain
```

---

## ❌ Forbidden to Access (Agent Black-list)

**NEVER** let agents touch these without explicit human approval:

```
~/projects/nachtlabs/
├── .env*                # Environment files with secrets
├── .git/                # Version control internals
├── node_modules/        # Dependencies — never modify directly
├── .idea/               # IDE configuration
├── .vscode/             # Editor settings
├── dist/                # Build output (generated)
├── build/               # Build artifacts
├── coverage/            # Test coverage reports
├── .coverage*           # Coverage data
├── .npmrc               # npm configuration (may contain auth tokens)
├── .yarnrc              # yarn configuration
├── package-lock.json    # Lock files — regenerate with explicit intent
└── vendor/              # Third-party dependencies if any
```

### Special Cases Requiring Human Approval:

These can be accessed **only** when agents have explicit permission via environment variables or manager approval:

- `./package.json` (adding new dependencies)
- `./tsconfig.json` (changing TypeScript config)
- `./webpack.config.js` or similar build configs
- Any file in the root directory except those explicitly approved

---

## 🧠 Agent Behavior Guidelines

### When agents encounter forbidden paths:
1. **Log a warning** to a dedicated audit log (`nachtlabs-agent-audit.log`)
2. **Request human approval** if proceeding anyway (via manager agent or dashboard)
3. **Default behavior**: skip and continue with other tasks

### Recommended Agent Pattern:

```typescript
// Pseudocode for agent safety checks
function canAccess(filePath: string): boolean {
  const blacklisted = loadForbiddenPaths(); // from .agent-boundaries.md or similar
  if (blacklisted.includes(filePath)) {
    logWarning(`Agent attempted access to restricted path: ${filePath}`);
    return false;
  }
  return true;
}
```

---

## 📋 Implementation Recommendations

### For AI Agents (LangChain, AutoGen, Haystack, etc.):
- Include this boundary list in your system prompt
- Parse the `.agent-boundaries.md` file at startup
- Implement file path validation before any read/write operations

### For Environment Variables:
Consider these toggle flags to enforce boundaries at runtime:

```bash
# Read-only mode (agents can only read files)
export NACHTLABS_AGENT_READ_ONLY=true

# Force staging first (no writes to production)
export NACHTLABS_STAGING_FIRST=true

# Disable file creation entirely
export NACHTLABS_NO_CODE_EXEC=true

# Allow certain directories regardless of blacklist
export NACHTLABS_WHITELIST_PATHS="src/components,src/hooks"
```

---

## 🔄 Update Procedure

To modify these boundaries:
1. Edit this `.agent-boundaries.md` file
2. Run `git add . && git commit -m "Update agent access boundaries"`
3. Restart agents with fresh context (they'll re-read the file)
4. No database migration needed — purely config-based

---

## 🚨 Emergency Override

In production emergencies, use this sequence to grant temporary access:
1. Set `NACHTLABS_EMERGENCY_MODE=true`
2. Specify allowed paths via `NACHTLABS_EMERGENCY_PATHS="/restricted/path"`
3. After 1 hour (or your chosen TTL), unset the emergency flags
4. Generate an incident report explaining why override was used

---

## 📊 Related Files

- `.git/hooks/pre-commit` — additional commit-time guardrails
- `environment/README.md` — env var documentation (if using env var files)
- This file: `.agent-boundaries.md`

---

<!-- project: 192.168.2.160/Tom/workspace -->
