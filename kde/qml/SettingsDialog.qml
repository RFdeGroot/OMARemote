import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import DeskHatch

// Settings. For now the sync section: a folder something else keeps in step between systems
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
        })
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

    Kirigami.FormLayout {
        anchors.fill: parent
        anchors.margins: Kirigami.Units.largeSpacing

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
                QQC2.ToolTip.text: text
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
            QQC2.ToolTip.text: qsTr("Its file: %1").arg(Sync.ownFile)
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
            text: {
                if (Sync.lastError !== "")
                    return Sync.lastError
                if (!Sync.lastSync)
                    return Sync.enabled ? qsTr("Not yet") : qsTr("Sync is off")
                const said = Sync.lastReport ? Sync.summary(Sync.lastReport) : ""
                return root.stamp(Sync.lastSync) + " — " + (said || qsTr("nothing changed"))
            }
        }
    }
}
