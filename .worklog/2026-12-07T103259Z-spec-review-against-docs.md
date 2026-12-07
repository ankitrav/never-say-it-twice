**Their words:**

[pasted: their brief for this session, about 30 lines. It names the hackathon and deadline and says SPEC.md is a draft to challenge. It asks me to read CLAUDE.md, SPEC.md, try-plugin and check in full, then, before any code: (1) check SPEC.md against the current Claude Code hooks and plugin docs (hook event names, where additionalContext works, PreToolUse deny output, hooks/hooks.json with ${CLAUDE_PLUGIN_ROOT}, .claude/rules paths: frontmatter), and (2) name the 3 weakest points of the design against the six jobs and what to do instead, kept short. Working rules: they make the design calls; I lay out options and recommend one; small steps; tests first for the redactor; commit after each working step; never rebase, squash or force-push; Python 3.9 stdlib only; hooks fast and never break Claude Code; never write a secret; no client code or data; keep the work log as CLAUDE.md says.]

(Before that they also ran /theme three times. Those were local commands, not messages to me.)

**What I did:**
- I read CLAUDE.md, SPEC.md, try-plugin, check, the plugin and marketplace manifests, and the original challenge README from git history.
- I sent a helper agent (claude-code-guide) to check the official hooks, plugin and memory docs. It reported back: PostToolUseFailure exists and Bash failures go there, not to PostToolUse. additionalContext works on every event the spec uses (capped at 10k characters). PreToolUse deny uses hookSpecificOutput.permissionDecision and permissionDecisionReason. hooks/hooks.json needs a top-level "hooks" wrapper. bin/ is on the Bash PATH, but CLAUDE_PLUGIN_ROOT is not in the Bash tool's environment. Path-scoped rules load on Read, Write or Edit of a matching file, not at start. It said it read only parts of the long pages.
- I wrote up where the spec is wrong or risky, plus the 3 weakest design points with options and a recommendation for each. I wrote no code, changed no design files and made no commit.

**Files changed:** `.worklog/2026-12-07T103259Z-spec-review-against-docs.md`

**Where it stands:** Waiting for them to choose which changes to make before we build.
