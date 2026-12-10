import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import QtQuick.Window
import org.kde.kirigami as Kirigami
import DeskHatch
import "js/Format.js" as Format
import "js/Limits.js" as Limits
import "js/Plain.js" as Plain

// Create or edit one connection, in its own window as KDE apps edit things (Konsole's profiles).
// Sections, fields and wording as the Omarchy front end's editor (ui/Editor.qml); what only
// Hyprland has (hotkey windows, the Super key, fullscreen on the bar) is not here. Works on a copy
// (`d`); nothing is stored until Save. The save is several edits in a row (a credential set, the
// connection, then the keyring passwords): see save().
Window {
    id: root

    // The connection as it is being edited.
    property var d: ({})
    readonly property bool isNew: !d.id
    property bool saving: false
    property string error: ""
    // Counts every opening and closing: what finishes later only closes the window when the user
    // is still in the editor it saved from.
    property int serial: 0
    property bool loading: false
    // Typed passwords: handed to the keyring on Save and gone from here once written.
    property string password: ""
    property bool passwordTouched: false
    property string gatewayPassword: ""
    property bool gatewayPasswordTouched: false
    property var sshKeys: []
    // The quick connection being kept as an ordinary one ("" for none): saving is then one edit
    // (`save-quick`) that makes the connection and drops the quick one.
    property string quickId: ""

    // The saved connection's id, once it is on disk and shown.
    signal saved(string id)

    readonly property bool isVnc: d.protocol === "vnc"
    readonly property bool isSsh: d.protocol === "ssh"
    readonly property bool isGliff: d.protocol === "gliff"
    // SSH and Gliff both sign in through ssh: a user, a key, extra options, no passwords.
    readonly property bool viaSsh: isSsh || isGliff
    readonly property bool isRdp: !isVnc && !viaSsh
    // User name, domain and password are the connection's own for these two; the rest name a set.
    readonly property bool ownCredentials: d.credential === "custom" || d.credential === "new"
    readonly property bool hasGateway: isRdp && String(d.gateway || "").trim() !== ""
    readonly property bool hasStoredPassword: d.credential === "custom" && !!d.id && Secrets.stored("connection", d.id) === true
    readonly property bool hasStoredGatewayPassword: !!d.gatewaySavePassword && !!d.id && Secrets.stored("gateway", d.id) === true
    readonly property var groupInfo: { Store.groupSettings; Store.credentials; return Store.group(d.group) }

    // c: a resolved connection to edit (a copy is made), or null for a new one in `group`.
    function open(c, group, quick) {
        serial++
        quickId = quick || ""
        loading = true
        d = c ? JSON.parse(JSON.stringify(c)) : Store.blankIn(group || "")
        if (!d.credential)
            d.credential = "custom"
        password = ""
        passwordTouched = false
        gatewayPassword = ""
        gatewayPasswordTouched = false
        error = ""
        saving = false
        groupBox.editText = d.group || ""
        loading = false
        loadKeys()
        checkSet()
        if (d.id && d.savePassword)
            Secrets.check(d.secretKind || "connection", d.secretId || d.id)
        if (d.id && d.gatewaySavePassword)
            Secrets.check("gateway", d.id)
        scroll.contentItem.contentY = 0
        show()
        raise()
        requestActivate()
        nameField.forceActiveFocus()
    }

    // Whether the set this connection signs in with has its password in the keyring.
    function checkSet() {
        const id = d.credential === "inherit" ? Store.group(d.group).credential : d.credential
        if (id && id !== "custom" && id !== "new")
            Secrets.check("credential", id)
    }

    function set(key, value) {
        const next = Object.assign({}, d)
        next[key] = value
        d = next
    }

    // Switching protocol moves the port along when it is still the old protocol's default.
    function pickProtocol(value) {
        const next = Object.assign({}, d)
        if (!next.port || Number(next.port) === Format.defaultPort(next.protocol))
            next.port = Format.defaultPort(value)
        next.protocol = value
        d = next
    }

    // True when a setting is the group's value rather than the connection's own.
    function fromGroup(key) {
        const settings = groupInfo.settings
        return settings[key] !== undefined && String(settings[key]) === String(d[key])
    }

    function pickCredential(value) {
        const next = Object.assign({}, d)
        next.credential = value
        if (value === "new") {
            next.username = ""
            next.domain = ""
            next.savePassword = true
        } else if (value === "custom") {
            const own = Store.storedGet(d.id)
            next.username = own && own.username !== undefined ? own.username : ""
            next.domain = own && own.domain !== undefined ? own.domain : ""
            next.savePassword = !!(own && own.savePassword)
        }
        password = ""
        passwordTouched = false
        d = next
        checkSet()
    }

    // Moving into a group follows its credentials, as dragging does (Store.credentialAfterMove).
    function changeGroup(name) {
        if (loading || name === (d.group || ""))
            return
        const next = Object.assign({}, d)
        next.credential = Store.credentialAfterMove(d, name)
        next.group = name
        d = next
        checkSet()
    }

    readonly property var credentialOptions: {
        Store.credentials
        const out = []
        const groupCred = Store.credential(groupInfo.credential)
        if (groupCred || d.credential === "inherit")
            out.push({ value: "inherit", text: qsTr("Inherited from group") + (groupCred ? " (" + Store.credentialLabel(groupCred) + ")" : qsTr(" (none set)")) })
        for (let i = 0; i < Store.credentials.length; i++)
            out.push({ value: Store.credentials[i].id, text: Store.credentialLabel(Store.credentials[i]) })
        out.push({ value: "custom", text: qsTr("Specify below") })
        out.push({ value: "new", text: qsTr("New credential set…") })
        return out
    }

    // The SSH key picker: ssh's own choice, the keys in ~/.ssh and the agent, the one set (wherever
    // it is), and a file chooser.
    readonly property var keyOptions: {
        const out = [{ value: "", text: qsTr("Default (the agent and ~/.ssh)") }]
        let listed = false
        for (let i = 0; i < sshKeys.length; i++) {
            const k = sshKeys[i]
            listed = listed || k.path === d.sshKey
            out.push({ value: k.path, text: k.name + (k.kind === "agent" ? "  (agent)" : "")
                                            + (k.type ? "  ·  " + k.type : "") + (k.comment ? "  ·  " + k.comment : "") })
        }
        if (d.sshKey && !listed)
            out.push({ value: d.sshKey, text: d.sshKey })
        out.push({ value: "__browse__", text: qsTr("Choose file…") })
        return out
    }

    function loadKeys() {
        Backend.call(["ssh-keys"], undefined, function (answer) {
            root.sshKeys = Array.isArray(answer) ? answer : []
        })
    }

    function pickKey(value) {
        if (value !== "__browse__") {
            set("sshKey", value)
            return
        }
        Backend.call(["pick", "key", "--title", qsTr("Choose an SSH key"), "--current", d.sshKey || "~/.ssh"], undefined, function (answer) {
            if (root.visible && answer && answer.path)
                root.set("sshKey", answer.path)
        }, undefined, { deadline: 0 }) // the chooser stays open as long as the user takes
    }

    // Why the connection cannot be saved yet: the text, "" when it can.
    function problem(c) {
        if (!c.host)
            return qsTr("A host name or address is required.")
        // Gliff: these reach the remote shell, so only plain names (the backend checks the same:
        // GLIFF_OUTPUT_RE, GLIFF_SERVER_RE).
        if (c.protocol === "gliff" && c.gliffOutput && !/^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/.test(c.gliffOutput))
            return qsTr("A screen name has letters, digits, dots, dashes and underscores only (DP-1).")
        if (c.protocol === "gliff" && c.gliffServer && !/^[A-Za-z0-9_.~\/][A-Za-z0-9_.~\/+-]{0,255}$/.test(c.gliffServer))
            return qsTr("The server path has no spaces or shell characters (~/bin/gliff-server).")
        if (c.credential === "new" && !String(c.username || "").trim())
            return qsTr("A credential set needs a user name.")
        return Store.full(c)
    }

    // Saves in steps, each only after the one before it is on disk and shown: the credential set
    // (if a new one is asked for), the connection, then the passwords in the keyring. A step that
    // fails leaves the editor open on what is true now (the set that was made is the one it holds,
    // the connection has its id), so a second Save does not repeat what went through.
    function save() {
        if (saving)
            return
        changeGroup(groupBox.editText.trim()) // a group typed and not confirmed yet
        const c = Object.assign({}, d)
        c.host = String(c.host || "").trim()
        c.name = String(c.name || "").trim() || c.host
        const port = parseInt(c.port)
        c.port = port > 0 && port < 65536 ? port : Format.defaultPort(c.protocol)
        c.group = groupBox.editText.trim()
        // SSH signs in with keys and the agent (ssh asks for anything else): no credential sets.
        if (viaSsh)
            c.credential = "custom"
        c.width = Math.max(640, parseInt(c.width) || 1920)
        c.height = Math.max(480, parseInt(c.height) || 1080)
        c.username = String(c.username || "").trim()
        c.domain = String(c.domain || "").trim()
        const why = problem(c)
        if (why !== "") {
            error = why
            if (c.host === "")
                hostField.forceActiveFocus()
            return
        }
        error = ""
        saving = true
        const mine = serial
        const typed = { password: password, touched: passwordTouched, gateway: gatewayPassword, gatewayTouched: gatewayPasswordTouched }
        const before = c.id ? Store.get(c.id) : null
        const hadGatewayPassword = !!before && !!before.gatewaySavePassword
        const stop = function (text) { root.stop2(text, mine) }
        const keyringFailed = qsTr("Saved, but the password could not be stored in the keyring (is the wallet open?). Save again to retry.")

        // The passwords, one after the other; done() when all are in the keyring.
        const passwords = function (id, done) {
            const steps = []
            if (c.credential !== "custom" || !c.savePassword) {
                if (c.id)
                    steps.push(function (next) { Secrets.clear("connection", id, function () { next(true) }) }) // no password of its own any more
            } else if (typed.touched && typed.password !== "") {
                steps.push(function (next) {
                    Secrets.set("connection", id, typed.password, function (ok) {
                        if (ok && mine === root.serial) {
                            root.password = ""
                            root.passwordTouched = false
                        }
                        next(ok)
                    })
                })
            }
            if (!c.gatewaySavePassword || String(c.gateway || "").trim() === "") {
                if (hadGatewayPassword)
                    steps.push(function (next) { Secrets.clear("gateway", id, function () { next(true) }) })
            } else if (typed.gatewayTouched && typed.gateway !== "") {
                steps.push(function (next) {
                    Secrets.set("gateway", id, typed.gateway, function (ok) {
                        if (ok && mine === root.serial) {
                            root.gatewayPassword = ""
                            root.gatewayPasswordTouched = false
                        }
                        next(ok)
                    })
                })
            }
            const run = function (i) {
                if (i >= steps.length) {
                    done()
                    return
                }
                steps[i](function (ok) {
                    if (ok)
                        run(i + 1)
                    else
                        root.stop2(keyringFailed, mine)
                })
            }
            run(0)
        }

        const saveConnection = function () {
            const keep = root.quickId
            Store.run(keep !== "" ? "save-quick" : "upsert", keep !== "" ? { id: keep, connection: c } : { connection: c }, function (answer) {
                const id = answer.id || c.id || ""
                // The quick one is gone: a retry updates the connection made from it.
                if (mine === root.serial && root.quickId === keep)
                    root.quickId = ""
                // It is on disk now: a retry updates it instead of making another.
                if (mine === root.serial && !c.id)
                    root.set("id", id)
                passwords(id, function () {
                    root.saving = false
                    if (mine === root.serial && root.visible) {
                        root.close()
                        root.saved(id)
                    }
                })
            }, stop)
        }

        if (c.credential === "new") {
            const set = { username: c.username, domain: c.domain, savePassword: !!c.savePassword }
            Store.run("upsert-credential", { credential: set }, function (answer) {
                const made = answer.id
                c.credential = made
                // The set exists: the editor holds it, a retry reuses it.
                if (mine === root.serial) {
                    root.set("credential", made)
                    root.password = ""
                    root.passwordTouched = false
                }
                const finish = function () { saveConnection() }
                if (set.savePassword && typed.password !== "") {
                    Secrets.set("credential", made, typed.password, function (ok) {
                        if (!ok)
                            root.stop2(qsTr("The credential set was made, but its password could not be stored in the keyring (is the wallet open?). Save again to retry."), mine)
                        else
                            finish()
                    })
                } else {
                    finish()
                }
                typed.password = ""
            }, stop)
        } else {
            saveConnection()
        }
    }

    function stop2(text, mine) {
        saving = false
        if (mine === serial)
            error = text
    }

    onClosing: serial++
    // A typed password does not outlive the editor, saved or not.
    onVisibleChanged: if (!visible) {
        password = ""
        passwordTouched = false
        gatewayPassword = ""
        gatewayPasswordTouched = false
    }

    modality: Qt.WindowModal
    title: isNew ? qsTr("New Connection") : qsTr("Edit Connection — %1").arg(d.name || d.host || "")
    width: Kirigami.Units.gridUnit * 34
    height: Kirigami.Units.gridUnit * 36
    minimumWidth: Kirigami.Units.gridUnit * 26
    minimumHeight: Kirigami.Units.gridUnit * 20
    color: Kirigami.Theme.backgroundColor

    // A row of the form: the control(s), a small note that the group sets it, and Omarchy's hint.
    component Field: ColumnLayout {
        id: field
        // Settings keys this row shows: when the group's value is what it holds, it says so.
        property var keys: []
        property string help: ""
        default property alias content: slot.data
        readonly property bool inherited: keys.length > 0 && keys.every(k => root.fromGroup(k))
        spacing: 0
        RowLayout {
            id: slot
            spacing: Kirigami.Units.smallSpacing
        }
        QQC2.Label {
            visible: field.inherited
            text: qsTr("Set by the group")
            font: Kirigami.Theme.smallFont
            opacity: 0.7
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

    QQC2.Page {
        anchors.fill: parent
        contentItem: ColumnLayout {
            spacing: 0
            Kirigami.InlineMessage {
                Layout.fillWidth: true
                visible: root.error !== ""
                type: Kirigami.MessageType.Error
                text: Plain.plain(root.error)
                showCloseButton: true
                onVisibleChanged: if (!visible) root.error = ""
            }
            QQC2.ScrollView {
                id: scroll
                Layout.fillWidth: true
                Layout.fillHeight: true
                contentWidth: availableWidth
                Kirigami.FormLayout {
                    width: scroll.availableWidth

                    // ------------------------------------------------------------ general
                    Choice {
                        Kirigami.FormData.label: qsTr("Protocol:")
                        value: root.d.protocol || "rdp"
                        options: [{ text: qsTr("RDP (Windows)"), value: "rdp" }, { text: "VNC", value: "vnc" },
                                  { text: "SSH", value: "ssh" }, { text: qsTr("Gliff (Omarchy)"), value: "gliff" }]
                        onPicked: v => root.pickProtocol(v)
                    }
                    QQC2.TextField {
                        id: nameField
                        Kirigami.FormData.label: qsTr("Name:")
                        maximumLength: Limits.name
                        placeholderText: qsTr("Work PC")
                        text: root.d.name || ""
                        onTextEdited: root.set("name", text)
                    }
                    RowLayout {
                        Kirigami.FormData.label: qsTr("Host:")
                        QQC2.TextField {
                            id: hostField
                            Layout.fillWidth: true
                            Layout.preferredWidth: Kirigami.Units.gridUnit * 14
                            maximumLength: Limits.host
                            placeholderText: root.viaSsh ? qsTr("server.example.com or a Host from ~/.ssh/config") : "pc.example.com"
                            text: root.d.host || ""
                            onTextEdited: { root.set("host", text); root.error = "" }
                        }
                        QQC2.TextField {
                            id: portField
                            Layout.preferredWidth: Kirigami.Units.gridUnit * 4
                            maximumLength: Limits.port
                            placeholderText: String(Format.defaultPort(root.d.protocol))
                            text: root.d.port ? String(root.d.port) : ""
                            validator: IntValidator { bottom: 1; top: 65535 }
                            onTextEdited: root.set("port", text)
                        }
                    }
                    Field {
                        Kirigami.FormData.label: qsTr("Group:")
                        help: qsTr("Shown in the sidebar")
                        QQC2.ComboBox {
                            id: groupBox
                            editable: true
                            Layout.preferredWidth: Kirigami.Units.gridUnit * 14
                            model: Store.groups
                            // Names from other systems: shown as they are, never as rich text.
                            delegate: QQC2.ItemDelegate {
                                required property var modelData
                                required property int index
                                width: groupBox.width
                                highlighted: groupBox.highlightedIndex === index
                                contentItem: QQC2.Label { text: modelData; textFormat: Text.PlainText; elide: Text.ElideRight }
                            }
                            // The credential follows the group once it is chosen, not on every key.
                            onActivated: root.changeGroup(currentText.trim())
                            onAccepted: root.changeGroup(editText.trim())
                        }
                    }

                    // ------------------------------------------------------------ sign in
                    Kirigami.Separator { Kirigami.FormData.isSection: true; Kirigami.FormData.label: qsTr("Sign In") }
                    Choice {
                        Kirigami.FormData.label: qsTr("Credentials:")
                        visible: !root.viaSsh
                        value: root.d.credential || "custom"
                        options: root.credentialOptions
                        onPicked: v => root.pickCredential(v)
                    }
                    Field {
                        Kirigami.FormData.label: qsTr("User name:")
                        visible: root.ownCredentials || root.viaSsh
                        help: root.isSsh ? qsTr("Keys and ssh-agent sign in; ssh asks for anything else")
                            : root.isGliff ? qsTr("Keys and ssh-agent sign in") : ""
                        QQC2.TextField {
                            id: userField
                            maximumLength: Limits.user
                            placeholderText: root.viaSsh ? qsTr("from ~/.ssh/config, else yours")
                                           : root.d.credential === "new" ? qsTr("administrator") : qsTr("asks when connecting")
                            text: root.d.username || ""
                            onTextEdited: root.set("username", text)
                        }
                    }
                    Field {
                        Kirigami.FormData.label: qsTr("Key:")
                        visible: root.viaSsh
                        help: root.isGliff ? qsTr("Used by DeskHatch") : qsTr("Used by DeskHatch; also in ~/.ssh/omaremote.conf when that is switched on")
                        Choice {
                            Layout.preferredWidth: Kirigami.Units.gridUnit * 18
                            value: root.d.sshKey || ""
                            options: root.keyOptions
                            onPicked: v => root.pickKey(v)
                        }
                    }
                    Field {
                        visible: root.isSsh
                        help: qsTr("After a drop (a restart, another network), for 10 minutes")
                        QQC2.CheckBox {
                            text: qsTr("Reconnect")
                            checked: root.d.sshReconnect !== false
                            onToggled: root.set("sshReconnect", checked)
                        }
                    }
                    Field {
                        Kirigami.FormData.label: qsTr("Domain:")
                        visible: root.isRdp && root.ownCredentials
                        QQC2.TextField {
                            maximumLength: Limits.domain
                            placeholderText: qsTr("optional, e.g. example.lan")
                            text: root.d.domain || ""
                            onTextEdited: root.set("domain", text)
                        }
                    }
                    Field {
                        Kirigami.FormData.label: qsTr("Password:")
                        visible: root.ownCredentials && !root.viaSsh
                        QQC2.TextField {
                            maximumLength: Limits.password
                            echoMode: TextInput.Password
                            placeholderText: root.hasStoredPassword ? qsTr("•••••• stored — type to replace")
                                           : root.d.savePassword ? qsTr("password") : qsTr("asked when connecting")
                            text: root.password
                            onTextEdited: {
                                root.password = text
                                root.passwordTouched = true
                                // Typing a password means keeping it.
                                if (text !== "" && !root.d.savePassword)
                                    root.set("savePassword", true)
                            }
                        }
                    }
                    Field {
                        visible: root.ownCredentials && !root.viaSsh
                        help: root.d.credential === "new" ? qsTr("As a set others can use") : qsTr("Password in your keyring")
                        QQC2.CheckBox {
                            text: qsTr("Save credentials")
                            checked: !!root.d.savePassword
                            onToggled: root.set("savePassword", checked)
                        }
                    }
                    QQC2.Label {
                        Kirigami.FormData.label: qsTr("Password:")
                        visible: !root.ownCredentials && !root.viaSsh
                        wrapMode: Text.Wrap
                        Layout.maximumWidth: Kirigami.Units.gridUnit * 22
                        opacity: 0.7
                        textFormat: Text.PlainText
                        text: {
                            // The set this connection signs in with: its own, or its group's.
                            const setId = root.d.credential === "inherit" ? root.groupInfo.credential : root.d.credential
                            const set = setId ? Store.credential(setId) : null
                            if (!setId)
                                return qsTr("No credential set: asks when connecting")
                            if (!set || !set.savePassword)
                                return qsTr("Asked when connecting (the set keeps no password)")
                            const stored = Secrets.stored("credential", setId)
                            return stored === false ? qsTr("The set has no stored password yet") : qsTr("Stored in the keyring with the set")
                        }
                    }

                    // ------------------------------------------------------------ display
                    Kirigami.Separator { visible: !root.isSsh; Kirigami.FormData.isSection: true; Kirigami.FormData.label: qsTr("Display") }
                    Field {
                        Kirigami.FormData.label: qsTr("Screen:")
                        visible: root.isGliff
                        help: root.d.gliffScreen === "private" ? qsTr("A screen of its own on the remote, following this tab")
                                                               : qsTr("The remote's main screen, as it is")
                        Choice {
                            value: root.d.gliffScreen || "mirror"
                            options: [{ value: "mirror", text: qsTr("Mirror") }, { value: "private", text: qsTr("Private screen") }]
                            onPicked: v => root.set("gliffScreen", v)
                        }
                    }
                    Field {
                        Kirigami.FormData.label: qsTr("Screen name:")
                        visible: root.isGliff && root.d.gliffScreen !== "private"
                        help: qsTr("Which remote screen to mirror; empty: the focused one")
                        QQC2.TextField {
                            maximumLength: Limits.standard
                            placeholderText: qsTr("focused screen  (DP-1, HDMI-A-1)")
                            text: root.d.gliffOutput || ""
                            onTextEdited: { root.set("gliffOutput", text.trim()); root.error = "" }
                        }
                    }
                    Field {
                        Kirigami.FormData.label: qsTr("Colour:")
                        visible: root.isGliff
                        help: root.d.gliffColour === "low" ? qsTr("4:2:0 from the start: less bandwidth, softer text")
                            : root.d.gliffColour === "full" ? qsTr("4:4:4 even when the remote encodes on the CPU")
                            : qsTr("Sharp 4:4:4 text when both ends can; less on a slow link")
                        Choice {
                            value: root.d.gliffColour || "auto"
                            options: [{ value: "auto", text: qsTr("Auto") }, { value: "low", text: qsTr("Low bandwidth") }, { value: "full", text: qsTr("Full 4:4:4") }]
                            onPicked: v => root.set("gliffColour", v)
                        }
                    }
                    Field {
                        Kirigami.FormData.label: qsTr("Decoding:")
                        visible: root.isGliff
                        help: root.d.gliffVideo === "cpu" ? qsTr("On the CPU here, for a GPU driver that misbehaves")
                                                          : qsTr("The GPU (VA-API) when it works, else the CPU")
                        Choice {
                            value: root.d.gliffVideo || "auto"
                            options: [{ value: "auto", text: qsTr("Auto") }, { value: "cpu", text: qsTr("CPU") }]
                            onPicked: v => root.set("gliffVideo", v)
                        }
                    }
                    Field {
                        Kirigami.FormData.label: qsTr("Scaling:")
                        keys: ["vncScaling"]
                        visible: root.isVnc
                        help: qsTr("Resize needs server support")
                        Choice {
                            value: root.d.vncScaling || "fit"
                            options: [{ value: "fit", text: qsTr("Fit window") }, { value: "native", text: qsTr("Native pixels") }, { value: "resize", text: qsTr("Resize remote") }]
                            onPicked: v => root.set("vncScaling", v)
                        }
                    }
                    Field {
                        Kirigami.FormData.label: qsTr("Quality:")
                        keys: ["vncQuality"]
                        visible: root.isVnc
                        help: qsTr("Low: 16-bit colour and strong compression, the least data (best for a Mac)")
                        Choice {
                            value: root.d.vncQuality || "auto"
                            options: [{ value: "auto", text: qsTr("Auto") }, { value: "high", text: qsTr("High") }, { value: "low", text: qsTr("Low") }]
                            onPicked: v => root.set("vncQuality", v)
                        }
                    }
                    Field {
                        keys: ["viewOnly"]
                        visible: root.isVnc
                        help: qsTr("Watch without sending input")
                        QQC2.CheckBox {
                            text: qsTr("View only")
                            checked: !!root.d.viewOnly
                            onToggled: root.set("viewOnly", checked)
                        }
                    }
                    Field {
                        Kirigami.FormData.label: qsTr("Resolution:")
                        keys: ["display"]
                        visible: root.isRdp
                        Choice {
                            value: root.d.display || "fit"
                            options: [{ value: "fit", text: qsTr("Fit window") }, { value: "fixed", text: qsTr("Fixed") }]
                                     .concat(root.d.display === "fullscreen" ? [{ value: "fullscreen", text: qsTr("Fullscreen") }] : [])
                            onPicked: v => root.set("display", v)
                        }
                    }
                    Field {
                        Kirigami.FormData.label: qsTr("Size:")
                        keys: ["width", "height"]
                        visible: root.isRdp && root.d.display === "fixed"
                        help: qsTr("Scaled to the window")
                        QQC2.TextField {
                            Layout.preferredWidth: Kirigami.Units.gridUnit * 5
                            maximumLength: Limits.size
                            placeholderText: "1920"
                            text: root.d.width ? String(root.d.width) : ""
                            validator: IntValidator { bottom: 640; top: 8192 }
                            onTextEdited: root.set("width", text)
                        }
                        QQC2.Label { text: "×" }
                        QQC2.TextField {
                            Layout.preferredWidth: Kirigami.Units.gridUnit * 5
                            maximumLength: Limits.size
                            placeholderText: "1080"
                            text: root.d.height ? String(root.d.height) : ""
                            validator: IntValidator { bottom: 480; top: 8192 }
                            onTextEdited: root.set("height", text)
                        }
                    }
                    Field {
                        Kirigami.FormData.label: qsTr("Scale:")
                        keys: ["scale"]
                        visible: root.isRdp
                        help: qsTr("Auto follows this screen")
                        Choice {
                            value: String(root.d.scale || "auto")
                            options: [{ value: "auto", text: qsTr("Auto") }, { value: "100", text: "100%" }, { value: "125", text: "125%" },
                                      { value: "150", text: "150%" }, { value: "175", text: "175%" }, { value: "200", text: "200%" }]
                            onPicked: v => root.set("scale", v === "auto" ? "auto" : parseInt(v))
                        }
                    }

                    // ------------------------------------------------------------ devices
                    Kirigami.Separator { Kirigami.FormData.isSection: true; Kirigami.FormData.label: qsTr("Devices") }
                    Field {
                        keys: ["clipboard"]
                        help: root.isGliff ? qsTr("Shared from your first copy after connecting. The host can read it without a paste")
                            : root.isSsh ? qsTr("Programs on the server (tmux, Neovim) may set it; copying a selection always works")
                            : qsTr("What the server copies arrives once the tab has the keyboard")
                        QQC2.CheckBox {
                            text: qsTr("Clipboard")
                            checked: !!root.d.clipboard
                            onToggled: root.set("clipboard", checked)
                        }
                    }
                    Field {
                        visible: (root.isGliff || root.isVnc) && !!root.d.clipboard
                        help: root.isGliff ? qsTr("Also send what a password manager copies, without a paste. The host's history skips it. This computer only")
                                           : qsTr("Also send what a password manager copies, at once. The host may keep it. This computer only")
                        QQC2.CheckBox {
                            text: qsTr("Copied passwords")
                            checked: !!root.d.clipboardPasswords
                            onToggled: root.set("clipboardPasswords", checked)
                        }
                    }
                    Field {
                        Kirigami.FormData.label: qsTr("Sound:")
                        keys: ["audio"]
                        visible: root.isRdp
                        Choice {
                            value: root.d.audio || "local"
                            options: [{ value: "local", text: qsTr("Here") }, { value: "remote", text: qsTr("On remote") }, { value: "off", text: qsTr("Off") }]
                            onPicked: v => root.set("audio", v)
                        }
                    }
                    Field {
                        keys: ["microphone"]
                        visible: root.isRdp
                        QQC2.CheckBox {
                            text: qsTr("Microphone")
                            checked: !!root.d.microphone
                            onToggled: root.set("microphone", checked)
                        }
                    }
                    Field {
                        keys: ["homeDrive"]
                        visible: root.isRdp
                        help: qsTr("Shared as a drive")
                        QQC2.CheckBox {
                            text: qsTr("Home folder")
                            checked: !!root.d.homeDrive
                            onToggled: root.set("homeDrive", checked)
                        }
                    }
                    Field {
                        Kirigami.FormData.label: qsTr("Unlock on return:")
                        keys: ["unlockAfter"]
                        visible: root.isRdp
                        help: qsTr("Reconnect when back after this long away; pick the remote's lock time")
                        Choice {
                            value: String(Number(root.d.unlockAfter) || 0)
                            options: [{ value: "0", text: qsTr("Off") }, { value: "5", text: qsTr("5 minutes") }, { value: "10", text: qsTr("10 minutes") },
                                      { value: "15", text: qsTr("15 minutes") }, { value: "30", text: qsTr("30 minutes") },
                                      { value: "60", text: qsTr("60 minutes") }]
                            onPicked: v => root.set("unlockAfter", Number(v))
                        }
                    }

                    // ------------------------------------------------------------ connection
                    Kirigami.Separator { visible: !root.isVnc; Kirigami.FormData.isSection: true; Kirigami.FormData.label: qsTr("Connection") }
                    Field {
                        Kirigami.FormData.label: qsTr("Security:")
                        keys: ["security"]
                        visible: root.isRdp
                        Choice {
                            value: root.d.security || "auto"
                            options: [{ value: "auto", text: qsTr("Auto") }, { value: "nla", text: "NLA" }, { value: "tls", text: "TLS" }, { value: "rdp", text: "RDP" }]
                            onPicked: v => root.set("security", v)
                        }
                    }
                    Field {
                        Kirigami.FormData.label: qsTr("Network:")
                        keys: ["network"]
                        visible: root.isRdp
                        Choice {
                            value: root.d.network || "auto"
                            options: [{ value: "auto", text: qsTr("Auto") }, { value: "lan", text: "LAN" }, { value: "broadband", text: qsTr("Broadband") }, { value: "modem", text: qsTr("Slow") }]
                            onPicked: v => root.set("network", v)
                        }
                    }
                    Field {
                        keys: ["ignoreCert"]
                        visible: root.isRdp
                        help: qsTr("Skip the server identity check")
                        QQC2.CheckBox {
                            text: qsTr("Ignore certificate")
                            checked: !!root.d.ignoreCert
                            onToggled: root.set("ignoreCert", checked)
                        }
                    }
                    Field {
                        Kirigami.FormData.label: qsTr("Gateway:")
                        keys: ["gateway"]
                        visible: root.isRdp
                        help: qsTr("RD Gateway, optional")
                        QQC2.TextField {
                            maximumLength: Limits.host
                            placeholderText: "gateway.example.lan"
                            text: root.d.gateway || ""
                            onTextEdited: root.set("gateway", text)
                        }
                    }
                    Field {
                        Kirigami.FormData.label: qsTr("Gateway user:")
                        keys: ["gatewayUser"]
                        visible: root.hasGateway
                        QQC2.TextField {
                            maximumLength: Limits.user
                            placeholderText: qsTr("same as above")
                            text: root.d.gatewayUser || ""
                            onTextEdited: root.set("gatewayUser", text)
                        }
                    }
                    Field {
                        Kirigami.FormData.label: qsTr("Gateway domain:")
                        keys: ["gatewayDomain"]
                        visible: root.hasGateway
                        QQC2.TextField {
                            maximumLength: Limits.domain
                            placeholderText: qsTr("same as above")
                            text: root.d.gatewayDomain || ""
                            onTextEdited: root.set("gatewayDomain", text)
                        }
                    }
                    Field {
                        Kirigami.FormData.label: qsTr("Gateway password:")
                        visible: root.hasGateway
                        QQC2.TextField {
                            maximumLength: Limits.password
                            echoMode: TextInput.Password
                            placeholderText: root.hasStoredGatewayPassword ? qsTr("•••••• stored — type to replace")
                                           : root.d.gatewaySavePassword ? qsTr("password")
                                           : root.d.gatewayUser ? qsTr("asked when connecting") : qsTr("same as above")
                            text: root.gatewayPassword
                            onTextEdited: {
                                root.gatewayPassword = text
                                root.gatewayPasswordTouched = true
                                // Typing a password means keeping it.
                                if (text !== "" && !root.d.gatewaySavePassword)
                                    root.set("gatewaySavePassword", true)
                            }
                        }
                    }
                    Field {
                        visible: root.hasGateway
                        help: qsTr("In your keyring")
                        QQC2.CheckBox {
                            text: qsTr("Save gateway password")
                            checked: !!root.d.gatewaySavePassword
                            onToggled: root.set("gatewaySavePassword", checked)
                        }
                    }
                    Field {
                        Kirigami.FormData.label: qsTr("Kerberos KDC:")
                        keys: ["kdc"]
                        visible: root.isRdp
                        help: qsTr("Found automatically; list DCs to pin them")
                        QQC2.TextField {
                            maximumLength: Limits.hostList
                            placeholderText: qsTr("auto  (dc1.example.lan, dc2.example.lan)")
                            text: root.d.kdc || ""
                            onTextEdited: root.set("kdc", text)
                        }
                    }
                    Field {
                        Kirigami.FormData.label: qsTr("Capture:")
                        visible: root.isGliff
                        help: root.d.gliffCapture === "shm" ? qsTr("Frames read back by the compositor: for a VM whose screen stays black")
                                                            : qsTr("GPU buffers, falling back by itself")
                        Choice {
                            value: root.d.gliffCapture || "auto"
                            options: [{ value: "auto", text: qsTr("Auto") }, { value: "shm", text: qsTr("Read back") }]
                            onPicked: v => root.set("gliffCapture", v)
                        }
                    }
                    Field {
                        Kirigami.FormData.label: qsTr("Server:")
                        visible: root.isGliff
                        help: qsTr("gliff-server's path on the remote, when it is not on its PATH")
                        QQC2.TextField {
                            maximumLength: Limits.path
                            placeholderText: "gliff-server"
                            text: root.d.gliffServer || ""
                            onTextEdited: { root.set("gliffServer", text.trim()); root.error = "" }
                        }
                    }
                    Field {
                        Kirigami.FormData.label: qsTr("Extra ssh options:")
                        visible: root.viaSsh
                        help: qsTr("Passed to ssh as-is")
                        QQC2.TextField {
                            maximumLength: Limits.args
                            placeholderText: "-J jump.example.lan  -A"
                            text: root.d.sshArgs || ""
                            onTextEdited: root.set("sshArgs", text)
                        }
                    }
                    Field {
                        Kirigami.FormData.label: qsTr("Extra arguments:")
                        keys: ["extraArgs"]
                        visible: root.isRdp
                        help: qsTr("Passed to FreeRDP as-is")
                        QQC2.TextField {
                            maximumLength: Limits.args
                            placeholderText: "/kbd:layout:0x409"
                            text: root.d.extraArgs || ""
                            onTextEdited: root.set("extraArgs", text)
                        }
                    }
                }
            }
        }
        footer: QQC2.DialogButtonBox {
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
