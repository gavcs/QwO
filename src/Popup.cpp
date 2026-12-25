#include "Popup.h"

#include <QApplication>
#include <QCheckBox>
#include <QDialogButtonBox>
#include <QEventLoop>
#include <QFrame>
#include <QHBoxLayout>
#include <QKeyEvent>
#include <QLabel>
#include <QPainter>
#include <QPointer>
#include <QPushButton>
#include <QVBoxLayout>

namespace {
QString iconText(QMessageBox::Icon icon) {
    switch (icon) {
    case QMessageBox::Warning: return QStringLiteral("⚠");
    case QMessageBox::Critical: return QStringLiteral("⛔");
    case QMessageBox::Question: return QStringLiteral("?");
    case QMessageBox::Information: return QStringLiteral("ℹ");
    default: return QString();
    }
}

// The window a popup goes over, if it is showing; else nullptr (then: a QMessageBox).
QWidget *showingWindow(QWidget *parent) {
    QWidget *top = parent ? parent->window() : nullptr;
    return top && top->isVisible() && !top->isMinimized() ? top : nullptr;
}

QString standardText(QMessageBox::StandardButton b) {
    QDialogButtonBox box{QDialogButtonBox::StandardButtons(int(b))};
    const QList<QAbstractButton *> all = box.buttons();
    return all.isEmpty() ? QStringLiteral("OK") : all.first()->text().remove(QLatin1Char('&'));
}
} // namespace

namespace popup {

QMessageBox::StandardButton show(QWidget *parent, QMessageBox::Icon icon, const QString &title, const QString &text,
                                 QMessageBox::StandardButtons buttons, QMessageBox::StandardButton defaultButton) {
    QWidget *top = showingWindow(parent);
    if (!top) {
        QMessageBox box(icon, title, text, buttons, parent);
        if (defaultButton != QMessageBox::NoButton)
            box.setDefaultButton(defaultButton);
        return QMessageBox::StandardButton(box.exec());
    }
    if (buttons == QMessageBox::NoButton)
        buttons = QMessageBox::Ok;
    // In the order a Mac shows them: the "no" ones first, the default last.
    const QList<QMessageBox::StandardButton> order = {
        QMessageBox::Cancel, QMessageBox::No, QMessageBox::NoToAll, QMessageBox::Close, QMessageBox::Abort,
        QMessageBox::Discard, QMessageBox::Ignore, QMessageBox::Retry, QMessageBox::Help, QMessageBox::Reset,
        QMessageBox::RestoreDefaults, QMessageBox::Apply, QMessageBox::Save, QMessageBox::SaveAll,
        QMessageBox::YesToAll, QMessageBox::Open, QMessageBox::Yes, QMessageBox::Ok};
    QList<QMessageBox::StandardButton> shown;
    for (QMessageBox::StandardButton b : order)
        if (buttons & b)
            shown << b;
    if (defaultButton == QMessageBox::NoButton || !shown.contains(defaultButton))
        defaultButton = shown.contains(QMessageBox::Ok)   ? QMessageBox::Ok
                        : shown.contains(QMessageBox::Yes) ? QMessageBox::Yes
                                                           : shown.last();
    QMessageBox::StandardButton escape = QMessageBox::NoButton;
    for (QMessageBox::StandardButton b : {QMessageBox::Cancel, QMessageBox::No, QMessageBox::Close})
        if (escape == QMessageBox::NoButton && shown.contains(b))
            escape = b;
    if (escape == QMessageBox::NoButton && shown.size() == 1)
        escape = shown.first();
    Popup p(top, title, text, icon);
    for (QMessageBox::StandardButton b : shown)
        p.addButton(standardText(b), int(b), b == defaultButton, b == escape);
    const int answer = p.run();
    return answer < 0 ? (escape != QMessageBox::NoButton ? escape : QMessageBox::Cancel)
                      : QMessageBox::StandardButton(answer);
}

int choose(QWidget *parent, const QString &title, const QString &text, const QStringList &buttons,
           const Choice &how) {
    const int escape = how.escape >= 0 ? how.escape : int(buttons.size()) - 1;
    QWidget *top = showingWindow(parent);
    if (!top) {
        QMessageBox box(QMessageBox::Question, title, text, QMessageBox::NoButton, parent);
        box.setTextFormat(how.format);
        QList<QAbstractButton *> made;
        for (int i = 0; i < buttons.size(); ++i) {
            QPushButton *b = box.addButton(buttons.at(i), i == how.destructive ? QMessageBox::DestructiveRole
                                                          : i == escape        ? QMessageBox::RejectRole
                                                                               : QMessageBox::AcceptRole);
            if (i == how.def)
                box.setDefaultButton(b);
            made << b;
        }
        if (escape >= 0 && escape < made.size())
            box.setEscapeButton(made.at(escape));
        if (auto *check = qobject_cast<QCheckBox *>(how.extra))
            box.setCheckBox(check);
        box.exec();
        const int i = int(made.indexOf(box.clickedButton()));
        if (how.extra)
            how.extra->setParent(nullptr);           // (the caller's: it reads it after)
        return i < 0 ? escape : i;
    }
    Popup p(top, title, text, QMessageBox::Question, how.format);
    if (how.extra)
        p.addExtra(how.extra);
    // The default last, as a Mac shows it; the others in the order given.
    for (int i = 0; i < buttons.size(); ++i)
        if (i != how.def)
            p.addButton(buttons.at(i), i, false, i == escape, i == how.destructive);
    if (how.def >= 0 && how.def < buttons.size())
        p.addButton(buttons.at(how.def), how.def, true, how.def == escape, how.def == how.destructive);
    const int answer = p.run();
    if (how.extra)
        how.extra->setParent(nullptr);               // (the caller's: it reads it after)
    return answer < 0 ? escape : answer;
}

} // namespace popup

