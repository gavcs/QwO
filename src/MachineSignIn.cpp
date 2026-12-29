#include "MachineSignIn.h"
#include "McpServers.h"

#include <QDateTime>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QLocalServer>
#include <QLocalSocket>
#include <QPointer>
#include <QProcess>
#include <QRandomGenerator>
#include <QRegularExpression>
#include <QTimer>

namespace machines {

namespace {

QString program(const char *env, const char *fallback) {
    const QString v = qEnvironmentVariable(env);
    return v.isEmpty() ? QString::fromLatin1(fallback) : v;
}

QString knownHostsFile() {
    const QString v = qEnvironmentVariable("AI_CONSOLE_KNOWN_HOSTS");   // (tests: a file of their own)
    return v.isEmpty() ? QDir::homePath() + QStringLiteral("/.ssh/known_hosts") : v;
}

QString plain(QString said) {
    said.replace('\r', QString());
    QStringList keep;
    for (const QString &l : said.split('\n', Qt::SkipEmptyParts))
        if (!l.startsWith(QLatin1String("Warning: Permanently added")))
            keep << l.trimmed();
    return keep.join(' ');
}

} // namespace

void hostAndPort(const QString &destination, QString *host, int *port) {
    QString d = destination.trimmed();
    if (d.startsWith(QLatin1String("ssh://")))
        d = d.mid(6);
    d = d.section('@', -1);
    *port = 22;
    static const QRegularExpression v6(QStringLiteral("^\\[([^\\]]+)\\](?::(\\d{1,5}))?$"));
    static const QRegularExpression v4(QStringLiteral("^([^:]+):(\\d{1,5})$"));
    if (const auto m = v6.match(d); m.hasMatch()) {
        *host = m.captured(1);
        if (!m.captured(2).isEmpty())
            *port = m.captured(2).toInt();
    } else if (const auto m4 = v4.match(d); m4.hasMatch()) {
        *host = m4.captured(1);
        *port = m4.captured(2).toInt();
    } else {
        *host = d;
    }
}

void signInWithPassword(QObject *context, const QString &destination, const QString &key, const QString &password,
                        std::function<void(const SignInResult &)> done) {
    const QString dir = commands::sshControlDir();
    const QString dest = commands::sshDestination(destination);
    if (dir.isEmpty() || dest.isEmpty() || dest.startsWith('-') || dest.contains(QRegularExpression(QStringLiteral("\\s")))) {
        done({false, false, dir.isEmpty() ? QStringLiteral("QwO's folder for SSH connections isn't yours alone.")
                                          : QStringLiteral("That isn't an SSH destination.")});
        return;
    }
    const QString tag = QString::number(QRandomGenerator::system()->generate64(), 36);
    const QString sock = dir + QStringLiteral("/pw-") + tag, askpass = dir + QStringLiteral("/askpass-") + tag,
                  errFile = dir + QStringLiteral("/signin-") + tag + QStringLiteral(".err");

    // The password, served once to whoever opens the socket first (ssh's askpass), then the socket goes.
    auto *server = new QLocalServer(context);
    server->setSocketOptions(QLocalServer::UserAccessOption);
    QLocalServer::removeServer(sock);
    if (!server->listen(sock)) {
        server->deleteLater();
        done({false, false, QStringLiteral("Couldn't hand the password to ssh (%1).").arg(server->errorString())});
        return;
    }
    const QByteArray secret = password.toUtf8() + '\n';
    QObject::connect(server, &QLocalServer::newConnection, server, [server, secret] {
        QLocalSocket *s = server->nextPendingConnection();
        server->close();                                      // (once: a second ask gets nothing)
        if (!s)
            return;
        s->write(secret);
        s->flush();
        s->disconnectFromServer();
        QObject::connect(s, &QLocalSocket::disconnected, s, &QObject::deleteLater);
    });
    {
        QFile f(askpass);
        f.open(QIODevice::WriteOnly);
        f.write(QStringLiteral("#!/bin/sh\n# Only a password prompt is answered (not a host key's).\n"
                               "case \"$1\" in *assword*) ;; *) exit 1 ;; esac\n"
                               "exec /usr/bin/nc -d -U '%1'\n").arg(sock).toUtf8());
        f.close();
        f.setPermissions(QFileDevice::ReadOwner | QFileDevice::WriteOwner | QFileDevice::ExeOwner);
    }

    QStringList args{"-o", "ControlMaster=auto", "-o", QStringLiteral("ControlPath=%1/%C").arg(dir),
                     "-o", "ControlPersist=4h", "-o", "StrictHostKeyChecking=yes", "-o", "NumberOfPasswordPrompts=1",
                     "-o", "ConnectTimeout=15"};
    if (!key.trimmed().isEmpty())
        args << "-i" << QDir::fromNativeSeparators(key.trimmed()) << "-o" << "IdentitiesOnly=yes";
    args << "-T" << "--" << dest << "exit";
    auto *p = new QProcess(context);
    QProcessEnvironment env = QProcessEnvironment::systemEnvironment();
    env.insert("SSH_ASKPASS", askpass);
    env.insert("SSH_ASKPASS_REQUIRE", "force");
    if (!env.contains("DISPLAY"))
        env.insert("DISPLAY", "none");
    p->setProcessEnvironment(env);
    // (Files, not pipes: the connection ssh leaves running keeps its copies of them open.)
    p->setStandardInputFile(QProcess::nullDevice());
    p->setStandardOutputFile(QProcess::nullDevice());
    p->setStandardErrorFile(errFile);
    auto finish = std::make_shared<std::function<void(int)>>();
    *finish = [p, server, askpass, errFile, sock, done](int code) {
        QFile e(errFile);
        QString said;
        if (e.open(QIODevice::ReadOnly))
            said = QString::fromUtf8(e.readAll());
        e.close();
        QFile::remove(errFile);
        QFile::remove(askpass);
        server->close();
        QLocalServer::removeServer(sock);
        server->deleteLater();
        p->deleteLater();
        SignInResult r;
        r.ok = code == 0;
        r.unknownHostKey = said.contains(QLatin1String("Host key verification failed")) ||
                           said.contains(QRegularExpression(QStringLiteral("No \\S+ host key is known")));
        if (!r.ok)
            r.why = said.contains(QLatin1String("REMOTE HOST IDENTIFICATION HAS CHANGED"))
                        ? QStringLiteral("The machine's host key CHANGED since this Mac last saw it (a reinstall, "
                                         "or someone in between): not signed in.")
                    : r.unknownHostKey ? QStringLiteral("This Mac doesn't know the machine's host key yet.")
                    : said.contains(QLatin1String("Permission denied"))
                        ? QStringLiteral("The machine refused the sign-in: the password (or the user name) isn't right.")
                    : code < 0 ? QStringLiteral("ssh didn't finish in time.")
                               : plain(said).isEmpty() ? QStringLiteral("ssh stopped (exit code %1).").arg(code) : plain(said);
        done(r);
    };
    QObject::connect(p, &QProcess::finished, p, [finish](int code, QProcess::ExitStatus st) {
        (*finish)(st == QProcess::NormalExit ? code : -1);
    });
    QObject::connect(p, &QProcess::errorOccurred, p, [p, finish](QProcess::ProcessError e) {
        if (e == QProcess::FailedToStart)
            (*finish)(-1);
        else if (e == QProcess::Timedout)
            p->kill();
    });
    QTimer::singleShot(45000, p, [p] { p->kill(); });
    p->start(program("AI_CONSOLE_SSH", "ssh"), args);
}

HostKeys hostKeys(const QString &destination) {
    HostKeys k;
    QString host;
    int port = 22;
    hostAndPort(commands::sshDestination(destination), &host, &port);
    if (host.isEmpty() || host.startsWith('-')) {
        k.why = QStringLiteral("no host to ask");
        return k;
    }
    QProcess scan;
    scan.start(program("AI_CONSOLE_SSH_KEYSCAN", "ssh-keyscan"),
               {"-p", QString::number(port), "-T", "10", "--", host});
    if (!scan.waitForFinished(20000)) {
        scan.kill();
        k.why = QStringLiteral("it didn't answer");
        return k;
    }
    for (const QString &l : QString::fromUtf8(scan.readAllStandardOutput()).split('\n', Qt::SkipEmptyParts))
        if (!l.startsWith('#') && l.split(' ', Qt::SkipEmptyParts).size() >= 3)
            k.lines << l.trimmed();
    if (k.lines.isEmpty()) {
        k.why = QStringLiteral("it gave no host keys");
        return k;
    }
    QProcess fp;
    fp.start(program("AI_CONSOLE_SSH_KEYGEN", "ssh-keygen"), {"-lf", "-"});
    fp.write(k.lines.join('\n').toUtf8() + '\n');
    fp.closeWriteChannel();
    fp.waitForFinished(10000);
    for (const QString &l : QString::fromUtf8(fp.readAllStandardOutput()).split('\n', Qt::SkipEmptyParts)) {
        const QStringList w = l.split(' ', Qt::SkipEmptyParts);
        if (w.size() >= 2)
            k.fingerprints << QStringLiteral("%1 %2").arg(w.at(1), w.last());
    }
    return k;
}

bool trust(const HostKeys &keys, QString *error) {
    const QString file = knownHostsFile();
    const QFileInfo info(file);
    if (!QDir().mkpath(info.absolutePath())) {
        *error = QStringLiteral("can't make %1").arg(info.absolutePath());
        return false;
    }
    QFile::setPermissions(info.absolutePath(), QFileDevice::ReadOwner | QFileDevice::WriteOwner | QFileDevice::ExeOwner);
    QFile f(file);
    const bool fresh = !f.exists();
    if (!f.open(QIODevice::Append)) {
        *error = f.errorString();
        return false;
    }
    if (fresh)
        f.setPermissions(QFileDevice::ReadOwner | QFileDevice::WriteOwner);
    else if (f.size() > 0) {
        QFile r(file);
        if (r.open(QIODevice::ReadOnly) && r.seek(r.size() - 1) && r.read(1) != "\n")
            f.write("\n");
    }
    for (const QString &l : keys.lines)
        f.write(l.toUtf8() + '\n');
    return true;
}

} // namespace machines
