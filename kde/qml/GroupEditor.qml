import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import DeskHatch
import "js/Limits.js" as Limits
import "js/Plain.js" as Plain

// A group of connections: its name, a credential set and any connection setting. A setting left at
// "—" is not set by the group; its connections decide it themselves. Also makes new groups (open
// with "") and deletes them: their connections stay, without a group. As the Omarchy front end's
// ui/GroupEditor.qml (without what only Hyprland has: hotkey windows, the Super key).
QQC2.ApplicationWindow {
    id: root

    // The group as saved ("" while making a new one) and the name in the field.
    property string originalName: ""
    property string name: ""
    readonly property bool isNew: originalName === ""
    property string credential: ""          // set id, "" for none, "new" while creating one
    property var settings: ({})             // only the keys the group sets
    property bool apply: true
    // A credential set being created here.
    property string newUser: ""
    property string newDomain: ""
    property string newPassword: ""
    property bool newSave: true
    property bool saving: false
    property string error: ""
    // Counts every opening and closing: what finishes later only closes the window when the user
    // is still in the editor it saved from.
    property int serial: 0

    signal saved(string name)
    signal deleted(string name)
    signal renamed(string from, string to)

    readonly property int members: { Store.connections; return isNew ? 0 : Store.membersOf(originalName) }

    // groupName: the group to edit, "" for a new one. focusName: Rename…, the name selected.
    function open(groupName, focusName) {
        serial++
        originalName = groupName || ""
        name = originalName
        const g = Store.group(originalName)
        credential = g.credential
        settings = JSON.parse(JSON.stringify(g.settings))
        apply = true
        newUser = newDomain = newPassword = ""
        newSave = true
        error = ""
        saving = false
        show()
        raise()
        requestActivate()
        nameField.forceActiveFocus()
        if (focusName)
            nameField.selectAll()
    }

    function value(key) {
        return settings[key] === undefined ? "" : String(settings[key])
    }

    // "" removes the key: the group stops setting it.
    function setting(key, v) {
        const next = Object.assign({}, settings)
        if (v === "" || v === undefined || v === null)
            delete next[key]
        else
            next[key] = v
        settings = next
    }

    function setBool(key, v) {
        setting(key, v === "" ? "" : v === "on")
    }

    function boolValue(key) {
        return settings[key] === undefined ? "" : (settings[key] ? "on" : "off")
    }

    // The group in steps, each only after the one before it is on disk and shown: a credential set
    // (if a new one is asked for), the group (made or renamed), then its settings. A step that fails
    // leaves the window open on what is true now (the set that was made, the group's new name), so a
    // second Save does not repeat what went through.
    function save() {
        if (saving)
            return
        const clean = name.trim()
        if (clean === "") {
            error = qsTr("A group needs a name.")
            nameField.forceActiveFocus()
            return
        }
        if (Store.groupExists(clean, originalName)) {
            error = qsTr("There is a group named %1 already.").arg(clean)
            return
        }
        if (credential === "new" && newUser.trim() === "") {
            error = qsTr("A credential set needs a user name.")
            return
        }
        const full = (isNew ? Store.groupFull(clean) : "") || (credential === "new" ? Store.credentialsFull() : "")
        if (full !== "") {
            error = full
            return
        }
        const s = Object.assign({}, settings)
        if (s.display === "fixed") {
            s.width = s.width || 1920
            s.height = s.height || 1080
        } else {
            delete s.width
            delete s.height
        }
        error = ""
        saving = true
        const mine = serial
        const from = originalName
        const fail = function (text) {
            root.saving = false
            if (mine === root.serial)
                root.error = text
        }
        const saveWith = function (credentialId) {
            const finish = function () {
                Store.run("set-group", { name: clean, credential: credentialId, settings: s, applyToMembers: !!(apply && from !== "") }, function () {
                    root.saving = false
                    if (mine === root.serial && root.visible) {
                        root.close()
                        root.saved(clean)
                    }
                }, fail)
            }
            if (from === clean) {
                finish()
                return
            }
            const first = from === "" ? ["create-group", { name: clean }] : ["rename-group", { from: from, to: clean }]
            Store.run(first[0], first[1], function () {
                // It is on disk and shown: a failure of the next step starts from there.
                if (mine === root.serial)
                    root.originalName = clean
                if (from !== "")
                    root.renamed(from, clean)
                finish()
            }, fail)
        }
        if (credential === "new") {
            const set = { username: newUser.trim(), domain: newDomain.trim(), savePassword: newSave }
            const typed = newPassword
            Store.run("upsert-credential", { credential: set }, function (answer) {
                const made = answer.id
                if (mine === root.serial) {
                    root.credential = made
                    root.newPassword = ""
                }
                if (newSave && typed !== "") {
                    Secrets.set("credential", made, typed, function (ok) {
                        if (ok)
                            saveWith(made)
                        else
                            fail(qsTr("The credential set was made, but its password could not be stored in the keyring (is the wallet open?). Save again to retry."))
                    })
                } else {
                    saveWith(made)
                }
            }, fail)
        } else {
            saveWith(credential)
        }
    }

    onClosing: serial++
    // A typed password does not outlive the editor, saved or not.
    onVisibleChanged: if (!visible) newPassword = ""

    title: isNew ? qsTr("New Group") : qsTr("Edit Group — %1").arg(originalName)
    modality: Qt.WindowModal
    width: Kirigami.Units.gridUnit * 34
    height: Kirigami.Units.gridUnit * 34
    minimumWidth: Kirigami.Units.gridUnit * 26
    minimumHeight: Kirigami.Units.gridUnit * 20
    color: Kirigami.Theme.backgroundColor

    readonly property var notSet: [{ value: "", text: "—" }]
    readonly property var onOff: [{ value: "", text: "—" }, { value: "on", text: qsTr("On") }, { value: "off", text: qsTr("Off") }]

    component Field: ColumnLayout {
        id: field
        property string help: ""
        default property alias content: slot.data
        spacing: 0
        RowLayout {
            id: slot
            spacing: Kirigami.Units.smallSpacing
        }
        QQC2.Label {
            visible: field.help !== ""
            textFormat: Text.PlainText
            text: field.help
            font: Kirigami.Theme.smallFont
            opacity: 0.7
            wrapMode: Text.Wrap
            Layout.maximumWidth: Kirigami.Units.gridUnit * 22
        }
    }

    Kirigami.PromptDialog {
        id: deleteDialog
        title: Plain.plain(qsTr("Delete group \"%1\"?").arg(root.originalName))
        subtitle: root.members > 0 // plain-ok: constants
                  ? qsTr("Its %n connection(s) stay, without a group.", "", root.members)
                  : qsTr("The group has no connections.")
        standardButtons: Kirigami.Dialog.Ok | Kirigami.Dialog.Cancel
        onAccepted: {
            root.saving = true
            const mine = root.serial
            const gone = root.originalName
            Store.deleteGroup(gone, function () {
                root.saving = false
                root.deleted(gone)
                if (mine === root.serial)
                    root.close()
            })
        }
    }

    header: Kirigami.InlineMessage {
        visible: root.error !== ""
        type: Kirigami.MessageType.Error
        text: Plain.plain(root.error)
        showCloseButton: true
        onVisibleChanged: if (!visible) root.error = ""
    }

    QQC2.ScrollView {
        id: scroll
        anchors.fill: parent
        contentWidth: availableWidth
        Kirigami.FormLayout {
            width: scroll.availableWidth

            QQC2.Label {
                Kirigami.FormData.isSection: false
                wrapMode: Text.Wrap
                Layout.maximumWidth: Kirigami.Units.gridUnit * 24
                opacity: 0.7
                textFormat: Text.PlainText
                text: root.isNew ? qsTr("Then drag connections onto it in the sidebar, or choose it in a connection's editor.")
                      : qsTr("%n connection(s). Settings left at — are up to each connection.", "", root.members)
            }

            Kirigami.Separator { Kirigami.FormData.isSection: true; Kirigami.FormData.label: qsTr("Group") }
            Field {
                Kirigami.FormData.label: qsTr("Name:")
                help: root.isNew || root.name.trim() === root.originalName ? "" : qsTr("Renames it for its connections too")
                QQC2.TextField {
                    id: nameField
                    maximumLength: Limits.name
                    placeholderText: qsTr("Servers")
                    text: root.name
                    onTextEdited: { root.name = text; root.error = "" }
                }
            }

            Kirigami.Separator { Kirigami.FormData.isSection: true; Kirigami.FormData.label: qsTr("Credentials") }
            Field {
                Kirigami.FormData.label: qsTr("Credentials:")
                help: qsTr("Used by connections set to inherit")
                Choice {
                    value: root.credential
                    options: {
                        Store.credentials
                        const out = [{ value: "", text: qsTr("None") }]
                        for (let i = 0; i < Store.credentials.length; i++)
                            out.push({ value: Store.credentials[i].id, text: Store.credentialLabel(Store.credentials[i]) })
                        out.push({ value: "new", text: qsTr("New credential set…") })
                        return out
                    }
                    onPicked: v => root.credential = v
                }
            }
            QQC2.TextField {
                Kirigami.FormData.label: qsTr("User name:")
                visible: root.credential === "new"
                maximumLength: Limits.user
                placeholderText: qsTr("administrator")
                text: root.newUser
                onTextEdited: root.newUser = text
            }
            QQC2.TextField {
                Kirigami.FormData.label: qsTr("Domain:")
                visible: root.credential === "new"
                maximumLength: Limits.domain
                placeholderText: qsTr("optional, e.g. example.lan")
                text: root.newDomain
                onTextEdited: root.newDomain = text
            }
            QQC2.TextField {
                Kirigami.FormData.label: qsTr("Password:")
                visible: root.credential === "new"
                maximumLength: Limits.password
                echoMode: TextInput.Password
                placeholderText: root.newSave ? qsTr("password") : qsTr("asked when connecting")
                text: root.newPassword
                onTextEdited: { root.newPassword = text; if (text !== "") root.newSave = true }
            }
            Field {
                visible: root.credential === "new"
                help: qsTr("Password in your keyring")
                QQC2.CheckBox {
                    text: qsTr("Save credentials")
                    checked: root.newSave
                    onToggled: root.newSave = checked
                }
            }

            Kirigami.Separator { Kirigami.FormData.isSection: true; Kirigami.FormData.label: qsTr("Display (RDP)") }
            Field {
                Kirigami.FormData.label: qsTr("Resolution:")
                Choice {
                    value: root.value("display")
                    options: root.notSet.concat([{ value: "fit", text: qsTr("Fit window") }, { value: "fixed", text: qsTr("Fixed") }])
                             .concat(root.value("display") === "fullscreen" ? [{ value: "fullscreen", text: qsTr("Fullscreen") }] : [])
                    onPicked: v => root.setting("display", v)
                }
            }
            Field {
                Kirigami.FormData.label: qsTr("Size:")
                visible: root.value("display") === "fixed"
                QQC2.TextField {
                    Layout.preferredWidth: Kirigami.Units.gridUnit * 5
                    maximumLength: Limits.size
                    placeholderText: "1920"
                    text: root.value("width")
                    validator: IntValidator { bottom: 640; top: 8192 }
                    onTextEdited: root.setting("width", parseInt(text) || "")
                }
                QQC2.Label { text: "×" }
                QQC2.TextField {
                    Layout.preferredWidth: Kirigami.Units.gridUnit * 5
                    maximumLength: Limits.size
                    placeholderText: "1080"
                    text: root.value("height")
                    validator: IntValidator { bottom: 480; top: 8192 }
                    onTextEdited: root.setting("height", parseInt(text) || "")
                }
            }
            Field {
                Kirigami.FormData.label: qsTr("Scale:")
                Choice {
                    value: root.value("scale")
                    options: root.notSet.concat([{ value: "auto", text: qsTr("Auto") }, { value: "100", text: "100%" }, { value: "125", text: "125%" },
                                                 { value: "150", text: "150%" }, { value: "175", text: "175%" }, { value: "200", text: "200%" }])
                    onPicked: v => root.setting("scale", v === "" || v === "auto" ? v : parseInt(v))
                }
            }

            Kirigami.Separator { Kirigami.FormData.isSection: true; Kirigami.FormData.label: qsTr("Devices") }
            Field {
                Kirigami.FormData.label: qsTr("Clipboard:")
                Choice { value: root.boolValue("clipboard"); options: root.onOff; onPicked: v => root.setBool("clipboard", v) }
            }
            Field {
                Kirigami.FormData.label: qsTr("Sound:")
                Choice {
                    value: root.value("audio")
                    options: root.notSet.concat([{ value: "local", text: qsTr("Here") }, { value: "remote", text: qsTr("On remote") }, { value: "off", text: qsTr("Off") }])
                    onPicked: v => root.setting("audio", v)
                }
            }
            Field {
                Kirigami.FormData.label: qsTr("Microphone:")
                Choice { value: root.boolValue("microphone"); options: root.onOff; onPicked: v => root.setBool("microphone", v) }
            }
            Field {
                Kirigami.FormData.label: qsTr("Home folder:")
                Choice { value: root.boolValue("homeDrive"); options: root.onOff; onPicked: v => root.setBool("homeDrive", v) }
            }
            Field {
                Kirigami.FormData.label: qsTr("Unlock on return:")
                help: qsTr("Reconnect when back after")
                Choice {
                    value: root.value("unlockAfter")
                    options: root.notSet.concat([{ value: "0", text: qsTr("Off") }, { value: "5", text: qsTr("5 minutes") }, { value: "10", text: qsTr("10 minutes") },
                                                 { value: "15", text: qsTr("15 minutes") }, { value: "30", text: qsTr("30 minutes") },
                                                 { value: "60", text: qsTr("60 minutes") }])
                    onPicked: v => root.setting("unlockAfter", v === "" ? "" : Number(v))
                }
            }

            Kirigami.Separator { Kirigami.FormData.isSection: true; Kirigami.FormData.label: "VNC" }
            Field {
                Kirigami.FormData.label: qsTr("Scaling:")
                Choice {
                    value: root.value("vncScaling")
                    options: root.notSet.concat([{ value: "fit", text: qsTr("Fit window") }, { value: "native", text: qsTr("Native") }, { value: "resize", text: qsTr("Resize remote") }])
                    onPicked: v => root.setting("vncScaling", v)
                }
            }
            Field {
                Kirigami.FormData.label: qsTr("Quality:")
                Choice {
                    value: root.value("vncQuality")
                    options: root.notSet.concat([{ value: "auto", text: qsTr("Auto") }, { value: "high", text: qsTr("High") }, { value: "low", text: qsTr("Low") }])
                    onPicked: v => root.setting("vncQuality", v)
                }
            }
            Field {
                Kirigami.FormData.label: qsTr("View only:")
                Choice { value: root.boolValue("viewOnly"); options: root.onOff; onPicked: v => root.setBool("viewOnly", v) }
            }

            Kirigami.Separator { Kirigami.FormData.isSection: true; Kirigami.FormData.label: qsTr("Connection (RDP)") }
            Field {
                Kirigami.FormData.label: qsTr("Security:")
                Choice {
                    value: root.value("security")
                    options: root.notSet.concat([{ value: "auto", text: qsTr("Auto") }, { value: "nla", text: "NLA" }, { value: "tls", text: "TLS" }, { value: "rdp", text: "RDP" }])
                    onPicked: v => root.setting("security", v)
                }
            }
            Field {
                Kirigami.FormData.label: qsTr("Network:")
                Choice {
                    value: root.value("network")
                    options: root.notSet.concat([{ value: "auto", text: qsTr("Auto") }, { value: "lan", text: "LAN" }, { value: "broadband", text: qsTr("Broadband") }, { value: "modem", text: qsTr("Slow") }])
                    onPicked: v => root.setting("network", v)
                }
            }
            Field {
                Kirigami.FormData.label: qsTr("Ignore certificate:")
                Choice { value: root.boolValue("ignoreCert"); options: root.onOff; onPicked: v => root.setBool("ignoreCert", v) }
            }
            Field {
                Kirigami.FormData.label: qsTr("Gateway:")
                help: qsTr("Empty: not set")
                QQC2.TextField {
                    maximumLength: Limits.host
                    placeholderText: "gateway.example.lan"
                    text: root.value("gateway")
                    onTextEdited: root.setting("gateway", text.trim())
                }
            }
            Field {
                Kirigami.FormData.label: qsTr("Kerberos KDC:")
                help: qsTr("Empty: not set")
                QQC2.TextField {
                    maximumLength: Limits.hostList
                    placeholderText: "dc1.example.lan, dc2.example.lan"
                    text: root.value("kdc")
                    onTextEdited: root.setting("kdc", text.trim())
                }
            }
        }
    }

    footer: ColumnLayout {
        spacing: 0
        Kirigami.Separator { Layout.fillWidth: true; visible: root.members > 0 }
        QQC2.CheckBox {
            visible: root.members > 0
            Layout.margins: Kirigami.Units.smallSpacing
            checked: root.apply
            onToggled: root.apply = checked
            text: qsTr("Apply to the %n connection(s) in this group: their own values for these settings go", "", root.members) // plain-ok: constants
                  + (root.credential ? qsTr(", and they inherit its credentials") : "")
        }
        QQC2.DialogButtonBox {
            Layout.fillWidth: true
            QQC2.Button {
                visible: !root.isNew
                text: qsTr("Delete…")
                icon.name: "edit-delete"
                enabled: !root.saving
                QQC2.DialogButtonBox.buttonRole: QQC2.DialogButtonBox.ActionRole
                onClicked: deleteDialog.open()
            }
            QQC2.Button {
                text: qsTr("Save")
                icon.name: "document-save"
                enabled: !root.saving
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
    Shortcut { sequences: ["Ctrl+Return", "Ctrl+Enter", StandardKey.Save]; onActivated: root.save() }
}
