#pragma once
// Machines' passwords, when you ask QwO to remember one (the SSH machine form's "Remember it in
// the Keychain"). Kept by the system's own secret store, never in QwO's files: on macOS the
// Keychain (service "QwO machine", the account is the machine's SSH destination). The machines
// server reads one through python/machine_askpass.sh, which ssh runs (SSH_ASKPASS).
//
// One small interface, so the Linux and Windows ports swap the store only: the Secret Service
// (secret-tool / libsecret) on Linux, Credential Manager on Windows (docs/plans/1.0.0.md).
//
// Tests set AI_CONSOLE_SECRETS_DIR: then each password is a 0600 file there instead (the real
// Keychain is never touched by them), and machine_askpass.sh reads it from there too.
#include <QString>

namespace secrets {

inline const char *kService = "QwO machine";

bool save(const QString &account, const QString &password, QString *error = nullptr);
bool has(const QString &account);
bool forget(const QString &account);

} // namespace secrets
