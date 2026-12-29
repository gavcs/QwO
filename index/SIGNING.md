# Runbook: signing a plugin release

How to sign a plugin release so QwO installs it only from you, and later
updates it only if the same key signed it. One command does the work:
`index/release-plugin.py`. It builds the archive, signs it, checks the
signature and writes the index. You don't edit any JSON.

Your key stays on your Mac. `ssh-keygen` signs there, and only the signature
goes in the index.

## Once: make and back up the key

Use a key just for signing plugins, not the one you use to sign in to servers.
QwO takes only ed25519 keys.

```sh
ssh-keygen -t ed25519 -f ~/.ssh/qwo-plugin-signing -C "QwO plugin signing"
```

Give it a passphrase when it asks. `ssh-keygen` asks for it each time you
sign. The script never sees it.

Then **back up both files** (`~/.ssh/qwo-plugin-signing` and
`~/.ssh/qwo-plugin-signing.pub`) somewhere offline, such as an encrypted USB
stick or your password manager's file storage.

**Don't lose it.** QwO remembers which key signed each plugin. It refuses an
update signed with another key, and the only way past that is for each user to
remove the plugin and install it again. Lose the key and every user has to do
that.

## Each release

The example is the Reverse engineering plugin's 0.3.0: its repo is
`~/Downloads/aiconsole-reverse-engineering`, and on GitHub it's
`gavcs/QwO-Reverse-Engineering`. The Notebook plugin (`gavcs/QwO-Notebook`)
works the same way: put in its folder and its tag. The first time you release
a plugin that isn't in the index yet, the command adds its entry from its
`plugin.json`. Read that entry over before you commit.

### 1. Tag the release and push the tag

`plugin.json` must already say `"version": "0.3.0"` in the commit you tag.

```sh
cd ~/Downloads/aiconsole-reverse-engineering
git tag v0.3.0
git push origin v0.3.0
```

### 2. Run the one command

From QwO's folder:

```sh
cd ~/Downloads/AI-Console
index/release-plugin.py ~/Downloads/aiconsole-reverse-engineering v0.3.0
```

It asks for the key's passphrase. Then it:

- checks that `plugin.json` at the tag says version 0.3.0;
- builds `~/Downloads/qwo-releases/QwO-Reverse-Engineering-0.3.0.tar.gz`
  from the tag;
- signs it with `~/.ssh/qwo-plugin-signing` (give another key as a third
  argument);
- checks the signature the way QwO will, and that it's the same key as the
  plugin's earlier releases;
- writes `index/plugins.json`: your key in the plugin's `signers` (the first
  time only), and the 0.3.0 entry with its download address, SHA-256, size and
  signature;
- prints the commands for steps 3 to 5.

It may ask which QwO versions the plugin works with, for example `>=0.2.3`.
Press Return to keep the previous version's answer. To skip the question, put
`"app": ">=0.2.3"` in the plugin's `plugin.json`, or add `--app '>=0.2.3'`.

Something wrong? Fix it and run the same command again. It replaces the 0.3.0
entry, so you never get two.

### 3. Make the GitHub release

Run the `gh release create …` command it printed. That uploads the archive as
the release's file, which is the file the index points to. Change the
`--notes` text to say what's new. If the release already exists, run the
`gh release upload …` command instead.

Use this file, not GitHub's own "Source code" download. GitHub builds that one
on demand, and its bytes have changed before, so it stops matching the index.

### 4. Check it before it's public

The index isn't public until you push it. First, check the file you uploaded:

```sh
index/release-plugin.py check gavcs.reverse-engineering 0.3.0
```

It downloads the file from the release and checks its size, SHA-256 and
signature, the same way QwO will. It should say "good".

If you also want to see it in QwO: go to **Settings → Plugins → Browse
plugins… → Indexes…** and add your Mac's copy of `index/plugins.json` as an
index. The plugin's install page should say which key signed it, and it
shouldn't say "⚠ Not signed".

### 5. Publish the index

Run the two `git` commands it printed: they commit `index/plugins.json` and
push it. QwO reads the index from `main`, and each copy checks it every 6
hours, so users see the update within 6 hours.

Older versions you never signed can stay in the index. Once the plugin lists
`signers`, QwO won't install them, so new users get the signed one. Anyone
who already has an unsigned version can still update to the signed one, and
from then on QwO remembers your key.

## If something goes wrong

- **"the index lists another key"**: you signed with the wrong key. Run it
  again with the key you used before. Use `--change-key` only if that key is
  lost or stolen (see below).
- **"plugin.json at that tag says version …"**: the tag is on the wrong
  commit, or `plugin.json` wasn't updated. Fix it, then move the tag
  (`git tag -f v0.3.0`, then `git push -f origin v0.3.0`) and run it again.
- **`check` says the SHA-256 doesn't match** (installs would fail): the file
  on the release isn't the one you signed. Run the command again, then
  `gh release upload v0.3.0 ~/Downloads/qwo-releases/QwO-Reverse-Engineering-0.3.0.tar.gz --repo gavcs/QwO-Reverse-Engineering --clobber`,
  then check again.
- **It says the index isn't valid JSON**: someone edited it by hand. Look at
  `git diff index/plugins.json`, fix it or undo it
  (`git checkout -- index/plugins.json`), and run it again.
- **A signed version is broken or unsafe:** don't delete it. Add
  `"withdrawn": "why"` to its entry, and `"security": true` if it's a
  vulnerability. Then release a fixed version (index/README.md, Withdrawing).
- **The key is lost, or someone else has it:** make a new key (see "Once"),
  then release the next version with
  `index/release-plugin.py … --change-key`. That puts the new key in
  `signers` in place of the old one. QwO then tells users the key changed,
  and they have to remove the plugin and install it again. If the key was
  stolen, also withdraw any version you didn't release yourself, with
  `"security": true`.

## Signing an archive you already have

`index/sign.sh ARCHIVE [KEY]` signs a file and only prints the values
(`signers`, `sha256`, `size`, `signature`). That's for an index you keep
yourself. For your own releases, use `release-plugin.py`.
