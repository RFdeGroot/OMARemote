// DeskHatch spike: starts one saved connection through `omaremote-session launch --tab` and shows
// it in a plain window with RdpView, to test the shared core inside the Flatpak sandbox.
// Usage: deskhatch-spike <connection name or id> [WxH]
#include <QFile>
#include <QGuiApplication>
#include <QJsonDocument>
#include <QJsonObject>
#include <QProcess>
#include <QQmlApplicationEngine>
#include <QQmlContext>
#include <QQuickWindow>
#include <QTimer>

// Where omaremote-session keeps a session's state file (RUNTIME_DIR in bin/omaremote-session).
static QString stateFile(const QString& sid)
{
	QString runtime = qEnvironmentVariable("OMAREMOTE_RUNTIME_DIR");
	if (runtime.isEmpty())
		runtime = qEnvironmentVariable("XDG_RUNTIME_DIR") + "/omaremote";
	return runtime + "/sessions/" + sid + ".json";
}

int main(int argc, char* argv[])
{
	// RdpView draws Gliff's dmabufs through EGL: the OpenGL scene graph only.
	QQuickWindow::setGraphicsApi(QSGRendererInterface::OpenGL);
	QGuiApplication app(argc, argv);
	const QStringList args = app.arguments();
	if (args.size() < 2) {
		qCritical("usage: deskhatch-spike <connection name or id> [WxH]");
		return 2;
	}
	const QString size = args.size() > 2 ? args[2] : QStringLiteral("1280x800");

	QProcess launch;
	launch.start("omaremote-session", {"launch", args[1], "--tab", size + "@100"});
	if (!launch.waitForFinished(30000) || launch.exitCode() != 0) {
		qCritical("omaremote-session launch failed: %s", launch.readAllStandardError().constData());
		return 1;
	}
	const QString sid = QString::fromUtf8(launch.readAllStandardOutput()).trimmed();
	qInfo("session %s, state in %s", qPrintable(sid), qPrintable(stateFile(sid)));

	QQmlApplicationEngine engine;
	engine.rootContext()->setContextProperty("sessionId", sid);
	engine.rootContext()->setContextProperty("sessionSocket", QString());
	engine.rootContext()->setContextProperty("sessionState", QStringLiteral("starting"));

	// Follow the state file: the socket once the session listens, the stage and any error.
	QTimer poll;
	QObject::connect(&poll, &QTimer::timeout, [&] {
		QFile f(stateFile(sid));
		if (!f.open(QIODevice::ReadOnly))
			return;
		const QJsonObject s = QJsonDocument::fromJson(f.read(64 * 1024)).object();
		QString line = s["state"].toString();
		if (!s["stage"].toString().isEmpty())
			line += " · " + s["stage"].toString();
		if (!s["error"].toString().isEmpty())
			line += " · " + s["error"].toString();
		engine.rootContext()->setContextProperty("sessionState", line);
		const QString socket = s["socket"].toString();
		if (!socket.isEmpty() && QFile::exists(socket))
			engine.rootContext()->setContextProperty("sessionSocket", socket);
	});
	poll.start(250);

	QObject::connect(&app, &QGuiApplication::aboutToQuit, [&] {
		QProcess::execute("omaremote-session", {"stop", sid});
	});
	engine.loadFromModule("DeskHatchSpike", "Main");
	return engine.rootObjects().isEmpty() ? 1 : app.exec();
}
