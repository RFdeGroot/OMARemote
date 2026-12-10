import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import DeskHatch
import "js/Format.js" as Format
import "js/Limits.js" as Limits
import "js/Plain.js" as Plain

// Quick connect (Ctrl+L): an address, its protocol (guessed while typing until picked by hand) and
// how to sign in, connected without saving. As the Omarchy front end's ui/QuickConnectCard.qml,
// and the address is read by the same code (Format.quickSpec). RDP and VNC sign in with a
// credential set or ask when connecting; SSH takes a user name and a key. A credential set is
// never picked for the user: it sends that password to the typed server. "Also save it" opens the
// editor on it instead, and saving there connects.
QQC2.ApplicationWindow {
    id: root

    property string address: ""
    property string protocol: "rdp"
    property bool protocolPicked: false
    property string credential: "custom"
    // The host a credential set was filled in for (fill), "" when picked by hand or none.
    property string credentialFor: ""
    property string sshUser: ""
    property bool sshUserTyped: false
    property string sshKey: ""
    property bool saveToo: false
    property var sshKeys: []

    // {protocol, host, port, username, domain, credential, sshKey, save}
    signal connectRequested(var spec)

    readonly property var parsed: Format.quickSpec(address, true)
    readonly property bool isSsh: protocol === "ssh"

    // What gets connected: the address as typed, under the protocol shown.
    readonly property var spec: {
        const p = parsed
        if (!p)
            return null
        return {
            protocol: protocol, host: p.host,
            port: p.portGiven ? p.port : Format.defaultPort(protocol),
            username: isSsh ? sshUser.trim() : (credential === "custom" ? p.username : ""),
            domain: !isSsh && credential === "custom" ? p.domain : "",
            credential: isSsh ? "custom" : credential,
            sshKey: isSsh ? sshKey : "",
            save: saveToo
        }
    }

    readonly property var credentialOptions: {
        const out = [{ value: "custom", text: qsTr("Ask when connecting") }]
        for (let i = 0; i < Store.credentials.length; i++)
            out.push({ value: Store.credentials[i].id, text: Store.credentialLabel(Store.credentials[i]) })
        return out
    }
    readonly property var keyOptions: {
        const out = [{ value: "", text: qsTr("Default (the agent and ~/.ssh)") }]
        for (let i = 0; i < sshKeys.length; i++) {
            const k = sshKeys[i]
            out.push({ value: k.path, text: k.name + (k.kind === "agent" ? "  (agent)" : "") })
        }
        return out
    }
    // The newest quick connections, to fill the dialog in again with one click.
    readonly property var recent: Store.quick.slice().sort((a, b) => (b.used || 0) - (a.used || 0)).slice(0, 4)

    function open(text) {
        address = text || ""
        protocol = "rdp"
        protocolPicked = false
        credential = "custom"
        credentialFor = ""
        sshUser = ""
        sshUserTyped = false
        sshKey = ""
        saveToo = false
        follow()
        Backend.call(["ssh-keys"], undefined, function (answer) {
            root.sshKeys = Array.isArray(answer) ? answer : []
        })
        show()
        raise()
        requestActivate()
        addressField.forceActiveFocus()
        addressField.selectAll()
    }

    // The protocol and SSH user follow the address until the user sets them.
    function follow() {
        const p = Format.quickSpec(address, true)
        if (!p)
            return
        if (!protocolPicked || p.schemeGiven)
            protocol = p.protocol
        if (!sshUserTyped)
            sshUser = p.username
        const kept = Format.quickCredential(credential, credentialFor, p.host)
        credential = kept.credential
        credentialFor = kept.filledFor
    }

    function fill(c) {
        const port = Number(c.port) !== Format.defaultPort(c.protocol) ? ":" + c.port : ""
        address = (c.username && c.protocol === "ssh" ? c.username + "@" : "") + c.host + port
        protocol = c.protocol
        protocolPicked = true
        credential = c.protocol !== "ssh" && c.credential && c.credential !== "custom" ? c.credential : "custom"
        credentialFor = credential !== "custom" ? c.host : ""
        sshUser = c.protocol === "ssh" ? (c.username || "") : ""
        sshUserTyped = false
        sshKey = c.sshKey || ""
        addressField.forceActiveFocus()
    }

    function submit() {
        if (!spec) {
            addressField.forceActiveFocus()
            return
        }
        const s = spec
        close()
        connectRequested(s)
    }

    title: qsTr("Quick Connect")
    modality: Qt.WindowModal
    width: Kirigami.Units.gridUnit * 30
    height: Math.max(form.implicitHeight + footerRow.implicitHeight + Kirigami.Units.largeSpacing * 3, Kirigami.Units.gridUnit * 12)
    minimumWidth: Kirigami.Units.gridUnit * 24
    minimumHeight: height
    maximumHeight: height
    color: Kirigami.Theme.backgroundColor

    Shortcut { sequences: [StandardKey.Cancel]; onActivated: root.close() }

    Kirigami.FormLayout {
        id: form
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: Kirigami.Units.largeSpacing

        QQC2.TextField {
            id: addressField
            Kirigami.FormData.label: qsTr("Address:")
            Layout.fillWidth: true
            maximumLength: Limits.address
            placeholderText: qsTr("pc.example.com, alex@server, vnc://10.0.0.5")
            text: root.address
            onTextEdited: { root.address = text; root.follow() }
            onAccepted: root.submit()
        }

        Choice {
            Kirigami.FormData.label: qsTr("Protocol:")
            options: [{ value: "rdp", text: "RDP" }, { value: "vnc", text: "VNC" }, { value: "ssh", text: "SSH" }]
            value: root.protocol
            onPicked: v => { root.protocol = v; root.protocolPicked = true }
        }

        Choice {
            Kirigami.FormData.label: qsTr("Sign in:")
            visible: !root.isSsh
            Layout.fillWidth: true
            options: root.credentialOptions
            value: root.credential
            onPicked: v => { root.credential = v; root.credentialFor = "" }
        }
        // A credential set goes to whatever server was typed: said where it is chosen.
        QQC2.Label {
            visible: !root.isSsh && root.credential !== "custom"
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            font: Kirigami.Theme.smallFont
            opacity: 0.7
            text: qsTr("Its saved password goes to the server you typed.")
        }

        QQC2.TextField {
            Kirigami.FormData.label: qsTr("User name:")
            visible: root.isSsh
            Layout.fillWidth: true
            maximumLength: Limits.user
            placeholderText: qsTr("From ~/.ssh/config, else yours")
            text: root.sshUser
            onTextEdited: { root.sshUser = text; root.sshUserTyped = true }
            onAccepted: root.submit()
        }
        Choice {
            Kirigami.FormData.label: qsTr("Key:")
            visible: root.isSsh
            Layout.fillWidth: true
            options: root.keyOptions
            value: root.sshKey
            onPicked: v => root.sshKey = v
        }

        Flow {
            Kirigami.FormData.label: qsTr("Recent:")
            visible: root.recent.length > 0
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing
            Repeater {
                model: root.recent
                QQC2.Button {
                    required property var modelData
                    flat: true
                    font: Kirigami.Theme.smallFont
                    text: Plain.plain((modelData.protocol === "ssh" && modelData.username ? modelData.username + "@" : "") + modelData.host)
                    onClicked: root.fill(modelData)
                }
            }
        }

        QQC2.CheckBox {
            text: qsTr("Also save it as a connection")
            checked: root.saveToo
            onToggled: root.saveToo = checked
        }
    }

    footer: QQC2.ToolBar {
        position: QQC2.ToolBar.Footer
        RowLayout {
            id: footerRow
            anchors.fill: parent
            QQC2.Label {
                Layout.fillWidth: true
                visible: root.address.trim() !== "" && !root.parsed
                elide: Text.ElideRight
                text: qsTr("Not an address")
                color: Kirigami.Theme.negativeTextColor
            }
            Item { Layout.fillWidth: true; visible: !(root.address.trim() !== "" && !root.parsed) }
            QQC2.Button { text: qsTr("Cancel"); onClicked: root.close() }
            QQC2.Button {
                highlighted: true
                icon.name: "network-connect"
                enabled: !!root.spec
                text: root.saveToo ? qsTr("Next: Name It") : qsTr("Connect") // plain-ok: constants
                onClicked: root.submit()
            }
        }
    }
}
