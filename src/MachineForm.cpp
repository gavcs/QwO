#include "MachineForm.h"
#include "McpServers.h"
#include "Popup.h"

#include <QCheckBox>
#include <QDialog>
#include <QDialogButtonBox>
#include <QDir>
#include <QFileDialog>
#include <QFileInfo>
#include <QFormLayout>
#include <QHBoxLayout>
#include <QLabel>
#include <QLineEdit>
#include <QPushButton>
#include <QRegularExpression>
#include <QSpinBox>
#include <QVBoxLayout>

QString machineDestination(const QString &user, const QString &address, int port) {
    QString host = address.trimmed();
    if (host.contains(':') && !host.startsWith('['))
        host = '[' + host + ']';                     // (an IPv6 address)
    QString d = (user.trimmed().isEmpty() ? QString() : user.trimmed() + '@') + host;
    if (port != 22)
        d += ':' + QString::number(port);
    return commands::sshDestination(d);
}

bool askMachine(QWidget *parent, bool windows, MachineFormResult *out) {
    QDialog dlg(parent);
    dlg.setWindowTitle(windows ? "A Windows machine over SSH" : "A machine over SSH");
    auto *intro = new QLabel(windows
        ? "Windows 10 and later have an OpenSSH server you can turn on; its commands run in PowerShell. "
          "Not sandboxed: each action the model takes there asks you first."
        : "Not sandboxed: each action the model takes there asks you first. Your own ssh signs in: your keys "
          "and agent, a key file, or a password.");
    intro->setWordWrap(true);

    auto *address = new QLineEdit;
    address->setObjectName("machineAddress");
    address->setPlaceholderText("an IP address or a host name");
    auto *user = new QLineEdit;
    user->setObjectName("machineUser");
    user->setPlaceholderText("optional: else the one your SSH config gives, or yours");
    auto *port = new QSpinBox;
    port->setObjectName("machinePort");
    port->setRange(1, 65535);
    port->setValue(22);
    auto *line = new QLineEdit;
    line->setObjectName("machineLine");
    line->setPlaceholderText("or all in one: user@host:port, or a name from your SSH config");

    auto *key = new QLineEdit;
    key->setObjectName("machineKey");
    key->setPlaceholderText("optional: a private key file (QwO gives ssh its path, never reads it)");
    auto *choose = new QPushButton("Choose…");
    QObject::connect(choose, &QPushButton::clicked, &dlg, [&dlg, key] {
        const QString f = QFileDialog::getOpenFileName(&dlg, "A private key", QDir::homePath() + "/.ssh");
        if (!f.isEmpty())
            key->setText(f);
    });
    auto *keyRow = new QHBoxLayout;
    keyRow->addWidget(key, 1);
    keyRow->addWidget(choose);

    auto *password = new QLineEdit;
    password->setObjectName("machinePassword");
    password->setEchoMode(QLineEdit::Password);
    password->setPlaceholderText("optional: signs in now, then it's forgotten");
    auto *remember = new QCheckBox("Remember it in the Keychain");
    remember->setObjectName("machineRemember");
    remember->setEnabled(false);
    remember->setToolTip("Kept in your macOS Keychain, not in QwO's files, once a sign-in with it worked; the "
                         "machines tools then sign in with it when they need to. Off: you type it again when the "
                         "connection has closed (4 hours after its last use).");
    QObject::connect(password, &QLineEdit::textChanged, remember, [remember](const QString &t) {
        remember->setEnabled(!t.isEmpty());
        if (t.isEmpty())
            remember->setChecked(false);
    });
    // One line instead of the parts: the parts step aside.
    QObject::connect(line, &QLineEdit::textChanged, &dlg, [address, user, port](const QString &t) {
        for (QWidget *w : {static_cast<QWidget *>(address), static_cast<QWidget *>(user), static_cast<QWidget *>(port)})
            w->setEnabled(t.trimmed().isEmpty());
    });

    // Opened again: as you left it, and why.
    address->setText(out->typed.address);
    user->setText(out->typed.user);
    port->setValue(out->typed.port);
    line->setText(out->typed.line);
    key->setText(out->typed.key);
    password->setText(out->password);
    remember->setChecked(out->remember && !out->password.isEmpty());
    auto *problem = new QLabel(out->problem);
    problem->setObjectName("notice");          // (Style.h's notice box)
    problem->setTextFormat(Qt::PlainText);
    problem->setWordWrap(true);
    problem->setVisible(!out->problem.isEmpty());

    auto *form = new QFormLayout;
    form->addRow("Address:", address);
    form->addRow("User:", user);
    form->addRow("Port:", port);
    form->addRow("", line);
    form->addRow("Key file:", keyRow);
    form->addRow("Password:", password);
    form->addRow("", remember);

    auto *buttons = new QDialogButtonBox(QDialogButtonBox::Cancel);
    QPushButton *add = buttons->addButton("Add", QDialogButtonBox::AcceptRole);
    add->setObjectName("machineAdd");
    add->setDefault(true);
    QObject::connect(buttons, &QDialogButtonBox::rejected, &dlg, &QDialog::reject);

    static const QRegularExpression oneLine(QStringLiteral("^(ssh://)?[A-Za-z0-9._@\\[\\]:%-]+$"));
    static const QRegularExpression name(QStringLiteral("^[A-Za-z0-9._%-]+$|^\\[?[0-9A-Fa-f:.%]+\\]?$"));
    static const QRegularExpression userName(QStringLiteral("^[A-Za-z0-9._-]+$"));
    QObject::connect(add, &QPushButton::clicked, &dlg, [&] {
        QString dest, shown;
        const QString one = line->text().trimmed();
        if (!one.isEmpty()) {
            if (one.startsWith('-') || !oneLine.match(one).hasMatch()) {
                popup::warning(&dlg, "Machines", QStringLiteral("“%1” isn't an SSH destination.").arg(one));
                return;
            }
            const QString bare = one.startsWith(QLatin1String("ssh://")) ? one.mid(6) : one;
            dest = commands::sshDestination(bare);
            shown = bare.section('@', -1);
        } else {
            const QString a = address->text().trimmed(), u = user->text().trimmed();
            if (a.isEmpty() || a.startsWith('-') || !name.match(a).hasMatch()) {
                popup::warning(&dlg, "Machines", a.isEmpty() ? QStringLiteral("Give the machine's address.")
                                                             : QStringLiteral("“%1” isn't an address.").arg(a));
                return;
            }
            if (!u.isEmpty() && (u.startsWith('-') || !userName.match(u).hasMatch())) {
                popup::warning(&dlg, "Machines", QStringLiteral("“%1” isn't a user name.").arg(u));
                return;
            }
            dest = machineDestination(u, a, port->value());
            shown = port->value() == 22 ? a : QStringLiteral("%1:%2").arg(a).arg(port->value());
        }
        QString k = key->text().trimmed();
        if (k.startsWith(QLatin1String("~/")))
            k = QDir::homePath() + k.mid(1);
        if (!k.isEmpty() && (k.startsWith('-') || !QFileInfo(k).isFile())) {
            popup::warning(&dlg, "Machines", QStringLiteral("There's no key file at %1.").arg(k));
            return;
        }
        out->machine = QJsonObject{{"name", shown}, {"transport", "ssh"}, {"host", dest}};
        if (!k.isEmpty())
            out->machine["key"] = QFileInfo(k).absoluteFilePath();
        if (windows)
            out->machine["shell"] = "powershell";
        out->password = password->text();
        out->remember = remember->isChecked() && !out->password.isEmpty();
        out->typed = {address->text().trimmed(), user->text().trimmed(), line->text().trimmed(), key->text().trimmed(),
                      port->value()};
        out->problem.clear();
        password->clear();
        dlg.accept();
    });

    auto *v = new QVBoxLayout(&dlg);
    v->addWidget(intro);
    v->addWidget(problem);
    v->addLayout(form);
    v->addWidget(buttons);
    dlg.resize(560, dlg.sizeHint().height());
    return dlg.exec() == QDialog::Accepted;
}
