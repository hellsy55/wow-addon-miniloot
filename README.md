MiniLoot
==================
Tired of the amount of messages related to looting items, reputation, experience, money, and so forth? If that is the case then this is the addon for you! MiniLoot is designed to summarize these type of messages in concise one-liners.

Features
------------------
- Interface options for easy customization.
- Change how messages and item icons appear.
- Include bag and bank item in the item counter.
- Mark items with appearances you have not yet collected.
- Hide junk items, set filters for what quality of items are shown when soloing, in party or raids.
- Show artifact power as loot instead of the default message.
- Shorten faction names when standing changes.
- Show tooltips when you mouseover links in chat.

Local validation before committing
------------------

After applying an incremental ZIP, preview the working tree with `--worktree`
to include new and uncommitted Lua files. Then stage the intended changes and
run the same checkpoint without `--worktree` to validate the exact staged
commit. Review the staged diff and the validation result before committing.

On Windows, open PowerShell in the MiniLoot checkout. Use an existing Python
3.12 installation and trusted Lua 5.1 interpreter and compiler. Replace the
example paths with the absolute paths on your system. The Lua options may be
omitted when the trusted executables are already on PATH.

```powershell
Set-Location -LiteralPath 'C:\Users\jonat\Desktop\MiniLoot\Github\wow-addon-miniloot'
$python = 'C:\Users\jonat\AppData\Local\Programs\Python\Python312\python.exe'
$lua = 'C:\Tools\Lua51\lua.exe'
$luac = 'C:\Tools\Lua51\luac.exe'

# Optional preview before staging the intended changes in GitHub Desktop
& $python -B scripts/validate_precommit.py --worktree --lua $lua --luac $luac
if ($LASTEXITCODE -ne 0) { throw 'Working tree validation failed' }

# Run after staging, then record the printed BASE:TREE identity
& $python -B scripts/validate_precommit.py --lua $lua --luac $luac
if ($LASTEXITCODE -ne 0) { throw 'Staged validation failed' }

# After staged review and immediately before committing, use the recorded value
& $python -B scripts/validate_precommit.py --verify '<BASE:TREE from the passing run>'
if ($LASTEXITCODE -ne 0) { throw 'Staged content changed; validate and review again' }
```

The checkpoint follows [Validate MiniLoot](.github/workflows/validate.yml).
It verifies both Lua tools, runs the complete Python suite with the real
compiler, exercises addon behavior with Lua 5.1, validates the manifest and Lua
syntax, checks whitespace, and verifies preservation of the checkout and index.
The runner does not stage files, install dependencies, or publish changes.
Any staged change requires a fresh validation and staged review.
Codex also follows the [approval checkpoint](.agents/references/precommit-validation.md).

The shared `MiniLoot.toc` declares the supported interface versions in one
comma-separated list. Its load sequence must be non-empty and reference existing
files with exact capitalization, safe relative paths, and no duplicates.
The known SavedVariables declarations are preserved, including legacy
`MiniLootDB`; an authorized migration must deliberately update the validator's
contract and tests. Personal files in `WTF` are never inspected or rewritten.

Tests use disposable temporary repositories, including local fixture commits,
pushes, merges and configuration. They do not run maintenance against this
checkout or contact the real remotes. Do not invoke `prepare_update.py` as a
validation command. Use `-B` to avoid Python bytecode in the checkout.

GitHub Actions independently checks out the event SHA and logs tool versions.
The validation job runs on relevant pushes to `new-features` and manual
dispatch on that branch. Documentation-only pushes are skipped. The validation
job is independent of the tag-based release workflow.

These checks cover offline behavior, syntax, and manifest structure. Client API
behavior and compatibility with individual WoW builds require in-game testing.

### Quest experience by client build

The addon selects the quest XP source using the exact interface and build
returned by `GetBuildInfo()`. A verified native build uses chat for quest XP.
A verified turn-in build uses `QUEST_TURNED_IN` for quest XP and continues to
process native combat XP. Add a build policy only after collecting an in-game
event trace for a turn-in that awards XP, including the client build and the
native events observed.

No exact build currently has that evidence. The manifest declares these
interfaces, all using native chat plus the turn-in fallback:

| Client family | Interface | Quest XP verification |
| --- | --- | --- |
| Classic Era | `11509` | Unverified |
| WoW Forever | `16001` | Unverified |
| Burning Crusade Classic | `20506` | Unverified |
| Wrath Classic | `30405` | Unverified |
| Cataclysm Classic | `40402` | Unverified |
| Mists Classic | `50504` | Unverified |
| Retail | `120100`, `120105`, `120107` | Unverified |

On an unverified build, every XP-awarding turn-in is sent to the normal output
buffer independently. Native messages are still processed regardless of value,
order, or delay. If the client also reports that same quest reward in chat, the
reward can appear or be counted twice. Neither the XP amount nor the delay is
used to discard a potentially legitimate combat reward.
