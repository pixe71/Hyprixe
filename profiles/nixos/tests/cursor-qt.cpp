#include <QApplication>
#include <QCursor>
#include <QLabel>
#include <QMap>

int main(int argc, char **argv)
{
    QApplication app(argc, argv);
    if (app.arguments().size() != 2)
        return 2;

    const QMap<QString, Qt::CursorShape> shapes = {
        {"left_ptr", Qt::ArrowCursor},
        {"text", Qt::IBeamCursor},
        {"ew-resize", Qt::SizeHorCursor},
        {"pointer", Qt::PointingHandCursor},
    };
    const QString name = app.arguments().at(1);
    if (!shapes.contains(name))
        return 2;

    QLabel window(name);
    window.setWindowTitle("Hyprixe Qt cursor probe " + name);
    window.setCursor(QCursor(shapes.value(name)));
    window.resize(640, 480);
    window.show();
    return app.exec();
}
