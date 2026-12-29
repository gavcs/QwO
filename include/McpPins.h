#pragma once
// MCP tool pinning, the app's side (the proxy is python/mcp_pin.py; see its top).
//
// Each of your MCP servers is started through the proxy (pinnedEntry), so every backend gets
// its tools only as you approved them. When a server's tools change, the proxy blocks it and
// leaves a request in pendingDir(); the main window asks you (MainWindow::askPinChanges):
// approve() makes the new tools the pin, decline() keeps it blocked and stops asking.
#include <QDateTime>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLocale>
#include <QRegularExpression>
#include <QSaveFile>
#include <QString>
#include <QStringList>
#include <fcntl.h>
#include <functional>
#include <sys/file.h>
#include <unistd.h>
#include "Commands.h"
#include "Paths.h"

namespace pins {

inline QString pinsPath() { return paths::dataDir() + QStringLiteral("/mcp_pins.json"); }
inline QString pendingDir() { return paths::dataDir() + QStringLiteral("/mcp_pins_pending"); }
inline QString specsDir() { return paths::dataDir() + QStringLiteral("/mcp_pins_specs"); }

// QwO's own servers change only with QwO itself: not pinned.
inline bool isQwoOwn(const QJsonObject &entry) {
    const QJsonArray args = entry.value("args").toArray();
    return entry.value("transport").toString() == QLatin1String("stdio") && !args.isEmpty() &&
           args.first().toString() == commands::pythonDir() + QStringLiteral("/mcp_files.py");
}

inline QString safeName(const QString &name) {
    QString s = name;
    s.replace(QRegularExpression(QStringLiteral("[^A-Za-z0-9._-]")), QStringLiteral("_"));
    return s.isEmpty() ? QStringLiteral("server") : s;
}

// `entry` (agent.py's form) started through the proxy. Its settings go in a file only you can read
// (its headers or environment may hold keys), never on the proxy's command line; what the backends
// read from the entry itself (an allow-list of tools, a tool timeout) stays on it.
inline QJsonObject pinnedEntry(const QJsonObject &entry) {
    if (isQwoOwn(entry))
        return entry;
    QDir().mkpath(specsDir());
    QFile::setPermissions(specsDir(), QFileDevice::ReadOwner | QFileDevice::WriteOwner | QFileDevice::ExeOwner);
    const QString spec = specsDir() + '/' + safeName(entry.value("name").toString()) + QStringLiteral(".json");
    QSaveFile f(spec);
    if (!f.open(QIODevice::WriteOnly))
        return entry;                     // (can't write it: run the server as it is rather than not at all)
    f.setPermissions(QFileDevice::ReadOwner | QFileDevice::WriteOwner);
    f.write(QJsonDocument(entry).toJson(QJsonDocument::Compact));
    if (!f.commit())
        return entry;
    QJsonObject out{{"name", entry.value("name")},
                    {"transport", "stdio"},
                    {"command", commands::pythonProgram()},
                    {"args", QJsonArray{commands::pythonDir() + QStringLiteral("/mcp_pin.py"), "--spec", spec,
                                        "--pins", pinsPath(), "--pending", pendingDir()}},
                    {"pinned", true}};
    for (const char *key : {"tools", "tool_timeout"})
        if (entry.contains(QLatin1String(key)))
            out[QLatin1String(key)] = entry.value(QLatin1String(key));
    return out;
}

struct Change {
    QString file;          // in pendingDir()
    QString server;
    QJsonObject data;      // as mcp_pin.py wrote it: server, identity, digest, diff, tools
};

// Changes waiting for your answer (not the ones you kept blocked).
inline QList<Change> waiting() {
    QList<Change> out;
    const QDir dir(pendingDir());
    for (const QFileInfo &fi : dir.entryInfoList({QStringLiteral("*.json")}, QDir::Files, QDir::Name)) {
        QFile f(fi.absoluteFilePath());
        if (!f.open(QIODevice::ReadOnly))
            continue;
        const QJsonObject o = QJsonDocument::fromJson(f.readAll()).object();
        if (o.isEmpty() || o.value("declined").toBool() || o.value("server").toString().isEmpty())
            continue;
        out.append({fi.absoluteFilePath(), o.value("server").toString(), o});
    }
    return out;
}

inline QString shown(const QJsonValue &v) {
    if (v.isUndefined() || v.isNull())
        return QStringLiteral("(none)");
    if (v.isString())
        return v.toString();
    if (v.isObject() || v.isArray()) {
        const QJsonDocument d = v.isObject() ? QJsonDocument(v.toObject()) : QJsonDocument(v.toArray());
        return QString::fromUtf8(d.toJson(QJsonDocument::Indented)).trimmed();
    }
    return v.toVariant().toString();
}

// One line for the popup: what kind of change it is.
inline QString summary(const Change &c) {
    const QJsonObject diff = c.data.value("diff").toObject();
    QStringList parts;
    const int added = diff.value("added").toArray().size(), changed = diff.value("changed").toArray().size(),
              removed = diff.value("removed").toArray().size();
    if (added)
        parts << QStringLiteral("%1 tool%2 added").arg(added).arg(added == 1 ? "" : "s");
    if (changed)
        parts << QStringLiteral("%1 changed").arg(changed);
    if (removed)
        parts << QStringLiteral("%1 removed").arg(removed);
    return parts.join(QStringLiteral(", "));
}

// The whole change, as plain text (it is the server's own text: shown, never interpreted).
inline QString details(const Change &c) {
    const QJsonObject diff = c.data.value("diff").toObject();
    const QJsonObject tools = c.data.value("tools").toObject();
    QStringList out;
    for (const QJsonValue &n : diff.value("added").toArray()) {
        const QJsonObject t = tools.value(n.toString()).toObject();
        out << QStringLiteral("ADDED  %1").arg(n.toString())
            << QStringLiteral("  description: ") + shown(t.value("description"))
            << QStringLiteral("  input: ") + shown(t.value("inputSchema")) << QString();
    }
    for (const QJsonValue &ch : diff.value("changed").toArray()) {
        const QJsonObject o = ch.toObject();
        out << QStringLiteral("CHANGED  %1").arg(o.value("name").toString());
        const QJsonObject fields = o.value("fields").toObject();
        for (auto it = fields.begin(); it != fields.end(); ++it) {
            const QJsonObject ba = it.value().toObject();
            out << QStringLiteral("  %1, before: ").arg(it.key()) + shown(ba.value("before"))
                << QStringLiteral("  %1, now:    ").arg(it.key()) + shown(ba.value("after"));
        }
        out << QString();
    }
    for (const QJsonValue &n : diff.value("removed").toArray())
        out << QStringLiteral("REMOVED  %1").arg(n.toString());
    return out.join('\n').trimmed();
}

// The pins file, changed under the same lock the proxy takes.
inline bool updatePins(const std::function<void(QJsonObject &servers)> &change, QString *error) {
    QDir().mkpath(QFileInfo(pinsPath()).absolutePath());
    const QByteArray lockPath = QFile::encodeName(pinsPath() + QStringLiteral(".lock"));
    const int lock = ::open(lockPath.constData(), O_CREAT | O_WRONLY | O_APPEND, 0600);
    if (lock >= 0)
        ::flock(lock, LOCK_EX);
    QJsonObject data;
    {
        QFile f(pinsPath());
        if (f.open(QIODevice::ReadOnly))
            data = QJsonDocument::fromJson(f.readAll()).object();
    }
    QJsonObject servers = data.value("servers").toObject();
    change(servers);
    data["version"] = 1;
    data["servers"] = servers;
    QSaveFile out(pinsPath());
    bool ok = out.open(QIODevice::WriteOnly);
    if (ok) {
        out.setPermissions(QFileDevice::ReadOwner | QFileDevice::WriteOwner);
        out.write(QJsonDocument(data).toJson(QJsonDocument::Indented));
        ok = out.commit();
    }
    if (!ok && error)
        *error = out.errorString();
    if (lock >= 0) {
        ::flock(lock, LOCK_UN);
        ::close(lock);
    }
    return ok;
}

// Approve: the tools as the server offers them now become the pin (the proxy offers them within a second).
inline bool approve(const Change &c, QString *error = nullptr) {
    const bool ok = updatePins([&](QJsonObject &servers) {
        servers[c.server] = QJsonObject{{"identity", c.data.value("identity")},
                                        {"pinned", QDateTime::currentDateTimeUtc().toString(Qt::ISODate)},
                                        {"tools", c.data.value("tools")}};
    }, error);
    if (ok)
        QFile::remove(c.file);
    return ok;
}

// A server's pin, as shown on the start page and in its Edit dialog.
struct Pin {
    bool pinned = false;
    QDateTime since;       // when its tools were pinned (first use, or your last approval)
    int tools = 0;
    bool changed = false;  // its tools changed since: blocked, a request waiting
    bool declined = false; // ...and you kept it blocked
};

inline Pin pinOf(const QString &server) {
    Pin p;
    QFile f(pinsPath());
    if (f.open(QIODevice::ReadOnly)) {
        const QJsonObject e = QJsonDocument::fromJson(f.readAll()).object().value("servers").toObject()
                                  .value(server).toObject();
        p.pinned = e.contains("tools");
        p.since = QDateTime::fromString(e.value("pinned").toString(), Qt::ISODate);
        p.tools = e.value("tools").toObject().size();
    }
    QFile w(pendingDir() + '/' + server + QStringLiteral(".json"));
    if (p.pinned && w.open(QIODevice::ReadOnly)) {
        p.changed = true;
        p.declined = QJsonDocument::fromJson(w.readAll()).object().value("declined").toBool();
    }
    return p;
}

inline QString describe(const Pin &p) {
    if (!p.pinned)
        return QStringLiteral("Not pinned yet: its tools are pinned the first time a chat uses it.");
    const QString since = p.since.isValid() ? QLocale().toString(p.since.toLocalTime(), QLocale::ShortFormat)
                                            : QStringLiteral("an unknown time");
    QString text = QStringLiteral("%1 tool%2 pinned since %3.").arg(p.tools).arg(p.tools == 1 ? "" : "s", since);
    if (p.changed)
        text += p.declined ? QStringLiteral(" ⚠ Its tools changed since, and you kept it blocked.")
                           : QStringLiteral(" ⚠ Its tools changed since: blocked until you approve the change.");
    return text;
}

// Forget the pin: the next time a chat uses the server (at once, in a chat using it now), its tools
// are pinned as they are then, without asking. Any change waiting for your answer goes with it.
inline bool forget(const QString &server, QString *error = nullptr) {
    const bool ok = updatePins([&](QJsonObject &servers) { servers.remove(server); }, error);
    if (ok)
        QFile::remove(pendingDir() + '/' + server + QStringLiteral(".json"));
    return ok;
}

// Keep it blocked, and don't ask again for this same change.
inline bool decline(const Change &c) {
    QJsonObject o = c.data;
    o["declined"] = true;
    QSaveFile f(c.file);
    if (!f.open(QIODevice::WriteOnly))
        return false;
    f.write(QJsonDocument(o).toJson(QJsonDocument::Indented));
    return f.commit();
}

} // namespace pins
