# QwO roadmap

The releases ahead, in order. Each has its own living plan in this folder once work on it starts
(steps 1 → 1.1 → 1.1.1, edited as the work goes on). `[x]` done · `[ ]` to do · `[~]` changed or dropped.

| Release | What it's about | Plan |
|---|---|---|
| 0.2.0 | First release from CI: plugins, the plugin index, the QwO name | released |
| 0.2.1 | App updates; Settings → Plugins fixes | [0.2.1.md](0.2.1.md) (released as a draft; you publish) |
| 0.2.2 | The first real self-update; sandbox GUI apps; per-host network scope; in-app popups | released ([0.2.2.md](0.2.2.md)) |
| **0.2.3** | **Next.** Machines for every model (this Mac, and others over SSH or WinRM); plugin signing; MCP tool pinning | [0.2.3.md](0.2.3.md) |
| 0.3.0 | The UI release: Settings in the main window, scaling, resizable sidebars, smooth transitions | [0.3.0.md](0.3.0.md) |
| 0.3.1 | Projects: chats grouped around a folder, with instructions and notes every model shares, model switches that keep the thread, and the context inspector | [0.3.1.md](0.3.1.md) (proposed) |
| 0.3.x / 0.4.0 | Plugin API 1.0; the Windows and macOS VM plugins | not started |
| 0.4.x – 0.9.x | The backlog and the research ideas below: all of them, before 1.0 | see below |
| 1.0.0 | Everything above, and a Linux version (Windows later) | [1.0.0.md](1.0.0.md) |

**1.0 is everything planned** (from you, 2026-12-28): the base work, the backlog, the research ideas
below and Linux, all before 1.0.0. You'll start working on a project of your own with QwO once 1.0 is out.

**Base work first** (from you, 2026-12-26): the releases up to 0.3.1 make the work easier to do (tools, machines, trust, the UI, projects). Features that start work by themselves (shadow-run approvals with snapshot undo, the overnight queue and quota routing) come in 0.4.0 or later, once the tools they rely on are in place.

## The backlog (pinned 2026-12-22)

Every idea pinned on 2026-12-22, all before 1.0. Where one is also a research idea (below), it's
planned with it. Agreed order for the rest: 7 and 8 with 5, then 9, then 11.

| # | Idea | Where it stands |
|---|---|---|
| 1 | Tools that act, with approvals (Allow once, Always for this chat, Deny), and a sandboxed code runner | Done (0.1.0 to 0.2.2) |
| 2 | Edit and resend, regenerate (optionally with another model), branch a chat from any message | To do (0.4.x or later) |
| 3 | Full-text search inside chats (the sidebar matches only titles); export to Markdown and PDF | To do (0.4.x or later) |
| 4 | Projects: a folder, instructions, files, MCP servers and workers its chats inherit | 0.3.1 |
| 5 | macOS notifications and a Dock badge when long replies, runs or worker jobs finish | With 7 and 8 (research idea 2) |
| 6 | Drag and paste images; a prompt library and slash commands; a ⌘K command palette; a usage history chart | Partly there (images, plugins' slash commands); the rest to do |
| 7 | Quota-aware routing: workers picked by what's left of each plan's windows | Research idea 2 |
| 8 | An overnight job queue that survives restarts, timed around plan resets, with a morning report | Research idea 2 |
| 9 | Privacy routing: sensitive chats and files only ever go to local models, enforced | Research idea 6 |
| 10 | Cross-model checking: one question to several models, disagreements flagged; cross-vendor review of workers' output | With research idea 3 |
| 11 | Reverse-engineering workbench: Ghidra and HexStrike panels, write-back renames, a findings notebook across chats | Mostly done as plugins (RE, and Findings, separate); research ideas 7 and 8 go with it |
| 12 | Replay a saved chat on another model and diff the results | To do (0.4.x or later) |

## What makes QwO unique: the research (2026-12-24)

[docs/research/ai-app-complaints-and-gaps.md](../research/ai-app-complaints-and-gaps.md) gathers what
people complain about most in AI chat apps, coding agents, MCP, sandboxes and security work, and what
no product has solved. Its main finding: the loudest complaints are about failures people can't see
(quotas that shrink, agents claiming they're done, side effects nothing can undo, tools that change
after you approved them). QwO owns the sandbox, sees every vendor's quota and routes every message, so
it can promise **receipts**: what happened, what it cost, where the data went, and the evidence.

Its ideas, ranked, and where each could go (proposed; decided when the release is planned):

| # | Idea | Plugin or core | Proposed release |
|---|---|---|---|
| 1 | **Shadow-run approvals with snapshot undo**: run a command in a copy-on-write clone first, show its effects on the approval card, keep the snapshot for one-click undo; an audit log comes with it | Core | 0.4.0 or later, after the base work; before the overnight queue (which is only safe with it) |
| 2 | **Quota router + overnight queue + drift detector** (backlog 7 and 8, with notifications, 5); the queue never answers an approval itself; several accounts per vendor | Core; drift detector as a plugin | 0.4.0 or later, after 1 |
| 3 | **Receipts plugin**: re-run tests independently, flag edited tests; RE findings saved only with their command, output and sandbox, hash-chained; a coverage checklist ticked by evidence | Plugin | With cross-model checking (backlog 10) |
| 4 | **Engagement scope enforced in code** (the host checks every tool call against hosts, ranges and binaries) **+ a "trifecta" meter** (untrusted input, secrets and a way out, all at once) | Plugin declares, host enforces | Builds on 0.2.2's per-host network scope |
| 5 | **MCP tool pinning**: pin each server's tool definitions, show a diff and block on change; quarantine a repo's `mcp.json`; run stdio servers in boxes | Core; scanners as plugins | 0.2.3 (with plugin signing) |
| 6 | **Enforced privacy zones** + a log of where each message went + local tokenizing of identifiers | Core; redactors as plugins | Backlog 9 |
| 7 | Malware detonation profile on the x86, Wine and Kali boxes | Plugin | With the RE plugin |
| 8 | Refusal-aware routing: retry a refused security task on a local model | Plugin | With the RE plugin |
| 9 | Context inspector (what each turn sent, what was cut); paged RE tool output and tool-group toggles | Core; paging in the RE plugin | Inspector: 0.3.1 (Projects); paging with the RE plugin |
| 10–13 | Parallel-agent integrator, history import, cross-review, user-owned memory | Plugins | Crowded fields: for completeness, not to lead with; memory (13) comes as a project's shared notes in 0.3.1 |

Already crowded (don't lead with them): quota meters, side-by-side model comparison, portable memory,
front ends for parallel agents, redaction proxies. Unsolved by anyone, so QwO shouldn't claim it:
resistance to prompt injection, local-model accuracy on large binaries.

## Checks to do (not tied to a release)

- [ ] On the VM: GhidraMCP (reached over ssh on local :18089) and HexStrike (:8888) listen only on the
      VM's localhost, not 0.0.0.0 or the Tailscale interface (an audit found GhidraMCP open this way)
- [ ] The RE plugin marks output from analysed binaries as untrusted (injection through crafted binaries
      is documented)
