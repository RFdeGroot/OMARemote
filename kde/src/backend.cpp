#include "backend.h"

#include <QDir>
#include <QDirIterator>
#include <QtConcurrent>
#include <QFileInfo>
#include <QFontDatabase>
#include <QJsonDocument>
#include <QProcess>
#include <QProcessEnvironment>
#include <QStandardPaths>

namespace {

// The backend bounds what it waits for (10 s each); this is for a process that hangs anyway.
constexpr int DEADLINE_MS = 30000;
// What the backend answers at most (ANSWER_MAX_BYTES, 16 MiB, as in ui/Sync.qml); more is cut off.
constexpr qint64 ANSWER_MAX = 16 * 1024 * 1024;

// The most `*.omaremote.json` names a look at a sync folder takes (one per system: far above any).
constexpr int FOLDER_MAX_FILES = 1000;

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

// QFontDatabase::FixedFont: Plasma's "Fixed width" font when Qt runs with the KDE platform theme
// (it reads kdeglobals), else fontconfig's monospace.
QVariantMap Backend::fixedFont() const
{
	const QFont font = QFontDatabase::systemFont(QFontDatabase::FixedFont);
	return { { QStringLiteral("family"), font.family() }, { QStringLiteral("pointSize"), font.pointSizeF() } };
}

void Backend::call(const QStringList& args, const QJSValue& input, const QJSValue& done)
{
	call(args, input, done, QJSValue(QJSValue::UndefinedValue));
}

void Backend::call(const QStringList& args, const QJSValue& input, const QJSValue& done, const QJSValue& env)
{
	call(args, input, done, env, QJSValue(QJSValue::UndefinedValue));
}

void Backend::call(const QStringList& args, const QJSValue& input, const QJSValue& done, const QJSValue& env, const QJSValue& options)
{
	int deadlineMs = DEADLINE_MS;
	if (options.isObject() && options.hasProperty(QStringLiteral("deadline")))
		deadlineMs = qMax(0, options.property(QStringLiteral("deadline")).toInt());
	auto* process = new QProcess(this);
	auto* deadline = new QTimer(process);
	auto* out = new QByteArray;
	auto* cut = new bool(false);
	process->setProgram(m_bin);
	process->setArguments(args);
	if (env.isObject()) {
		QProcessEnvironment environment = QProcessEnvironment::systemEnvironment();
		const QVariantMap extra = env.toVariant().toMap();
		for (auto it = extra.constBegin(); it != extra.constEnd(); ++it)
			environment.insert(it.key(), it.value().toString());
		process->setProcessEnvironment(environment);
	}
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
	if (deadlineMs > 0)
		deadline->start(deadlineMs);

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

FolderPoll::FolderPoll(QObject* parent) : QObject(parent)
{
	m_timer.setInterval(30000);
	connect(&m_timer, &QTimer::timeout, this, &FolderPoll::scan);
	m_settle.setSingleShot(true);
	m_settle.setInterval(300);
	connect(&m_settle, &QTimer::timeout, this, &FolderPoll::scan);
	connect(&m_watcher, &QFileSystemWatcher::directoryChanged, this, [this] { m_settle.start(); });
	// The worker's answer comes back through the watcher, on this thread.
	connect(&m_scan, &QFutureWatcher<QStringList>::finished, this, [this] {
		const QStringList now = m_scan.result();
		if (m_scanGeneration == m_generation) {
			scanned(now);
		} else {
			scan(); // the folder changed meanwhile: look again, at the new one
		}
	});
}

void FolderPoll::setFolder(const QString& folder)
{
	if (folder == m_folder)
		return;
	m_folder = folder;
	rearm();
	emit folderChanged();
}

void FolderPoll::setIgnore(const QString& ignore)
{
	if (ignore == m_ignore)
		return;
	m_ignore = ignore;
	emit ignoreChanged();
}

void FolderPoll::setInterval(int ms)
{
	ms = qMax(1000, ms);
	if (ms == m_timer.interval())
		return;
	m_timer.setInterval(ms);
	emit intervalChanged();
}

void FolderPoll::setActive(bool active)
{
	if (active == m_active)
		return;
	m_active = active;
	rearm();
	emit activeChanged();
}

// A new folder or a switch on starts over: the first look only records.
void FolderPoll::rearm()
{
	if (!m_watcher.directories().isEmpty())
		m_watcher.removePaths(m_watcher.directories());
	m_timer.stop();
	m_settle.stop();
	m_seen = false;
	m_last.clear();
	m_generation++;
	if (!m_active || m_folder.isEmpty())
		return;
	m_watcher.addPath(m_folder);
	m_timer.start();
	scan();
}

void FolderPoll::scan()
{
	if (!m_active || m_folder.isEmpty() || m_scan.isRunning())
		return;
	m_scanGeneration = m_generation;
	const QString folder = m_folder;
	const QString ignore = m_ignore;
	m_scan.setFuture(QtConcurrent::run([folder, ignore] {
		// Names, times and sizes only, never contents; sorted, so two looks compare equal.
		QStringList names;
		QDirIterator it(folder, {QStringLiteral("*.omaremote.json")}, QDir::Files);
		while (it.hasNext() && names.size() < FOLDER_MAX_FILES) {
			it.next();
			const QFileInfo f = it.fileInfo();
			if (f.fileName() == ignore)
				continue;
			names << f.fileName() + QLatin1Char('|') + QString::number(f.lastModified().toMSecsSinceEpoch()) + QLatin1Char('|') + QString::number(f.size());
		}
		names.sort();
		return names;
	}));
}

void FolderPoll::scanned(const QStringList& now)
{
	if (!m_active || m_folder.isEmpty())
		return;
	const bool differs = m_seen && now != m_last;
	m_seen = true;
	m_last = now;
	if (differs)
		emit changed();
}
