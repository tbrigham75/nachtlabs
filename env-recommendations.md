# 🧪 Nachtlabs Agent Environment Variables

These environment variables enable runtime control over agent behavior without code changes. Add to your deployment configuration (docker-compose, k8s, or shell startup scripts).

---

## 🔒 Safety Mode Flags (Recommended for Production)

```bash
# Read-only mode: agents can only read files, never write/modify
export NACHTLABS_AGENT_READ_ONLY=true

# Force staging deployments before production
export NACHTLABS_STAGING_FIRST=true

# Disable all code execution (agents request human approval for writes)
export NACHTLABS_NO_CODE_EXEC=true
```

---

## 🛡️ Guardrail Enforcement

```bash
# Enforce .git/hooks/pre-commit hook automatically
export NACHTLABS_ENFORCE_PRE_COMMIT=true

# Log agent actions to audit file
export NACHTLABS_AUDIT_LOG="/var/log/nachtlabs-agent-audit.log"

# Warn on restricted path access (set to 1 for verbose warnings)
export NACHTLABS_STRICT_BOUNDARIES=1
```

---

## 🔄 Circuit Breaker Configuration

```bash
# Maximum errors before pausing agent operations
export NACHTLABS_MAX_ERRORS_BEFORE_PAUSE=5

# Pause duration in seconds after threshold hit
export NACHTLABS_PAUSE_DURATION=300  # 5 minutes

# Hallucination sensitivity (1-10, where 10 is most strict)
export NACHTLABS_HALLUCINATION_THRESHOLD=7
```

---

## 💰 Model Orchestration Settings

```bash
# Small model for routine tasks (e.g., code generation)
export NACHTLABS_SMALL_MODEL="qwen3.5:1.8b"

# Medium model for architecture work
export NACHTLABS_MEDIUM_MODEL="qwen3.5:7b"

# Large model for complex reasoning
export NACHTLABS_LARGE_MODEL="qwen3.5:9b"

# Default model (falls back to this when none specified)
export NACHTLABS_DEFAULT_MODEL="qwen3.5:9b"
```

---

## ⏱️ Resource Limits

```bash
# Maximum concurrent agent tasks
export NACHTLABS_MAX_CONCURRENT_AGENTS=3

# Timeout per task in seconds
export NACHTLABS_TASK_TIMEOUT=1800  # 30 minutes

# Token budget per generation (tokens, not characters)
export NACHTLABS_TOKEN_BUDGET=4096
```

---

## 📋 Quick Deploy Snippet

Add these to your deployment config:

### Docker Compose Example:
```yaml
services:
  nachtlabs-worker:
    environment:
      - NACHTLABS_AGENT_READ_ONLY=${NACHTLABS_AGENT_READ_ONLY:-false}
      - NACHTLABS_STAGING_FIRST=${NACHTLABS_STAGING_FIRST:-true}
      - NACHTLABS_NO_CODE_EXEC=${NACHTLABS_NO_CODE_EXEC:-false}
```

### Shell Startup Script:
```bash
#!/bin/bash
# Add to your project startup script or .env file:

# Nachtlabs Agent Guardrails
NACHTLABS_AGENT_READ_ONLY=false        # Change to true in production
NACHTLABS_STAGING_FIRST=true           # Always deploy to staging first
NACHTLABS_NO_CODE_EXEC=false           # Enable during agent experimentation

echo "✅ Nachtlabs environment initialized with guardrails"
```

---

## 🚨 Emergency Override (Use Sparingly!)

```bash
# Temporarily disable all guardrails for emergency access
export NACHTLABS_EMERGENCY_MODE=true
export NACHTLABS_WHITELIST_PATHS="/specific/path/to/override"

# Always unset after emergency:
unset NACHTLABS_EMERGENCY_MODE
```

---

## 📊 Monitoring Variables

```bash
# Enable agent activity metrics (requires Prometheus or similar)
export NACHTLABS_ENABLE_METRICS=true

# Audit log retention days
export NACHTLABS_AUDIT_RETENTION=90

# Log level for agent operations
export NACHTLABS_LOG_LEVEL="info"  # debug|info|warn|error
```

---

## 💡 Default Production Configuration

This is what I recommend for production deployments:

```bash
NACHTLABS_AGENT_READ_ONLY=true
NACHTLABS_STAGING_FIRST=true
NACHTLABS_NO_CODE_EXEC=false        # Keep some write capability but with approval
NACHTLABS_ENFORCE_PRE_COMMIT=true
NACHTLABS_MAX_ERRORS_BEFORE_PAUSE=3
NACHTLABS_TOKEN_BUDGET=2048         # Smaller budget = faster failure detection
```

---

## 🧪 Development Configuration

For active development/experimentation:

```bash
NACHTLABS_AGENT_READ_ONLY=false     # Full exploration mode
NACHTLABS_STAGING_FIRST=false       # Direct production feedback acceptable in dev
NACHTLABS_NO_CODE_EXEC=false        # Free experimentation
NACHTLABS_LOG_LEVEL="debug"         # Debug logging for troubleshooting
```

---

## 🔗 Related Files

- `.git/hooks/pre-commit` — Commit-time guardrails
- `.agent-boundaries.md` — File-level access boundaries
- This file: `env-recommendations.md`

---

<!-- project: 192.168.2.160/Tom/workspace -->