Popup::Popup(QWidget *over, const QString &title, const QString &text, QMessageBox::Icon icon,
             Qt::TextFormat format)
    : QWidget(over) {
    setObjectName("popup");
    setAttribute(Qt::WA_NoMousePropagation);
    setFocusPolicy(Qt::StrongFocus);
    setGeometry(over->rect());
    over->installEventFilter(this);
    m_card = new QFrame(this);
    m_card->setObjectName("popupCard");
    auto *v = new QVBoxLayout(m_card);
    v->setContentsMargins(20, 18, 20, 16);
    v->setSpacing(10);
    auto *head = new QHBoxLayout;
    if (const QString mark = iconText(icon); !mark.isEmpty()) {
        auto *i = new QLabel(mark);
        i->setObjectName("popupIcon");
        head->addWidget(i, 0, Qt::AlignTop);
    }
    auto *t = new QLabel(title);
    t->setObjectName("popupTitle");
    t->setTextFormat(Qt::PlainText);
    t->setWordWrap(true);
    head->addWidget(t, 1);
    v->addLayout(head);
    auto *body = new QLabel(text);
    body->setObjectName("popupText");
    body->setTextFormat(format);
    body->setWordWrap(true);
    body->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::LinksAccessibleByMouse);
    body->setOpenExternalLinks(true);
    v->addWidget(body);
    m_extraBox = new QWidget;
    new QVBoxLayout(m_extraBox);
    m_extraBox->layout()->setContentsMargins(0, 0, 0, 0);
    m_extraBox->hide();
    v->addWidget(m_extraBox);
    m_buttons = new QWidget;
    auto *row = new QHBoxLayout(m_buttons);
    row->setContentsMargins(0, 6, 0, 0);
    row->setSpacing(8);
    row->addStretch(1);
    v->addWidget(m_buttons);
}

QPushButton *Popup::addButton(const QString &text, int answer, bool isDefault, bool isEscape, bool destructive) {
    auto *b = new QPushButton(text);
    b->setObjectName(destructive ? "popupDestructive" : "popupButton");
    if (isDefault) {
        b->setDefault(true);
        b->setObjectName(destructive ? "popupDestructive" : "primary");
        m_default = b;
    }
    if (isEscape)
        m_escape = answer;
    connect(b, &QPushButton::clicked, this, [this, answer] { finish(answer); });
    m_buttons->layout()->addWidget(b);
    return b;
}

void Popup::addExtra(QWidget *w) {
    m_extraBox->layout()->addWidget(w);
    m_extraBox->show();
}

int Popup::run() {
    const int w = qMin(520, qMax(320, parentWidget()->width() - 80));
    m_card->setFixedWidth(w);
    m_card->adjustSize();
    m_card->move((width() - m_card->width()) / 2, qMax(20, (height() - m_card->height()) / 3));
    QPointer<QWidget> before = QApplication::focusWidget();
    show();
    raise();
    if (m_default)
        m_default->setFocus(Qt::OtherFocusReason);
    else
        setFocus(Qt::OtherFocusReason);
    QEventLoop loop;
    m_loop = &loop;
    loop.exec();
    m_loop = nullptr;
    hide();
    if (before)
        before->setFocus(Qt::OtherFocusReason);
    return m_answer;
}

void Popup::finish(int answer) {
    m_answer = answer;
    if (m_loop)
        m_loop->quit();
}

bool Popup::eventFilter(QObject *o, QEvent *e) {
    if (o == parentWidget() && e->type() == QEvent::Resize) {
        setGeometry(parentWidget()->rect());
        m_card->move((width() - m_card->width()) / 2, qMax(20, (height() - m_card->height()) / 3));
    }
    return QWidget::eventFilter(o, e);
}

void Popup::keyPressEvent(QKeyEvent *e) {
    if (e->key() == Qt::Key_Escape) {
        finish(m_escape);
        return;
    }
    if ((e->key() == Qt::Key_Return || e->key() == Qt::Key_Enter) && m_default) {
        m_default->click();
        return;
    }
    QWidget::keyPressEvent(e);
}

void Popup::paintEvent(QPaintEvent *) {
    QPainter p(this);
    p.fillRect(rect(), QColor(0, 0, 0, 120));
}
