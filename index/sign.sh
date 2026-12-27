#!/bin/sh
# sign.sh — sign a plugin release for QwO's plugin index, with your own SSH key.
#
#   index/sign.sh ARCHIVE [KEY]
#
# ARCHIVE is the file the index lists as the version's `url` (download it from where the index
# points, so it is byte for byte what QwO will get). KEY is your SSH private key (default
# ~/.ssh/id_ed25519); it must be ed25519. Prints what goes in the index: the plugin's `signers`
# line (once) and this version's `signature`, `sha256` and `size`. Nothing is sent anywhere.
set -eu
archive="${1:?usage: index/sign.sh ARCHIVE [KEY]}"
key="${2:-$HOME/.ssh/id_ed25519}"
[ -f "$archive" ] || { echo "sign.sh: no such file: $archive" >&2; exit 1; }
[ -f "$key.pub" ] || { echo "sign.sh: no public key next to $key ($key.pub)" >&2; exit 1; }
case "$(cut -d' ' -f1 "$key.pub")" in
    ssh-ed25519|sk-ssh-ed25519@openssh.com) ;;
    *) echo "sign.sh: $key is not an ed25519 key (QwO takes only those)" >&2; exit 1 ;;
esac
sig="$(mktemp -d)/$(basename "$archive")"
cp "$archive" "$sig"
ssh-keygen -Y sign -q -f "$key" -n qwo-plugin "$sig"
python3 - "$key.pub" "$sig.sig" "$archive" <<'PY'
import hashlib, json, os, sys
pub, sig, archive = sys.argv[1:]
data = open(archive, "rb").read()
print("The plugin's entry (once):")
print('  "signers": ' + json.dumps([" ".join(open(pub).read().split()[:2])]) + ",")
print("This version:")
print('  "sha256": ' + json.dumps(hashlib.sha256(data).hexdigest()) + ",")
print('  "size": ' + str(len(data)) + ",")
print('  "signature": ' + json.dumps(open(sig).read()))
PY
