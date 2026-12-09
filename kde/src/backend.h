// What the KDE front end needs from outside QML: running omaremote-session (plain Qt Quick has no
// process API; Quickshell's Process does this in the Omarchy front end) and watching a file.
#pragma once

#include <QFileSystemWatcher>
#include <QJSValue>
#include <QObject>
#include <QQmlEngine>
#include <QTimer>

// omaremote-session, the only way this front end reads or changes anything (docs/backend-contract.md).
class Backend : public QObject {
	Q_OBJECT
	QML_ELEMENT
	QML_SINGLETON
	Q_PROPERTY(QString bin READ bin CONSTANT)

public:
	explicit Backend(QObject* parent = nullptr);
	QString bin() const { return m_bin; }

	// Runs `omaremote-session <args>`, writes `input` on stdin when it is not undefined: a string as
	// it is (a password for `secret set`), anything else as JSON (arguments never go on the command
	// line). Then calls done(answer, text, exitCode): `answer` is
	// stdout as JSON, or null when it is not JSON (or there was none); exitCode -1 when the process
	// did not start, crashed or was stopped after the deadline.
	Q_INVOKABLE void call(const QStringList& args, const QJSValue& input, const QJSValue& done);
	// Starts it and lets it run on its own (launch, stop, forget, view, secret clear).
	Q_INVOKABLE bool detach(const QStringList& args);

private:
	QString m_bin;
};

// A file that is rewritten in place or replaced by a rename (connections.json, the sessions'
// changes file): `changed` once per burst of changes, also when the file appears after being gone.
class FileWatch : public QObject {
	Q_OBJECT
	QML_ELEMENT
	Q_PROPERTY(QString path READ path WRITE setPath NOTIFY pathChanged)

public:
	explicit FileWatch(QObject* parent = nullptr);
	QString path() const { return m_path; }
	void setPath(const QString& path);

signals:
	void pathChanged();
	void changed();

private:
	void rearm();

	QString m_path;
	QFileSystemWatcher m_watcher;
	QTimer m_settle;
};
