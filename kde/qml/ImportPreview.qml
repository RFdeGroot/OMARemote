import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import "js/Format.js" as Format
import DeskHatch
import "js/Plain.js" as Plain

// What an import from another client (.rdp files, Remmina, ~/.ssh/config) would add, before it does:
// one row per connection found, the new ones switched on. What is here already, listed twice or
// cannot be taken in shows why and stays off. As ui/ImportCard.qml.
QQC2.Dialog {
    id: root

    readonly property var preview: Sync.importPreview
    readonly property var entries: preview ? preview.entries : []
    // ref -> true, for the rows switched on.
    property var picked: ({})
    readonly property var pickedRefs: entries.filter(e => pickable(e) && !!picked[e.ref]).map(e => e.ref)

    function pickable(e) {
        return e.status === "new" || e.status === "trashed"
    }
    function count(status) {
        return entries.filter(e => e.status === status).length
    }
    function statusText(e) {
        return e.status === "here" ? qsTr("already here")
             : e.status === "twice" ? qsTr("listed twice")
             : e.status === "trashed" ? qsTr("in Recently Deleted")
             : e.status === "invalid" ? String(e.reason || "") : ""
    }

    // entries may not follow yet: read the preview itself.
    onPreviewChanged: {
        const found = preview ? preview.entries : []
        const next = {}
        for (const e of found)
            if (e.status === "new")
                next[e.ref] = true
        picked = next
        if (preview)
            open()
        else
            close()
    }
    // Closed without Import: nothing is added.
    onClosed: Sync.importPreview = null

    modal: true
    parent: QQC2.Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(Kirigami.Units.gridUnit * 36, parent.width - Kirigami.Units.gridUnit * 2)
    height: Math.min(Kirigami.Units.gridUnit * 30, parent.height - Kirigami.Units.gridUnit * 2)
    title: Plain.plain(qsTr("Import from %1").arg(preview ? preview.title : ""))

    // accepted comes before the dialog closes, while the preview is still there.
    onAccepted: Sync.applyForeign(pickedRefs)

    footer: QQC2.DialogButtonBox {
        standardButtons: QQC2.DialogButtonBox.Cancel
        QQC2.Button {
            text: qsTr("Import %1").arg(root.pickedRefs.length) // plain-ok: a count
            icon.name: "document-import"
            enabled: root.pickedRefs.length > 0
            QQC2.DialogButtonBox.buttonRole: QQC2.DialogButtonBox.AcceptRole
        }
    }

    contentItem: ColumnLayout {
        spacing: Kirigami.Units.smallSpacing

        QQC2.Label {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            opacity: 0.7
            textFormat: Text.PlainText
            text: {
                const parts = [qsTr("%1 new").arg(root.count("new"))]
                if (root.count("here")) parts.push(qsTr("%1 already here").arg(root.count("here")))
                if (root.count("trashed")) parts.push(qsTr("%1 in Recently Deleted").arg(root.count("trashed")))
                if (root.count("twice")) parts.push(qsTr("%1 listed twice").arg(root.count("twice")))
                if (root.count("invalid")) parts.push(qsTr("%1 cannot be imported").arg(root.count("invalid")))
                return parts.join(" · ")
            }
        }

        ListView {
            id: list
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            model: root.entries
            QQC2.ScrollBar.vertical: QQC2.ScrollBar {}
            delegate: QQC2.CheckDelegate {
                id: row
                required property var modelData
                width: ListView.view.width
                enabled: root.pickable(modelData)
                checked: !!root.picked[modelData.ref]
                onToggled: {
                    const next = Object.assign({}, root.picked)
                    next[modelData.ref] = checked
                    root.picked = next
                }
                contentItem: RowLayout {
                    spacing: Kirigami.Units.smallSpacing
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 0
                        QQC2.Label {
                            Layout.fillWidth: true
                            elide: Text.ElideRight
                            textFormat: Text.PlainText
                            text: row.modelData.name
                        }
                        QQC2.Label {
                            Layout.fillWidth: true
                            elide: Text.ElideRight
                            textFormat: Text.PlainText
                            opacity: 0.7
                            font: Kirigami.Theme.smallFont
                            text: [row.modelData.protocol.toUpperCase() + "  "
                                   + (row.modelData.username ? row.modelData.username + "@" : "") + row.modelData.host
                                   + (row.modelData.port !== Format.defaultPort(row.modelData.protocol)
                                      ? ":" + row.modelData.port : "")
                                   // Where the sign-in goes too: a gateway is shown, never hidden.
                                   + (row.modelData.gateway ? "  " + qsTr("via gateway %1").arg(row.modelData.gateway) : ""),
                                   row.modelData.group].concat(row.modelData.notes || []).join("  ·  ")
                        }
                    }
                    QQC2.Label {
                        visible: text !== ""
                        Layout.maximumWidth: list.width * 0.35
                        elide: Text.ElideRight
                        textFormat: Text.PlainText
                        color: row.modelData.status === "invalid" ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.textColor
                        opacity: row.modelData.status === "invalid" ? 1 : 0.7
                        text: root.statusText(row.modelData)
                    }
                }
            }
        }

        QQC2.Label {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            visible: !!root.preview && root.preview.errors.length > 0
            color: Kirigami.Theme.negativeTextColor
            textFormat: Text.PlainText
            text: root.preview ? root.preview.errors.slice(0, 3).join("\n")
                  + (root.preview.errors.length > 3 ? "\n" + qsTr("… and %1 more").arg(root.preview.errors.length - 3) : "") : ""
        }
        QQC2.Label {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            opacity: 0.7
            text: qsTr("Connections that are here already stay exactly as they are, so importing again adds nothing twice. Passwords stay behind, and nothing turns off certificate checks or shares a folder: switch those on yourself where you want them.")
        }
    }
}
