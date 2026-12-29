#!/bin/sh
# machine_askpass.sh: ssh runs this (SSH_ASKPASS) for a machine whose password you asked QwO to
# remember. It prints that password, read from the Keychain (service "QwO machine", the account is
# the machine's SSH destination, given as QWO_ASKPASS_ACCOUNT). Only a password prompt is answered:
# anything else (a host key to accept, a key's passphrase) gets nothing, so ssh refuses.
#
# Tests set AI_CONSOLE_SECRETS_DIR: the password is then a file there (include/MachineSecrets.h).
case "$1" in
    *assword*) ;;
    *) exit 1 ;;
esac
[ -n "$QWO_ASKPASS_ACCOUNT" ] || exit 1
if [ -n "$AI_CONSOLE_SECRETS_DIR" ]; then
    f="$AI_CONSOLE_SECRETS_DIR/$(printf %s "$QWO_ASKPASS_ACCOUNT" | shasum -a 256 | cut -d' ' -f1)"
    exec cat -- "$f"
fi
exec /usr/bin/security find-generic-password -s "QwO machine" -a "$QWO_ASKPASS_ACCOUNT" -w
