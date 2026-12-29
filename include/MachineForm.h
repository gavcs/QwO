#pragma once
// The form for adding an SSH machine to a chat (Machines → Add a machine… → Another machine over
// SSH… / A Windows machine over SSH…): its address in parts (user, address, port) or in one line,
// a key file, and a password: used at once to sign in and never saved, unless you tick
// "Remember it in the Keychain" (include/MachineSecrets.h).
#include <QJsonObject>
#include <QString>

class QWidget;

struct MachineFormResult {
    QJsonObject machine;      // {"name", "transport": "ssh", "host", "key"?, "shell"?}, for machines.json
    QString password;         // "" = none typed; held only until the sign-in has it
    bool remember = false;    // keep the password in the Keychain (once a sign-in with it worked)
    // What the form had, to open it again as it was (with `password` and `remember`), and what went
    // wrong last time, shown at its top.
    struct Typed {
        QString address, user, line, key;
        int port = 22;
    } typed;
    QString problem;
};

// Shows the form, filled from *out if it was shown before; false if you cancelled. The machine's
// name is its address, with a port other than 22 (box:2222).
bool askMachine(QWidget *parent, bool windows, MachineFormResult *out);

// The destination the form's parts make: user@address:port, as ssh takes it (ssh://… with a port).
QString machineDestination(const QString &user, const QString &address, int port);
