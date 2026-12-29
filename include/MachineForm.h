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
};

// Shows the form; false if you cancelled.
bool askMachine(QWidget *parent, bool windows, MachineFormResult *out);

// The destination the form's parts make: user@address:port, as ssh takes it (ssh://… with a port).
QString machineDestination(const QString &user, const QString &address, int port);
