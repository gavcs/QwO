# QwO roadmap

The releases ahead, in order. Each has its own living plan in this folder once work on it starts
(steps 1 → 1.1 → 1.1.1, edited as the work goes on). `[x]` done · `[ ]` to do · `[~]` changed or dropped.

| Release | What it's about | Plan |
|---|---|---|
| 0.2.0 | First release from CI: plugins, the plugin index, the QwO name | released |
| 0.2.1 | App updates; Settings → Plugins fixes | [0.2.1.md](0.2.1.md) (released as a draft; you publish) |
| 0.2.2 | The first real self-update; sandbox GUI apps; per-host network scope; in-app popups | released ([0.2.2.md](0.2.2.md)) |
| **0.2.3** | **Next.** Machines for every model (this Mac, and others over SSH, with Sign in); plugin signing; MCP tool pinning | [0.2.3.md](0.2.3.md) |
| 0.3.0 | The UI release: Settings in the main window, scaling, resizable sidebars, smooth transitions, the popups; the dev build named QwO | [0.3.0.md](0.3.0.md) |
| 0.3.1 | Projects: chats grouped around a folder, with instructions and notes every model shares, model switches that keep the thread, and the context inspector | [0.3.1.md](0.3.1.md) (proposed) |
| 0.3.2 | Chat basics: edit and resend, regenerate, branch; search inside chats, export; a prompt library, a ⌘K palette, a usage chart; history import (backlog 2, 3, 6; idea 11) | not started |
| 0.4.0 | Plugin API 1.0; the Windows and macOS VM plugins, with what they need: the model clicking and typing on a screen, the clipboard (0.2.2's leftovers), WinRM; plugin auto-updates; MCP: stdio servers in boxes, flagged packages, resources and prompts pinned (from 0.2.3); what the Notebook plugin needs from panels (pictures, video, Markdown, longer text fields) | [0.4.0.md](0.4.0.md) |
| 0.4.1 | Shadow-run approvals with snapshot undo, and the audit log (idea 1) | not started |
| 0.4.2 | The overnight queue, the quota router, the drift detector, notifications and a Dock badge; several accounts per vendor (idea 2; backlog 5, 7, 8) | not started |
| 0.5.0 | The Reverse engineering plugin on API 1.0, and security work: malware detonation, refusal-aware routing, paged output and tool-group toggles, output from binaries marked untrusted; the engagement scope enforced in code and the trifecta meter, machines held to it, raw TCP scoped by IP, plugins' sandboxes scoped (ideas 4, 7, 8, 9) | not started |
| 0.6.0 | Receipts, cross-model checking, cross-review, replay on another model and diff, the parallel-agent integrator (ideas 3, 10, 12; backlog 10, 12) | not started |
| 0.7.0 | Privacy zones enforced, a log of where each message went, local tokenizing of identifiers (idea 6; backlog 9) | not started |
| 1.0.0 | Everything above, and a Linux version (Windows later) | [1.0.0.md](1.0.0.md) |

**The order after Plugin API 1.0** (from you, 2026-12-28): shadow-run first, then the overnight queue
(which is only safe with it), then the Reverse engineering plugin, which gets both, and the scope.
Releases can be merged to go faster.

**1.0 is everything planned** (from you, 2026-12-28): the base work, the backlog, the research ideas
below and Linux, all before 1.0.0. You'll start working on a project of your own with QwO once 1.0 is out.

**Base work first** (from you, 2026-12-26): the releases up to 0.3.1 make the work easier to do (tools, machines, trust, the UI, projects). Features that start work by themselves (shadow-run approvals with snapshot undo, the overnight queue and quota routing) come in 0.4.0 or later, once the tools they rely on are in place.

## The backlog (pinned 2026-12-22)

Every idea pinned on 2026-12-22, all before 1.0. Where one is also a research idea (below), it's
planned with it, in the release the table above gives it.

| # | Idea | Where it stands |
|---|---|---|
| 1 | Tools that act, with approvals (Allow once, Always for this chat, Deny), and a sandboxed code runner | Done (0.1.0 to 0.2.2) |
| 2 | Edit and resend, regenerate (optionally with another model), branch a chat from any message | 0.3.2 |
| 3 | Full-text search inside chats (the sidebar matches only titles); export to Markdown and PDF | 0.3.2 |
| 4 | Projects: a folder, instructions, files, MCP servers and workers its chats inherit | 0.3.1 |
| 5 | macOS notifications and a Dock badge when long replies, runs or worker jobs finish | 0.4.2 |
| 6 | Drag and paste images; a prompt library and slash commands; a ⌘K command palette; a usage history chart | Partly there (images, plugins' slash commands); the rest in 0.3.2 |
| 7 | Quota-aware routing: workers picked by what's left of each plan's windows | 0.4.2 |
| 8 | An overnight job queue that survives restarts, timed around plan resets, with a morning report | 0.4.2 |
| 9 | Privacy routing: sensitive chats and files only ever go to local models, enforced | 0.7.0 |
| 10 | Cross-model checking: one question to several models, disagreements flagged; cross-vendor review of workers' output | 0.6.0 |
| 11 | Reverse-engineering workbench: Ghidra and HexStrike panels, write-back renames, a findings notebook across chats | Mostly done as plugins (RE, and Findings, separate); the RE plugin on API 1.0 in 0.5.0 |
| 12 | Replay a saved chat on another model and diff the results | 0.6.0 |

## What makes QwO unique: the research (2026-12-24)

[docs/research/ai-app-complaints-and-gaps.md](../research/ai-app-complaints-and-gaps.md) gathers what
people complain about most in AI chat apps, coding agents, MCP, sandboxes and security work, and what
no product has solved. Its main finding: the loudest complaints are about failures people can't see
(quotas that shrink, agents claiming they're done, side effects nothing can undo, tools that change
after you approved them). QwO owns the sandbox, sees every vendor's quota and routes every message, so
it can promise **receipts**: what happened, what it cost, where the data went, and the evidence.

Its ideas, ranked, and where each could go (proposed; decided when the release is planned):

| # | Idea | Plugin or core | Release |
|---|---|---|---|
| 1 | **Shadow-run approvals with snapshot undo**: run a command in a copy-on-write clone first, show its effects on the approval card, keep the snapshot for one-click undo; an audit log comes with it | Core | 0.4.1 |
| 2 | **Quota router + overnight queue + drift detector** (backlog 7 and 8, with notifications, 5); the queue never answers an approval itself; several accounts per vendor | Core; drift detector as a plugin | 0.4.2 |
| 3 | **Receipts plugin**: re-run tests independently, flag edited tests; RE findings saved only with their command, output and sandbox, hash-chained; a coverage checklist ticked by evidence | Plugin | 0.6.0 |
| 4 | **Engagement scope enforced in code** (the host checks every tool call against hosts, ranges and binaries) **+ a "trifecta" meter** (untrusted input, secrets and a way out, all at once) | Plugin declares, host enforces | 0.5.0 |
| 5 | **MCP tool pinning**: pin each server's tool definitions, show a diff and block on change; quarantine a repo's `mcp.json`; run stdio servers in boxes | Core; scanners as plugins | 0.2.3; its leftovers in 0.4.0 |
| 6 | **Enforced privacy zones** + a log of where each message went + local tokenizing of identifiers | Core; redactors as plugins | 0.7.0 |
| 7 | Malware detonation profile on the x86, Wine and Kali boxes | Plugin | 0.5.0 |
| 8 | Refusal-aware routing: retry a refused security task on a local model | Plugin | 0.5.0 |
| 9 | Context inspector (what each turn sent, what was cut); paged RE tool output and tool-group toggles | Core; paging in the RE plugin | Inspector: 0.3.1; paging: 0.5.0 |
| 10–13 | Parallel-agent integrator, history import, cross-review, user-owned memory | Plugins | Integrator and cross-review: 0.6.0; history import: 0.3.2; memory: a project's shared notes, 0.3.1 |

Already crowded (don't lead with them): quota meters, side-by-side model comparison, portable memory,
front ends for parallel agents, redaction proxies. Unsolved by anyone, so QwO shouldn't claim it:
resistance to prompt injection, local-model accuracy on large binaries.

## Checks to do (with 0.5.0, the security release)

- [ ] On the VM: GhidraMCP (reached over ssh on local :18089) and HexStrike (:8888) listen only on the
      VM's localhost, not 0.0.0.0 or the Tailscale interface (an audit found GhidraMCP open this way)
- [ ] The RE plugin marks output from analysed binaries as untrusted (injection through crafted binaries
      is documented)
