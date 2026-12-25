#pragma once
#include <QMessageBox>
#include <QWidget>

class QDialogButtonBox;
class QEventLoop;
class QFrame;
class QPushButton;

// ---------------------------------------------------------------------------
// In-app popups: a question or a warning shown over the window it belongs to (dimmed behind it),
// not as a window of its own. The same calls as QMessageBox's, and the same answers, so a
// QMessageBox::question(...) becomes popup::question(...).
//
// Enter is its default button and Esc its "no" (Cancel, No or Close). Over a window that isn't
// showing (one still being built, or a test's hidden one), it falls back to QMessageBox.
// ---------------------------------------------------------------------------
namespace popup {

QMessageBox::StandardButton show(QWidget *parent, QMessageBox::Icon icon, const QString &title, const QString &text,
                                 QMessageBox::StandardButtons buttons,
                                 QMessageBox::StandardButton defaultButton = QMessageBox::NoButton);

inline QMessageBox::StandardButton question(QWidget *parent, const QString &title, const QString &text,
                                            QMessageBox::StandardButtons buttons = QMessageBox::Yes | QMessageBox::No,
                                            QMessageBox::StandardButton def = QMessageBox::NoButton) {
    return show(parent, QMessageBox::Question, title, text, buttons, def);
}
inline QMessageBox::StandardButton warning(QWidget *parent, const QString &title, const QString &text,
                                           QMessageBox::StandardButtons buttons = QMessageBox::Ok,
                                           QMessageBox::StandardButton def = QMessageBox::NoButton) {
    return show(parent, QMessageBox::Warning, title, text, buttons, def);
}
inline QMessageBox::StandardButton information(QWidget *parent, const QString &title, const QString &text,
                                               QMessageBox::StandardButtons buttons = QMessageBox::Ok,
                                               QMessageBox::StandardButton def = QMessageBox::NoButton) {
    return show(parent, QMessageBox::Information, title, text, buttons, def);
}
inline QMessageBox::StandardButton critical(QWidget *parent, const QString &title, const QString &text,
                                            QMessageBox::StandardButtons buttons = QMessageBox::Ok,
                                            QMessageBox::StandardButton def = QMessageBox::NoButton) {
    return show(parent, QMessageBox::Critical, title, text, buttons, def);
}
inline void about(QWidget *parent, const QString &title, const QString &text) {
    show(parent, QMessageBox::NoIcon, title, text, QMessageBox::Ok);
}

// A popup with buttons of your own: the index of the one clicked. `def`: Enter's; `escape`: Esc's (and
// the answer if it is closed another way; -1: the last). `destructive`: drawn as one that removes or
// turns something off. `extra`: a widget under the text (a checkbox, say). `format`: Qt::PlainText for
// text that comes from a plugin or a page (shown as it is, nothing made to look like something else).
struct Choice {
    int def = 0;
    int escape = -1;
    int destructive = -1;
    QWidget *extra = nullptr;
    Qt::TextFormat format = Qt::AutoText;
};
int choose(QWidget *parent, const QString &title, const QString &text, const QStringList &buttons,
           const Choice &how = {});

} // namespace popup

// The popup itself (see popup::show). Tests find it by its object name, "popup".
class Popup : public QWidget {
    Q_OBJECT
public:
    Popup(QWidget *over, const QString &title, const QString &text, QMessageBox::Icon icon,
          Qt::TextFormat format = Qt::AutoText);
    QPushButton *addButton(const QString &text, int answer, bool isDefault, bool isEscape, bool destructive = false);
    void addExtra(QWidget *w);
    int run();                                 // until a button (or Esc): its answer

protected:
    bool eventFilter(QObject *o, QEvent *e) override;
    void keyPressEvent(QKeyEvent *e) override;
    void paintEvent(QPaintEvent *) override;

private:
    void finish(int answer);
    QFrame *m_card = nullptr;
    QWidget *m_buttons = nullptr;
    QWidget *m_extraBox = nullptr;
    QEventLoop *m_loop = nullptr;
    QPushButton *m_default = nullptr;
    int m_answer = -1;
    int m_escape = -1;
};
