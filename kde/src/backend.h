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
	// `env` (optional): a JS object of strings, added to this process's environment. For what must
	// not go on the command line (the allow lists of `sync`, as JSON).
	Q_INVOKABLE void call(const QStringList& args, const QJSValue& input, const QJSValue& done);
	Q_INVOKABLE void call(const QStringList& args, const QJSValue& input, const QJSValue& done, const QJSValue& env);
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

// Notices a file arriving in a sync folder. A Flatpak sees the folder through the document portal
// (/run/user/<uid>/doc/...), where inotify never reports what the host changes: so it looks, every
// `interval` ms, at the names, times and sizes of `*.omaremote.json` (never at their contents).
// `changed` when that differs from the last look; the first look only records. `ignore` is this
// system's own file, whose writes are not news. A local folder is also watched, for speed.
class FolderPoll : public QObject {
	Q_OBJECT
	QML_ELEMENT
	Q_PROPERTY(QString folder READ folder WRITE setFolder NOTIFY folderChanged)
	Q_PROPERTY(QString ignore READ ignore WRITE setIgnore NOTIFY ignoreChanged)
	Q_PROPERTY(int interval READ interval WRITE setInterval NOTIFY intervalChanged)
	Q_PROPERTY(bool active READ active WRITE setActive NOTIFY activeChanged)

public:
	explicit FolderPoll(QObject* parent = nullptr);
	QString folder() const { return m_folder; }
	QString ignore() const { return m_ignore; }
	int interval() const { return m_timer.interval(); }
	bool active() const { return m_active; }
	void setFolder(const QString& folder);
	void setIgnore(const QString& ignore);
	void setInterval(int ms);
	void setActive(bool active);

signals:
	void folderChanged();
	void ignoreChanged();
	void intervalChanged();
	void activeChanged();
	void changed();

private:
	void rearm();
	void scan();

	QString m_folder;
	QString m_ignore;
	bool m_active = false;
	bool m_seen = false;
	QStringList m_last;
	QTimer m_timer;
	QTimer m_settle;
	QFileSystemWatcher m_watcher;
};
