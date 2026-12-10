import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import DeskHatch
import "js/Plain.js" as Plain

// Settings: the sync section, and Import & Export. Sync: a folder something else keeps in step between systems
// (Nextcloud, Syncthing, ...), one file per system. The same keys as the Omarchy front end
// (Store.ui.sync), so one connections.json can serve both. Changes apply as they are made.
QQC2.ApplicationWindow {
    id: root

    // The file chooser could not open: the folder is typed instead.
    property bool noChooser: false
    property bool choosing: false

    function open() {
        show()
        raise()
        requestActivate()
    }

    // Through xdg-desktop-portal, whichever chooser the desktop set; answers {path} ("" when cancelled).
    function chooseFolder() {
        if (choosing)
            return
        choosing = true
        Backend.call(["pick", "folder", "--title", qsTr("Sync folder for OMARemote"), "--current", Sync.folder || "~"],
                     undefined, function (answer) {
            root.choosing = false
            if (!answer || answer.error) {
                root.noChooser = true
                return
            }
            if (answer.path)
                Sync.set("folder", answer.path)
        }, undefined, { deadline: 0 }) // the chooser stays open as long as the user takes
    }

    // The lines under Export and Import: what happened last (Store.ui.lastExport / lastImport).
    function lastLine(entry) {
        return entry && entry.at ? Qt.formatDateTime(new Date(entry.at * 1000), Locale.ShortFormat) + " — " : ""
    }

    function stamp(ms) {
        return Qt.formatTime(new Date(ms), Locale.ShortFormat)
    }

    title: qsTr("Settings — DeskHatch")
    width: Kirigami.Units.gridUnit * 34
    height: Kirigami.Units.gridUnit * 24
    minimumWidth: Kirigami.Units.gridUnit * 26
    minimumHeight: Kirigami.Units.gridUnit * 18
    color: Kirigami.Theme.backgroundColor

    Shortcut { sequences: [StandardKey.Close]; onActivated: root.close() }

    ImportPreview {}

    QQC2.ScrollView {
        anchors.fill: parent
        contentWidth: availableWidth

        Kirigami.FormLayout {
            width: parent.width - Kirigami.Units.largeSpacing * 2
            x: Kirigami.Units.largeSpacing

            Item { Kirigami.FormData.isSection: true; Kirigami.FormData.label: qsTr("Sync") }

            QQC2.Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                opacity: 0.7
                text: qsTr("Keep connections in step on every system through a folder that something else syncs. Each system writes its own file there. User names, passwords and extra arguments stay on this system.")
            }

            RowLayout {
                Kirigami.FormData.label: qsTr("Folder:")
                Layout.fillWidth: true
                QQC2.TextField {
                    id: folderField
                    Layout.fillWidth: true
                    readOnly: !root.noChooser
                    placeholderText: qsTr("No folder: sync is off")
                    text: Sync.folder
                    onEditingFinished: if (!readOnly && text.trim() !== Sync.folder) Sync.set("folder", text.trim())
                }
                QQC2.Button {
                    icon.name: "folder-open"
                    text: qsTr("Choose…")
                    enabled: !root.choosing
                    onClicked: root.chooseFolder()
                }
                QQC2.Button {
                    icon.name: "edit-clear"
                    display: QQC2.AbstractButton.IconOnly
                    text: qsTr("Stop Syncing")
                    enabled: Sync.enabled
                    QQC2.ToolTip.text: text // plain-ok: the constant text above
                    QQC2.ToolTip.visible: hovered
                    onClicked: Sync.set("folder", "")
                }
            }

            QQC2.TextField {
                Kirigami.FormData.label: qsTr("This system:")
                Layout.fillWidth: true
                placeholderText: Sync.systemName
                text: Sync.settings.system || ""
                onEditingFinished: if (text.trim() !== (Sync.settings.system || "")) Sync.set("system", text.trim())
                QQC2.ToolTip.text: Plain.plain(qsTr("Its file: %1").arg(Sync.ownFile))
                QQC2.ToolTip.visible: hovered
            }

            RowLayout {
                Kirigami.FormData.label: qsTr("Sync every:")
                QQC2.SpinBox {
                    from: 0
                    to: 1440
                    editable: true
                    value: Sync.interval
                    textFromValue: (value) => value === 0 ? qsTr("off") : qsTr("%1 min").arg(value)
                    valueFromText: (text) => { const n = parseInt(text); return isNaN(n) ? 0 : Math.max(0, Math.min(1440, n)) }
                    onValueModified: Sync.set("interval", value)
                }
            }

            QQC2.Switch {
                Kirigami.FormData.label: qsTr("When a file arrives:")
                text: qsTr("Sync within seconds")
                enabled: Sync.enabled
                checked: Sync.watch
                onToggled: Sync.set("watch", checked)
            }

            RowLayout {
                Kirigami.FormData.label: qsTr("Now:")
                QQC2.Button {
                    icon.name: "view-refresh"
                    text: qsTr("Sync Now")
                    enabled: Sync.enabled && !Sync.busy
                    onClicked: Sync.syncNow()
                }
                QQC2.BusyIndicator {
                    running: Sync.busy
                    visible: running
                    implicitWidth: Kirigami.Units.iconSizes.smallMedium
                    implicitHeight: implicitWidth
                }
            }

            QQC2.Label {
                Kirigami.FormData.label: qsTr("Last sync:")
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                color: Sync.lastError !== "" ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.textColor
                textFormat: Text.PlainText
                text: {
                    if (Sync.lastError !== "")
                        return Sync.lastError
                    if (!Sync.lastSync)
                        return Sync.enabled ? qsTr("Not yet") : qsTr("Sync is off")
                    const said = Sync.lastReport ? Sync.summary(Sync.lastReport) : ""
                    return root.stamp(Sync.lastSync) + " — " + (said || qsTr("nothing changed"))
                }
            }

            Item { Kirigami.FormData.isSection: true; Kirigami.FormData.label: qsTr("Import & Export") }

            QQC2.Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                opacity: 0.7
                text: qsTr("Export the connections to a file, or merge one in: an OMARemote export, or a file from the sync folder. User names, passwords and extra arguments stay on this system.")
            }

            RowLayout {
                Kirigami.FormData.label: qsTr("File:")
                Layout.fillWidth: true
                QQC2.TextField {
                    id: pathField
                    Layout.fillWidth: true
                    visible: Sync.noChooser
                    placeholderText: qsTr("Path of the file")
                    text: Sync.lastPath
                }
                QQC2.Button {
                    icon.name: "document-export"
                    text: qsTr("Export…")
                    enabled: !Sync.transferring && !Sync.choosing && Store.loaded
                    onClicked: Sync.exportVia(pathField.text)
                }
                QQC2.Button {
                    icon.name: "document-import"
                    text: qsTr("Import…")
                    enabled: !Sync.transferring && !Sync.choosing && Store.loaded && !Store.broken
                    onClicked: Sync.importVia(pathField.text)
                }
            }

            QQC2.Label {
                Kirigami.FormData.label: qsTr("Last export:")
                Layout.fillWidth: true
                visible: !!Store.ui.lastExport
                wrapMode: Text.WrapAnywhere
                textFormat: Text.PlainText
                text: Store.ui.lastExport ? root.lastLine(Store.ui.lastExport)
                      + qsTr("%1 connections to %2").arg(Store.ui.lastExport.connections).arg(Store.ui.lastExport.file) : ""
            }

            RowLayout {
                Kirigami.FormData.label: qsTr("From other clients:")
                QQC2.Button {
                    icon.name: "document-import"
                    text: qsTr("Remmina")
                    enabled: Sync.remminaFolders.length > 0 && !Sync.transferring && !Sync.choosing && Store.loaded && !Store.broken
                    onClicked: Sync.importRemmina()
                    QQC2.ToolTip.text: enabled ? Plain.plain(Sync.remminaFolders.join("\n")) : qsTr("No Remmina connections found on this system")
                    QQC2.ToolTip.visible: hovered
                }
                QQC2.Button {
                    icon.name: "document-import"
                    text: qsTr("~/.ssh/config")
                    enabled: Sync.sshConfigFound && !Sync.transferring && !Sync.choosing && Store.loaded && !Store.broken
                    onClicked: Sync.importSshConfig()
                    QQC2.ToolTip.text: enabled ? qsTr("The hosts in ~/.ssh/config") : qsTr("No ~/.ssh/config found") // plain-ok: constants
                    QQC2.ToolTip.visible: hovered
                }
                QQC2.Button {
                    icon.name: "document-import"
                    text: qsTr("1Remote…")
                    enabled: !Sync.transferring && !Sync.choosing && Store.loaded && !Store.broken
                    onClicked: Sync.import1Remote()
                    QQC2.ToolTip.text: qsTr("Pick a 1Remote database (a .db file, from Windows)")
                    QQC2.ToolTip.visible: hovered
                }
            }

            QQC2.Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                opacity: 0.7
                text: qsTr("Import… also reads .rdp files. You see what would be added before anything is.")
            }

            QQC2.Label {
                Kirigami.FormData.label: qsTr("Last import:")
                Layout.fillWidth: true
                visible: !!Store.ui.lastImport
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                text: Store.ui.lastImport ? root.lastLine(Store.ui.lastImport)
                      + qsTr("%1: %2 added, %3 updated").arg(Store.ui.lastImport.what).arg(Store.ui.lastImport.added).arg(Store.ui.lastImport.updated) : ""
            }
        }
    }
}
