import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import DeskHatch
import "js/Limits.js" as Limits
import "js/Plain.js" as Plain

// One shared credential set: user name, domain, and optionally a password in the keyring.
// As the Omarchy front end's ui/CredentialEditor.qml. Connections and groups pick a set by name;
// they never hold its password.
QQC2.ApplicationWindow {
    id: root

    property var cred: ({})
    readonly property bool isNew: !cred.id
    property bool saving: false
    property string error: ""
    // Counts every opening and closing: what finishes later only closes the window when the user
    // is still in the editor it saved from.
    property int serial: 0
    property string password: ""
    property bool passwordTouched: false

    signal saved(string id)

    readonly property var users: { Store.connections; Store.groupSettings; return cred.id ? Store.credentialUsers(cred.id) : { connections: 0, groups: 0 } }
    readonly property bool hasStoredPassword: !!cred.id && Secrets.stored("credential", cred.id) === true

    // c: a credential set to edit (a copy is made), or null for a new one.
    function open(c) {
        serial++
        cred = c ? JSON.parse(JSON.stringify(c)) : { username: "", domain: "", savePassword: true }
        password = ""
        passwordTouched = false
        error = ""
        saving = false
        if (cred.id && cred.savePassword)
            Secrets.check("credential", cred.id)
        show()
        raise()
        requestActivate()
        userField.forceActiveFocus()
    }

    function set(key, value) {
        const next = Object.assign({}, cred)
        next[key] = value
        cred = next
    }

    // Saves the set, then its password in the keyring (or takes it out when the set keeps none).
    // The set is on disk after the first step: a failure of the second leaves the window open on it.
    function save() {
        if (saving)
            return
        const username = String(cred.username || "").trim()
        if (username === "") {
            error = qsTr("A credential set needs a user name.")
            userField.forceActiveFocus()
            return
        }
        const full = isNew ? Store.credentialsFull() : ""
        if (full !== "") {
            error = full
            return
        }
        error = ""
        saving = true
        const mine = serial
        const typed = password
        const touched = passwordTouched
        const keep = !!cred.savePassword
        const set = { id: cred.id, username: username, domain: String(cred.domain || "").trim(), savePassword: keep }
        const fail = function (text) {
            root.saving = false
            if (mine === root.serial)
                root.error = text
        }
        Store.run("upsert-credential", { credential: set }, function (answer) {
            const id = answer.id
            if (mine === root.serial)
                root.set("id", id)
            const finish = function () {
                root.saving = false
                if (mine === root.serial && root.visible) {
                    root.close()
                    root.saved(id)
                }
            }
            if (!keep) {
                Secrets.clear("credential", id)
                finish()
            } else if (touched && typed !== "") {
                Secrets.set("credential", id, typed, function (ok) {
                    if (ok) {
                        if (mine === root.serial) {
                            root.password = ""
                            root.passwordTouched = false
                        }
                        finish()
                    } else {
                        fail(qsTr("Saved, but the password could not be stored in the keyring (is the wallet open?). Save again to retry."))
                    }
                })
            } else {
                finish()
            }
        }, fail)
    }

    onClosing: serial++
    // A typed password does not outlive the editor, saved or not.
    onVisibleChanged: if (!visible) {
        password = ""
        passwordTouched = false
    }

    title: isNew ? qsTr("New Credential Set") : qsTr("Edit Credential Set — %1").arg(Store.credentialLabel(cred))
    modality: Qt.WindowModal
    width: Kirigami.Units.gridUnit * 28
    height: Kirigami.Units.gridUnit * 18
    minimumWidth: Kirigami.Units.gridUnit * 22
    minimumHeight: Kirigami.Units.gridUnit * 14
    color: Kirigami.Theme.backgroundColor

    Kirigami.PromptDialog {
        id: deleteDialog
        title: Plain.plain(qsTr("Delete \"%1\"?").arg(Store.credentialLabel(root.cred)))
        subtitle: root.users.connections || root.users.groups // plain-ok: constants
                  ? qsTr("Its connections will ask for credentials. Its password leaves the keyring.")
                  : qsTr("Its password leaves the keyring.")
        standardButtons: Kirigami.Dialog.Ok | Kirigami.Dialog.Cancel
        onAccepted: {
            root.saving = true
            const mine = root.serial
            Store.deleteCredential(root.cred.id, function () {
                root.saving = false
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

    Kirigami.FormLayout {
        anchors.fill: parent
        anchors.margins: Kirigami.Units.largeSpacing

        QQC2.Label {
            visible: !root.isNew
            Kirigami.FormData.label: qsTr("Used by:")
            textFormat: Text.PlainText
            text: root.users.connections + " " + (root.users.connections === 1 ? qsTr("connection") : qsTr("connections"))
                  + (root.users.groups ? qsTr(" and ") + root.users.groups + " " + (root.users.groups === 1 ? qsTr("group") : qsTr("groups")) : "")
        }
        QQC2.TextField {
            id: userField
            Kirigami.FormData.label: qsTr("User name:")
            maximumLength: Limits.user
            placeholderText: qsTr("administrator")
            text: root.cred.username || ""
            onTextEdited: { root.set("username", text); root.error = "" }
        }
        QQC2.TextField {
            Kirigami.FormData.label: qsTr("Domain:")
            maximumLength: Limits.domain
            placeholderText: qsTr("optional, e.g. example.lan")
            text: root.cred.domain || ""
            onTextEdited: root.set("domain", text)
        }
        QQC2.TextField {
            Kirigami.FormData.label: qsTr("Password:")
            maximumLength: Limits.password
            echoMode: TextInput.Password
            placeholderText: root.hasStoredPassword ? qsTr("•••••• stored — type to replace")
                           : root.cred.savePassword ? qsTr("password") : qsTr("asked when connecting")
            text: root.password
            onTextEdited: {
                root.password = text
                root.passwordTouched = true
                // Typing a password means keeping it.
                if (text !== "" && !root.cred.savePassword)
                    root.set("savePassword", true)
            }
        }
        QQC2.CheckBox {
            text: qsTr("Save credentials")
            checked: !!root.cred.savePassword
            onToggled: root.set("savePassword", checked)
        }
        QQC2.Label {
            text: qsTr("Password in your keyring")
            font: Kirigami.Theme.smallFont
            opacity: 0.7
        }
    }

    footer: QQC2.DialogButtonBox {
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
    Shortcut { sequences: [StandardKey.Cancel]; onActivated: root.close() }
    Shortcut { sequences: ["Ctrl+Return", "Ctrl+Enter", StandardKey.Save]; onActivated: root.save() }
}
