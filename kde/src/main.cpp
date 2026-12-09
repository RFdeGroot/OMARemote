// DeskHatch: OMARemote's KDE front end (Kirigami on qqc2-desktop-style). Everything it reads and
// changes goes through omaremote-session; sessions are drawn by RdpView (import OMARemote).
#include <QApplication>
#include <QIcon>
#include <QQmlApplicationEngine>
#include <QQuickStyle>
#include <QQuickWindow>

int main(int argc, char* argv[])
{
	// RdpView draws Gliff's dmabufs through EGL: the OpenGL scene graph only.
	QQuickWindow::setGraphicsApi(QSGRendererInterface::OpenGL);
	// qqc2-desktop-style draws Breeze widgets, so it needs a QApplication, not a QGuiApplication.
	QApplication app(argc, argv);
	app.setApplicationName(QStringLiteral("deskhatch"));
	app.setApplicationDisplayName(QStringLiteral("DeskHatch"));
	app.setOrganizationDomain(QStringLiteral("rfdegroot.github.io"));
	app.setDesktopFileName(QStringLiteral("io.github.rfdegroot.DeskHatch"));
	app.setWindowIcon(QIcon::fromTheme(QStringLiteral("io.github.rfdegroot.DeskHatch"), QIcon(QStringLiteral(":/icons/io.github.rfdegroot.DeskHatch.svg"))));
	// The Plasma look (Breeze controls, live colours) unless the user picked another style.
	if (qEnvironmentVariableIsEmpty("QT_QUICK_CONTROLS_STYLE"))
		QQuickStyle::setStyle(QStringLiteral("org.kde.desktop"));

	QQmlApplicationEngine engine;
	engine.loadFromModule("DeskHatch", "Main");
	return engine.rootObjects().isEmpty() ? 1 : app.exec();
}
