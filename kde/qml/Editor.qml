import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import QtQuick.Window
import org.kde.kirigami as Kirigami
import DeskHatch
import "js/Format.js" as Format
import "js/Limits.js" as Limits

// Edit or create a connection, in its own window as KDE apps edit things (Konsole's profiles).
// Passwords are not here yet.
Window {
    id: root

    // The connection as it was opened: a copy of the resolved one, or the blank of a group.
    property var connection: ({})
    readonly property bool isNew: !connection.id
    property bool saving: false
    property string error: ""

    // The saved connection's id, once it is on disk and shown.
    signal saved(string id)

    readonly property string protocol: protocolBox.currentValue || "rdp"
    readonly property bool isRdp: protocol === "rdp"
    readonly property bool isVnc: protocol === "vnc"
    readonly property bool isSsh: protocol === "ssh" || protocol === "gliff"
    readonly property bool ownCredential: (connection.credential || "custom") === "custom"
    property int lastDefaultPort: 3389

    // c: a resolved connection to edit (a copy is made), or null for a new one in `group`.
    function open(c, group) {
        connection = c ? JSON.parse(JSON.stringify(c)) : Store.blankIn(group || "")
        error = ""
        saving = false
        nameField.text = connection.name || ""
        protocolBox.currentIndex = Math.max(0, protocolBox.indexOfValue(connection.protocol || "rdp"))
        hostField.text = connection.host || ""
        lastDefaultPort = Format.defaultPort(connection.protocol)
        portField.text = String(connection.port || lastDefaultPort)
        groupBox.editText = connection.group || ""
        userField.text = connection.username || ""
        domainField.text = connection.domain || ""
        keyField.text = connection.sshKey || ""
        sizeBox.currentIndex = sizeBox.indexOfValue(connection.display || "fit")
        widthField.value = connection.width || 1920
        heightField.value = connection.height || 1080
        scaleBox.currentIndex = scaleBox.indexOfValue(String(connection.scale || "auto"))
        vncBox.currentIndex = vncBox.indexOfValue(connection.vncScaling || "fit")
        clipboardBox.checked = connection.clipboard !== false
        soundBox.currentIndex = soundBox.indexOfValue(connection.audio || "local")
        show()
        raise()
        requestActivate()
        nameField.forceActiveFocus()
    }

    function save() {
        if (saving)
            return
        const c = Object.assign({}, connection)
        c.name = nameField.text.trim()
        c.protocol = protocol
        c.host = hostField.text.trim()
        c.port = parseInt(portField.text) || Format.defaultPort(protocol)
        c.group = groupBox.editText.trim()
        if (ownCredential) {
            if (!isVnc)
                c.username = userField.text.trim()
            if (isRdp)
                c.domain = domainField.text.trim()
        }
        if (isSsh)
            c.sshKey = keyField.text.trim()
        if (isRdp) {
            if (sizeBox.currentIndex >= 0)
                c.display = sizeBox.currentValue
            c.width = widthField.value
            c.height = heightField.value
            if (scaleBox.currentIndex >= 0)
                c.scale = scaleBox.currentValue === "auto" ? "auto" : parseInt(scaleBox.currentValue)
            if (soundBox.currentIndex >= 0)
                c.audio = soundBox.currentValue
        }
        if (isVnc && vncBox.currentIndex >= 0)
            c.vncScaling = vncBox.currentValue
        c.clipboard = clipboardBox.checked
        error = ""
        saving = true
        Store.run("upsert", { connection: c }, function (answer) {
            root.saving = false
            if (root.visible) {
                root.close()
                root.saved(answer.id || c.id || "")
            }
        })
    }

    Connections {
        target: Store
        // The Store shows the error too; the editor stays open and says it as well.
        function onFailed(text) {
            if (root.saving) {
                root.saving = false
                root.error = text
            }
        }
    }

    modality: Qt.WindowModal
    title: isNew ? qsTr("New Connection") : qsTr("Edit Connection — %1").arg(connection.name || "")
    width: Kirigami.Units.gridUnit * 30
    height: Kirigami.Units.gridUnit * 32
    minimumWidth: Kirigami.Units.gridUnit * 24
    minimumHeight: Kirigami.Units.gridUnit * 20
    color: Kirigami.Theme.backgroundColor

    QQC2.Page {
        anchors.fill: parent
        contentItem: ColumnLayout {
            spacing: 0
            Kirigami.InlineMessage {
                Layout.fillWidth: true
                visible: root.error !== ""
                type: Kirigami.MessageType.Error
                text: qsTr("Not saved: %1").arg(root.error)
                showCloseButton: true
                onVisibleChanged: if (!visible) root.error = ""
            }
            QQC2.ScrollView {
                Layout.fillWidth: true
                Layout.fillHeight: true
                contentWidth: availableWidth
                Kirigami.FormLayout {
                    width: parent.width
                    QQC2.TextField { id: nameField; Kirigami.FormData.label: qsTr("Name:"); maximumLength: Limits.name }
                    QQC2.ComboBox {
                        id: protocolBox
                        Kirigami.FormData.label: qsTr("Protocol:")
                        textRole: "text"
                        valueRole: "value"
                        model: [{ text: qsTr("RDP (Windows)"), value: "rdp" }, { text: "VNC", value: "vnc" },
                                { text: "SSH", value: "ssh" }, { text: qsTr("Gliff (Omarchy)"), value: "gliff" }]
                        onActivated: {
                            // The port follows the protocol while it is still the old one's own.
                            if (parseInt(portField.text) === root.lastDefaultPort || portField.text === "") {
                                root.lastDefaultPort = Format.defaultPort(currentValue)
                                portField.text = String(root.lastDefaultPort)
                            } else {
                                root.lastDefaultPort = Format.defaultPort(currentValue)
                            }
                        }
                    }
                    QQC2.TextField { id: hostField; Kirigami.FormData.label: qsTr("Host:"); placeholderText: qsTr("name or address"); maximumLength: Limits.host }
                    QQC2.TextField {
                        id: portField
                        Kirigami.FormData.label: qsTr("Port:")
                        maximumLength: Limits.port
                        validator: IntValidator { bottom: 1; top: 65535 }
                    }
                    QQC2.ComboBox { id: groupBox; Kirigami.FormData.label: qsTr("Group:"); model: Store.groups; editable: true }

                    Kirigami.Separator { Kirigami.FormData.isSection: true; Kirigami.FormData.label: qsTr("Sign In") }
                    QQC2.TextField {
                        id: userField
                        Kirigami.FormData.label: qsTr("User:")
                        visible: root.ownCredential && !root.isVnc
                        placeholderText: qsTr("Asked when connecting")
                        maximumLength: Limits.user
                    }
                    QQC2.TextField {
                        id: domainField
                        Kirigami.FormData.label: qsTr("Domain:")
                        visible: root.ownCredential && root.isRdp
                        placeholderText: "example.lan"
                        maximumLength: Limits.domain
                    }
                    QQC2.Label {
                        Kirigami.FormData.label: qsTr("Credentials:")
                        visible: !root.ownCredential
                        text: {
                            const k = Store.credential(root.connection.credential)
                            return k ? (k.domain ? k.domain + "\\" + k.username : k.username) : qsTr("A shared credential set")
                        }
                    }
                    QQC2.TextField {
                        id: keyField
                        Kirigami.FormData.label: qsTr("Key:")
                        visible: root.isSsh
                        placeholderText: "~/.ssh/id_ed25519"
                        maximumLength: Limits.path
                    }

                    Kirigami.Separator { Kirigami.FormData.isSection: true; Kirigami.FormData.label: qsTr("Display") }
                    QQC2.ComboBox {
                        id: sizeBox
                        Kirigami.FormData.label: qsTr("Size:")
                        visible: root.isRdp
                        textRole: "text"
                        valueRole: "value"
                        model: [{ text: qsTr("Follow the window"), value: "fit" }, { text: qsTr("Fixed size"), value: "fixed" }]
                    }
                    RowLayout {
                        Kirigami.FormData.label: qsTr("Fixed size:")
                        visible: root.isRdp && sizeBox.currentValue === "fixed"
                        QQC2.SpinBox { id: widthField; from: 320; to: 8192; editable: true }
                        QQC2.Label { text: "×" }
                        QQC2.SpinBox { id: heightField; from: 200; to: 8192; editable: true }
                    }
                    QQC2.ComboBox {
                        id: scaleBox
                        Kirigami.FormData.label: qsTr("Scale:")
                        visible: root.isRdp
                        textRole: "text"
                        valueRole: "value"
                        model: [{ text: qsTr("Like this screen"), value: "auto" }, { text: "100%", value: "100" },
                                { text: "125%", value: "125" }, { text: "150%", value: "150" }, { text: "200%", value: "200" }]
                    }
                    QQC2.ComboBox {
                        id: vncBox
                        Kirigami.FormData.label: qsTr("Scaling:")
                        visible: root.isVnc
                        textRole: "text"
                        valueRole: "value"
                        model: [{ text: qsTr("Fit to the window"), value: "fit" }, { text: qsTr("Native size"), value: "native" },
                                { text: qsTr("Resize the remote screen"), value: "resize" }]
                    }
                    QQC2.CheckBox { id: clipboardBox; Kirigami.FormData.label: qsTr("Clipboard:"); text: qsTr("Share with the remote computer") }
                    QQC2.ComboBox {
                        id: soundBox
                        Kirigami.FormData.label: qsTr("Sound:")
                        visible: root.isRdp
                        textRole: "text"
                        valueRole: "value"
                        model: [{ text: qsTr("Play here"), value: "local" }, { text: qsTr("Play on the remote computer"), value: "remote" },
                                { text: qsTr("Off"), value: "off" }]
                    }
                }
            }
        }
        footer: QQC2.DialogButtonBox {
            QQC2.Button {
                text: qsTr("Save")
                icon.name: "document-save"
                enabled: !root.saving && hostField.text.trim() !== ""
                QQC2.DialogButtonBox.buttonRole: QQC2.DialogButtonBox.AcceptRole
            }
            QQC2.Button {
                text: qsTr("Cancel")
                icon.name: "dialog-cancel"
                QQC2.DialogButtonBox.buttonRole: QQC2.DialogButtonBox.RejectRole
            }
            onAccepted: root.save()
            onRejected: root.close()
        }
    }
    Shortcut { sequences: [StandardKey.Cancel]; onActivated: root.close() }
    Shortcut { sequences: ["Ctrl+Return", "Ctrl+Enter"]; onActivated: root.save() }
}
