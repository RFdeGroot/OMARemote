#include "backend.h"

#include <QFileInfo>
#include <QJsonDocument>
#include <QProcess>
#include <QStandardPaths>

namespace {

// The backend bounds what it waits for (10 s each); this is for a process that hangs anyway.
constexpr int DEADLINE_MS = 30000;
// `read resolved` of the largest store the backend reads (16 MiB) with every connection resolved.
constexpr qint64 ANSWER_MAX = 64 * 1024 * 1024;

} // namespace

Backend::Backend(QObject* parent) : QObject(parent)
{
	// OMAREMOTE_BIN as the Omarchy front end takes it (a checkout: bin/omaremote-session), else the
	// installed one (the Flatpak's /app/bin).
	m_bin = qEnvironmentVariable("OMAREMOTE_BIN");
	if (m_bin.isEmpty())
		m_bin = QStandardPaths::findExecutable(QStringLiteral("omaremote-session"));
	if (m_bin.isEmpty())
		m_bin = QStringLiteral("omaremote-session");
}

void Backend::call(const QStringList& args, const QJSValue& input, const QJSValue& done)
{
	auto* process = new QProcess(this);
	auto* deadline = new QTimer(process);
	auto* out = new QByteArray;
	auto* cut = new bool(false);
	process->setProgram(m_bin);
	process->setArguments(args);
	process->setProcessChannelMode(QProcess::SeparateChannels);
	process->setStandardErrorFile(QProcess::nullDevice());

	connect(process, &QProcess::readyReadStandardOutput, process, [process, out, cut] {
		const QByteArray more = process->readAllStandardOutput();
		if (out->size() + more.size() > ANSWER_MAX) {
			*cut = true; // a cut answer is no answer: it is not known what happened
			process->kill();
			return;
		}
		out->append(more);
	});

	auto finish = [this, process, out, cut, done](int code) {
		if (process->property("finished").toBool())
			return;
		process->setProperty("finished", true);
		QJSValue callback = done;
		if (callback.isCallable()) {
			QJSEngine* engine = qjsEngine(this);
			QJsonParseError error{};
			const QJsonDocument doc = *cut ? QJsonDocument() : QJsonDocument::fromJson(*out, &error);
			// JSON.parse, not toScriptValue(toVariant()): that turns nested arrays into list wrappers that
			// are not Arrays (Array.isArray false, no filter/map).
			QJSValue answer(QJSValue::NullValue);
			if (engine && !doc.isNull()) {
				const QJSValue json = engine->globalObject().property(QStringLiteral("JSON"));
				answer = json.property(QStringLiteral("parse")).callWithInstance(json, { QString::fromUtf8(*out) });
				if (answer.isError())
					answer = QJSValue(QJSValue::NullValue);
			}
			const QString text = *cut ? QString() : QString::fromUtf8(*out);
			callback.call({answer, text, code});
		}
		delete out;
		delete cut;
		process->deleteLater();
	};

	connect(process, &QProcess::finished, process, [process, finish](int code, QProcess::ExitStatus status) {
		process->readAllStandardOutput(); // nothing left behind in the buffer
		finish(status == QProcess::NormalExit ? code : -1);
	});
	connect(process, &QProcess::errorOccurred, process, [finish](QProcess::ProcessError error) {
		if (error == QProcess::FailedToStart)
			finish(-1);
	});
	connect(deadline, &QTimer::timeout, process, [process] { process->kill(); });
	deadline->setSingleShot(true);
	deadline->start(DEADLINE_MS);

	process->start();
	if (input.isString()) {
		process->write(input.toString().toUtf8()); // `secret set` reads the password as it is
	} else if (!input.isUndefined()) {
		const QJsonDocument doc = QJsonDocument::fromVariant(input.toVariant());
		process->write(doc.toJson(QJsonDocument::Compact));
	}
	process->closeWriteChannel();
}

bool Backend::detach(const QStringList& args)
{
	return QProcess::startDetached(m_bin, args);
}

FileWatch::FileWatch(QObject* parent) : QObject(parent)
{
	// A rename into place takes the watched file away: the folder's change brings it back.
	connect(&m_watcher, &QFileSystemWatcher::fileChanged, this, [this] { rearm(); m_settle.start(); });
	connect(&m_watcher, &QFileSystemWatcher::directoryChanged, this, [this] {
		if (!m_watcher.files().contains(m_path) && QFileInfo::exists(m_path)) {
			rearm();
			m_settle.start();
		}
	});
	m_settle.setSingleShot(true);
	m_settle.setInterval(50);
	connect(&m_settle, &QTimer::timeout, this, &FileWatch::changed);
}

void FileWatch::setPath(const QString& path)
{
	if (path == m_path)
		return;
	if (!m_watcher.files().isEmpty())
		m_watcher.removePaths(m_watcher.files());
	if (!m_watcher.directories().isEmpty())
		m_watcher.removePaths(m_watcher.directories());
	m_path = path;
	if (!m_path.isEmpty()) {
		m_watcher.addPath(QFileInfo(m_path).absolutePath());
		rearm();
	}
	emit pathChanged();
}

void FileWatch::rearm()
{
	if (!m_path.isEmpty() && !m_watcher.files().contains(m_path) && QFileInfo::exists(m_path))
		m_watcher.addPath(m_path);
}
