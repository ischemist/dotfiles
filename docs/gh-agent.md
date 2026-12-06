# gh-agent: GitHub access for agents on this Mac

A token someone can copy must never be able to change code. Agents commit, push and open PRs without a touch; merges, CI reruns, cancels and workflow dispatches need a YubiKey touch. Everything acts as Anton's own GitHub user, never a bot.

## Pieces

- **git over SSH** uses the YubiKey PIV key through `yubikey-agent` (see the README). It cannot be copied. `url.insteadOf` sends `https://github.com/ischemist/` and `.../anmorgunov/` remotes over SSH too.
- **`ischemist-agents`** (GitHub App owned by `ischemist`, installed on all its repos): Pull requests and Issues read/write; Contents, Actions, Checks and Statuses read. It cannot push, merge, rerun or dispatch. `gh-agent login everyday` signs in through device flow; the user token (`ghu_`, 8 h) and refresh token stay in `~/.local/state/gh-agent/` (0600). `gh-agent token` prints a valid token, renewing it under a lock.
- **`gh` wrapper** (`~/.local/bin/gh`, first on PATH): every github.com call gets the everyday token, including `gh auth token` and `gh auth status`, which T3 reads. `gh pr merge`, `gh run rerun`, `gh run cancel` and `gh workflow run` are refused with the matching `gh-agent` command. git's HTTPS credential helper hands out the same read-only token.
- **`ischemist-merge`** (Contents, Pull requests and Actions read/write) has no login on this Mac. Its login lives on Anton's work Mac (`orion`), which carries the YubiKey 5C Nano. Here, `gh-agent unlock|merge|rerun|cancel|dispatch|lock|status` are a thin client: one JSON line `{"argv": [...]}` over the tailnet to `remote` in the config, always with `--repo OWNER/NAME` resolved from this checkout; the answer `{"exit", "stdout", "stderr"}` is relayed as is. The work Mac shows the approval window, takes the touch, keeps the merge token in memory and calls GitHub itself. No merge token reaches this Mac.

## Config

`~/.config/gh-agent/config.json` (0600, directory 0700): `everyday_client_id`, `owners` (repos gh-agent and the wrapper cover), `remote` (the approval Mac). A config with `merge_client_id`, `keys` and `recipients` runs the grant daemon locally instead, as on the work Mac; the code and tests for that mode are the same file.

## Agents

Agents run `gh-agent unlock --pr N --as "MODEL"` themselves with an 11-minute timeout and report what it printed; they never ask Anton to type it. If the approval Mac is unreachable they say what is ready and stop.

## Build and test

```sh
swiftc -O -parse-as-library scripts/gh-agent/grant-window.swift -o ~/.local/libexec/gh-agent-window   # only where grants run locally
python3 -I scripts/test-gh-agent.py
~/.local/libexec/gh-agent-window --snapshot ask OUT.png VIBE < request.json   # renders offscreen; never pop a test window on Anton's screen
```

The wrapper, the token credential helper and the SSH rewrites are deployed only where `~/.local/state/gh-agent/everyday.json` exists (`.chezmoiignore.tmpl`, `dot_gitconfig.tmpl`), because without a login they would break gh and HTTPS git. T3 picks up the PATH change after a restart.
