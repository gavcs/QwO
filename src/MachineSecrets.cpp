#include "MachineSecrets.h"

#include <QCryptographicHash>
#include <QDir>
#include <QFile>
#include <QSaveFile>
#include <Security/Security.h>

namespace secrets {

namespace {

// Tests only: a folder of 0600 files in place of the Keychain.
QString testDir() { return qEnvironmentVariable("AI_CONSOLE_SECRETS_DIR"); }
QString testFile(const QString &account) {
    return testDir() + '/' +
           QString::fromLatin1(QCryptographicHash::hash(account.toUtf8(), QCryptographicHash::Sha256).toHex());
}

CFStringRef cf(const QString &s) {
    const QByteArray u = s.toUtf8();
    return CFStringCreateWithBytes(nullptr, reinterpret_cast<const UInt8 *>(u.constData()), u.size(),
                                   kCFStringEncodingUTF8, false);
}

// The query that names one item: a generic password, QwO's service, this account.
CFMutableDictionaryRef query(const QString &account) {
    CFMutableDictionaryRef q = CFDictionaryCreateMutable(nullptr, 0, &kCFTypeDictionaryKeyCallBacks,
                                                        &kCFTypeDictionaryValueCallBacks);
    CFStringRef service = cf(QString::fromLatin1(kService)), acct = cf(account);
    CFDictionarySetValue(q, kSecClass, kSecClassGenericPassword);
    CFDictionarySetValue(q, kSecAttrService, service);
    CFDictionarySetValue(q, kSecAttrAccount, acct);
    CFRelease(service);
    CFRelease(acct);
    return q;
}

QString said(OSStatus status) {
    CFStringRef text = SecCopyErrorMessageString(status, nullptr);
    if (!text)
        return QStringLiteral("error %1").arg(status);
    char buf[512];
    const QString out = CFStringGetCString(text, buf, sizeof buf, kCFStringEncodingUTF8)
                            ? QString::fromUtf8(buf) : QStringLiteral("error %1").arg(status);
    CFRelease(text);
    return out;
}

} // namespace

bool save(const QString &account, const QString &password, QString *error) {
    if (!testDir().isEmpty()) {
        QDir().mkpath(testDir());
        QSaveFile f(testFile(account));
        if (!f.open(QIODevice::WriteOnly))
            return false;
        f.setPermissions(QFileDevice::ReadOwner | QFileDevice::WriteOwner);
        f.write(password.toUtf8());
        return f.commit();
    }
    forget(account);                                   // (one item per machine: replaced, not added to)
    CFMutableDictionaryRef q = query(account);
    const QByteArray pw = password.toUtf8();
    CFDataRef data = CFDataCreate(nullptr, reinterpret_cast<const UInt8 *>(pw.constData()), pw.size());
    CFStringRef label = cf(QStringLiteral("QwO machine: %1").arg(account));
    CFDictionarySetValue(q, kSecValueData, data);
    CFDictionarySetValue(q, kSecAttrLabel, label);
    const OSStatus status = SecItemAdd(q, nullptr);
    CFRelease(label);
    CFRelease(data);
    CFRelease(q);
    if (status != errSecSuccess && error)
        *error = said(status);
    return status == errSecSuccess;
}

bool has(const QString &account) {
    if (!testDir().isEmpty())
        return QFile::exists(testFile(account));
    CFMutableDictionaryRef q = query(account);
    CFDictionarySetValue(q, kSecMatchLimit, kSecMatchLimitOne);
    const OSStatus status = SecItemCopyMatching(q, nullptr);   // (asks for no data: no prompt)
    CFRelease(q);
    return status == errSecSuccess;
}

bool forget(const QString &account) {
    if (!testDir().isEmpty())
        return QFile::remove(testFile(account)) || !QFile::exists(testFile(account));
    CFMutableDictionaryRef q = query(account);
    const OSStatus status = SecItemDelete(q);
    CFRelease(q);
    return status == errSecSuccess || status == errSecItemNotFound;
}

} // namespace secrets
