#pragma once
// Signing in to an SSH machine with a password you typed in QwO (the machine form, or Sign in →
// With a password…). ssh itself opens the connection the machines tools then use (kept in
// commands::sshControlDir() for 4 hours after its last use, as Sign in in Terminal does). The
// password reaches ssh through SSH_ASKPASS: a script that reads it once from a socket only you can
// open (in that 0700 folder), served once and closed. It's never written to a file, a command line
// or an environment variable, and isn't kept once ssh has it (unless you ask for the Keychain).
//
// Host keys: only ones you already trust (StrictHostKeyChecking=yes). For a machine this Mac hasn't
// met, hostKeys() reads its keys (ssh-keyscan) to show you their fingerprints, and trust() adds the
// ones you said yes to to ~/.ssh/known_hosts, so the sign-in after uses exactly those.
#include <QObject>
#include <QString>
#include <QStringList>
#include <functional>

namespace machines {

struct SignInResult {
    bool ok = false;
    bool unknownHostKey = false;   // this Mac doesn't trust the machine's host key yet
    QString why;                   // what went wrong, as ssh said it (plain)
};

void signInWithPassword(QObject *context, const QString &destination, const QString &key, const QString &password,
                        std::function<void(const SignInResult &)> done);

struct HostKeys {
    QStringList lines;             // as ssh-keyscan gives them, for known_hosts
    QStringList fingerprints;      // "SHA256:… (ED25519)", to show
    QString why;                   // when none could be read
};
HostKeys hostKeys(const QString &destination);
bool trust(const HostKeys &keys, QString *error);

// The host and port of an SSH destination (ssh://user@host:port, user@host, host).
void hostAndPort(const QString &destination, QString *host, int *port);

} // namespace machines
