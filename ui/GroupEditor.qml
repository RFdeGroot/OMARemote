import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Ui as Kit
import "js/Limits.js" as Limits

// A group of connections: its name, a credential set and any connection setting. A setting left at
// "—" is not set by the group; its connections decide it themselves. Also makes new groups (load
// with "") and deletes them: their connections stay, without a group.
Rectangle {
    id: root
    // The group as saved ("" while making a new one) and the name in the field.
    property string originalName: ""
    property string name: ""
    readonly property bool isNew: originalName === ""
    property bool deleteArmed: false
    property string credential: ""          // set id, "" for none, "new" while creating one
    property var settings: ({})             // only the keys the group sets
    property bool apply: true
    // A credential set being created here.
    property string newUser: ""
    property string newDomain: ""
    property string newPassword: ""
    property bool newSave: true
    property string error: ""
    signal saved(string from, string name, string credential, var newCredential, var settings, bool apply)
    signal deleted(string name)
    signal cancelled()

    color: Theme.ground(Theme.surface)

    readonly property int members: { Store.stored; return isNew ? 0 : Store.membersOf(originalName) }

    function load(groupName) {
        originalName = groupName
        name = groupName
        deleteArmed = false
        var g = Store.group(groupName)
        credential = g.credential
        settings = JSON.parse(JSON.stringify(g.settings))
        apply = true
        newUser = newDomain = newPassword = ""
        newSave = true
        error = ""
        flick.contentY = 0
        if (isNew)
            nameField.forceActiveFocus()
        else
            forceActiveFocus()
    }

    function value(key) {
        return settings[key] === undefined ? "" : String(settings[key])
    }

    // "" removes the key: the group stops setting it.
    function set(key, v) {
        var next = Object.assign({}, settings)
        if (v === "" || v === undefined || v === null)
            delete next[key]
        else
            next[key] = v
        settings = next
    }

    function setBool(key, v) {
        set(key, v === "" ? "" : v === "on")
    }

    function boolValue(key) {
        return settings[key] === undefined ? "" : (settings[key] ? "on" : "off")
    }

    // A save is on its way (Body.saving): Save does nothing and looks it.
    property bool saving: false

    function save() {
        if (saving)
            return
        var clean = name.trim()
        if (!clean) {
            error = "A group needs a name."
            return
        }
        if (Store.groupExists(clean, originalName)) {
            error = "There is a group named " + clean + " already."
            return
        }
        if (credential === "new" && !newUser.trim()) {
            error = "A credential set needs a user name."
            return
        }
        var s = Object.assign({}, settings)
        if (s.display === "fixed") {
            s.width = s.width || 1920
            s.height = s.height || 1080
        } else {
            delete s.width
            delete s.height
        }
        saved(originalName, clean, credential, credential === "new"
              ? { username: newUser.trim(), domain: newDomain.trim(), savePassword: newSave, password: newPassword } : null,
              s, apply)
    }

    Timer { id: disarm; interval: 3000; onTriggered: root.deleteArmed = false }

    Keys.onPressed: function (event) {
        if (event.key === Qt.Key_Escape) {
            root.cancelled()
            event.accepted = true
        } else if (event.key === Qt.Key_S && (event.modifiers & Qt.ControlModifier)) {
            root.save()
            event.accepted = true
        }
    }

    readonly property var notSet: [{ value: "", label: "—" }]
    readonly property var onOff: [{ value: "", label: "—" }, { value: "on", label: "On" }, { value: "off", label: "Off" }]

    component Section: Text {
        textFormat: Text.PlainText
        Layout.fillWidth: true
        Layout.topMargin: Theme.gap
        color: Theme.muted
        font.family: Theme.font
        font.pixelSize: Theme.caption
        font.bold: true
        font.letterSpacing: 1
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        Column {
            Layout.fillWidth: true
            Layout.margins: Theme.panelPad
            Layout.bottomMargin: Theme.gap
            spacing: 2
            Text {
                textFormat: Text.PlainText
                width: parent.width
                elide: Text.ElideRight
                text: root.isNew ? "New group" : "Group " + root.originalName
                color: Theme.foreground
                font.family: Theme.font
                font.pixelSize: Theme.heading
                font.bold: true
            }
            Text {
                textFormat: Text.PlainText
                width: parent.width
                wrapMode: Text.Wrap
                text: root.isNew ? "Then drag connections onto it in the sidebar, or press m on one."
                      : root.members + (root.members === 1 ? " connection" : " connections")
                        + ". Settings left at — are up to each connection."
                color: Theme.muted
                font.family: Theme.font
                font.pixelSize: Theme.small
            }
        }

        FollowFocus { flickable: flick }

        Flickable {
            id: flick
            Layout.fillWidth: true
            Layout.fillHeight: true
            contentHeight: form.implicitHeight + Theme.panelPad
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollHint { flickable: flick }
            WheelScroll { view: flick }

            ColumnLayout {
                id: form
                x: Theme.panelPad
                width: flick.width - 2 * Theme.panelPad
                spacing: Theme.gap

                Section { text: "GROUP"; Layout.topMargin: 0 }
                FormRow {
                    label: "Name"
                    help: root.isNew || root.name.trim() === root.originalName ? "" : "Renames it for its connections too"
                    Input {
                        id: nameField
                        maximumLength: Limits.name
                        placeholderText: "Servers"
                        text: root.name
                        onTextEdited: { root.name = text; root.error = "" }
                    }
                }

                Section { text: "CREDENTIALS" }
                FormRow {
                    label: "Credentials"
                    help: "Used by connections set to inherit"
                    Kit.Dropdown {
                        width: parent.width
                        showLabel: false
                        value: root.credential
                        options: {
                            Store.credentials
                            var out = [{ value: "", label: "None" }]
                            for (var i = 0; i < Store.credentials.length; i++)
                                out.push({ value: Store.credentials[i].id, label: Store.credentialLabel(Store.credentials[i]) })
                            out.push({ value: "new", label: "+ New credential set…" })
                            return out
                        }
                        onChanged: function (v) { root.credential = v }
                    }
                }
                FormRow {
                    label: "User name"
                    visible: root.credential === "new"
                    Input { maximumLength: Limits.user; text: root.newUser; placeholderText: "administrator"; onTextEdited: root.newUser = text }
                }
                FormRow {
                    label: "Domain"
                    visible: root.credential === "new"
                    Input { maximumLength: Limits.domain; text: root.newDomain; placeholderText: "optional, e.g. corp.lan"; onTextEdited: root.newDomain = text }
                }
                FormRow {
                    label: "Password"
                    visible: root.credential === "new"
                    Input {
                        maximumLength: Limits.password
                        password: true
                        text: root.newPassword
                        placeholderText: root.newSave ? "password" : "asked when connecting"
                        onTextEdited: { root.newPassword = text; if (text !== "") root.newSave = true }
                    }
                }
                FormRow {
                    label: "Save credentials"
                    help: "Password in your keyring"
                    visible: root.credential === "new"
                    Check { checked: root.newSave; onToggled: root.newSave = !checked }
                }

                Section { text: "DISPLAY (RDP)" }
                FormRow {
                    label: "Open in"
                    Segment {
                        value: root.value("openIn")
                        options: root.notSet.concat([{ value: "tab", label: "Tab" }, { value: "window", label: "Own window" }])
                        onPicked: function (v) { root.set("openIn", v) }
                    }
                }
                FormRow {
                    label: "Resolution"
                    Segment {
                        value: root.value("display")
                        options: root.notSet.concat([{ value: "fit", label: "Fit" }, { value: "fullscreen", label: "Fullscreen" }, { value: "fixed", label: "Fixed" }])
                        onPicked: function (v) { root.set("display", v) }
                    }
                }
                FormRow {
                    label: "Fullscreen"
                    visible: root.value("display") === "fullscreen"
                    help: "Its connections open in a window of their own (hotkey windows stay as they are)"
                    Segment {
                        value: root.value("fullscreen")
                        options: root.notSet.concat([{ value: "screen", label: "Whole screen" }, { value: "window", label: "In a window" }])
                        onPicked: function (v) { root.set("fullscreen", v) }
                    }
                }
                FormRow {
                    label: "Size"
                    visible: root.value("display") === "fixed"
                    RowLayout {
                        width: parent.width
                        spacing: Theme.gap
                        Input {
                            maximumLength: Limits.size
                            Layout.preferredWidth: 80
                            width: 80
                            placeholderText: "1920"
                            text: root.value("width")
                            validator: IntValidator { bottom: 640; top: 8192 }
                            onTextEdited: root.set("width", parseInt(text) || "")
                        }
                        Text { textFormat: Text.PlainText; text: "×"; color: Theme.muted; font.family: Theme.font; font.pixelSize: Theme.body }
                        Input {
                            maximumLength: Limits.size
                            Layout.preferredWidth: 80
                            width: 80
                            placeholderText: "1080"
                            text: root.value("height")
                            validator: IntValidator { bottom: 480; top: 8192 }
                            onTextEdited: root.set("height", parseInt(text) || "")
                        }
                        Item { Layout.fillWidth: true }
                    }
                }
                FormRow {
                    label: "Scale"
                    Segment {
                        value: root.value("scale")
                        options: root.notSet.concat([{ value: "auto", label: "Auto" }, { value: "100", label: "100" }, { value: "125", label: "125" },
                                                     { value: "150", label: "150" }, { value: "175", label: "175" }, { value: "200", label: "200" }])
                        onPicked: function (v) { root.set("scale", v) }
                    }
                }

                Section { text: "DEVICES" }
                FormRow {
                    label: "Clipboard"
                    Segment { value: root.boolValue("clipboard"); options: root.onOff; onPicked: function (v) { root.setBool("clipboard", v) } }
                }
                FormRow {
                    label: "Sound"
                    Segment {
                        value: root.value("audio")
                        options: root.notSet.concat([{ value: "local", label: "Here" }, { value: "remote", label: "On remote" }, { value: "off", label: "Off" }])
                        onPicked: function (v) { root.set("audio", v) }
                    }
                }
                FormRow {
                    label: "Microphone"
                    Segment { value: root.boolValue("microphone"); options: root.onOff; onPicked: function (v) { root.setBool("microphone", v) } }
                }
                FormRow {
                    label: "Home folder"
                    Segment { value: root.boolValue("homeDrive"); options: root.onOff; onPicked: function (v) { root.setBool("homeDrive", v) } }
                }
                FormRow {
                    label: "Super key"
                    help: "Send to remote"
                    Segment { value: root.boolValue("grabKeyboard"); options: root.onOff; onPicked: function (v) { root.setBool("grabKeyboard", v) } }
                }
                FormRow {
                    label: "Unlock on return"
                    help: "Reconnect when back after"
                    Segment {
                        value: root.value("unlockAfter")
                        options: root.notSet.concat([{ value: "0", label: "Off" }, { value: "5", label: "5m" }, { value: "10", label: "10m" },
                                                     { value: "15", label: "15m" }, { value: "30", label: "30m" },
                                                     { value: "60", label: "60m" }])
                        onPicked: function (v) { root.set("unlockAfter", v === "" ? "" : Number(v)) }
                    }
                }

                Section { text: "VNC" }
                FormRow {
                    label: "Scaling"
                    Segment {
                        value: root.value("vncScaling")
                        options: root.notSet.concat([{ value: "fit", label: "Fit window" }, { value: "native", label: "Native" }, { value: "resize", label: "Resize remote" }])
                        onPicked: function (v) { root.set("vncScaling", v) }
                    }
                }
                FormRow {
                    label: "Quality"
                    Segment {
                        value: root.value("vncQuality")
                        options: root.notSet.concat([{ value: "auto", label: "Auto" }, { value: "high", label: "High" }, { value: "low", label: "Low" }])
                        onPicked: function (v) { root.set("vncQuality", v) }
                    }
                }
                FormRow {
                    label: "View only"
                    Segment { value: root.boolValue("viewOnly"); options: root.onOff; onPicked: function (v) { root.setBool("viewOnly", v) } }
                }

                Section { text: "CONNECTION (RDP)" }
                FormRow {
                    label: "Security"
                    Segment {
                        value: root.value("security")
                        options: root.notSet.concat([{ value: "auto", label: "Auto" }, { value: "nla", label: "NLA" }, { value: "tls", label: "TLS" }, { value: "rdp", label: "RDP" }])
                        onPicked: function (v) { root.set("security", v) }
                    }
                }
                FormRow {
                    label: "Network"
                    Segment {
                        value: root.value("network")
                        options: root.notSet.concat([{ value: "auto", label: "Auto" }, { value: "lan", label: "LAN" }, { value: "broadband", label: "Broadband" }, { value: "modem", label: "Slow" }])
                        onPicked: function (v) { root.set("network", v) }
                    }
                }
                FormRow {
                    label: "Ignore certificate"
                    Segment { value: root.boolValue("ignoreCert"); options: root.onOff; onPicked: function (v) { root.setBool("ignoreCert", v) } }
                }
                FormRow {
                    label: "Gateway"
                    help: "Empty: not set"
                    Input { maximumLength: Limits.host; text: root.value("gateway"); placeholderText: "gateway.example.com"; onTextEdited: root.set("gateway", text.trim()) }
                }
                FormRow {
                    label: "Kerberos KDC"
                    help: "Empty: not set"
                    Input { maximumLength: Limits.hostList; text: root.value("kdc"); placeholderText: "dc1.corp.lan, dc2.corp.lan"; onTextEdited: root.set("kdc", text.trim()) }
                }
            }
        }

        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.hairline }

        RowLayout {
            visible: root.members > 0
            Layout.fillWidth: true
            Layout.leftMargin: Theme.panelPad
            Layout.rightMargin: Theme.panelPad
            Layout.topMargin: Theme.gap
            spacing: Theme.gap
            Check { checked: root.apply; onToggled: root.apply = !checked }
            Text {
                textFormat: Text.PlainText
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                text: "Apply to the " + root.members + (root.members === 1 ? " connection" : " connections")
                      + " in this group: their own values for these settings go"
                      + (root.credential ? ", and they inherit its credentials" : "")
                color: Theme.foreground
                font.family: Theme.font
                font.pixelSize: Theme.small
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.margins: Theme.gap * 1.5
            Layout.leftMargin: Theme.panelPad
            Layout.rightMargin: Theme.panelPad
            spacing: Theme.gap
            ActionButton {
                visible: !root.isNew
                danger: true
                icon: "\uf1f8"
                text: root.deleteArmed ? "Press again to delete" : "Delete"
                onClicked: {
                    if (root.deleteArmed) {
                        root.deleted(root.originalName)
                    } else {
                        root.deleteArmed = true
                        disarm.restart()
                    }
                }
            }
            Text {
                textFormat: Text.PlainText
                Layout.fillWidth: true
                text: root.error || (root.deleteArmed ? (root.members > 0
                      ? "Its " + root.members + (root.members === 1 ? " connection stays" : " connections stay") + ", without a group"
                      : "") : "")
                wrapMode: Text.WordWrap
                color: Theme.urgent
                font.family: Theme.font
                font.pixelSize: Theme.small
            }
            ActionButton { text: "Cancel"; hint: "esc"; onClicked: root.cancelled() }
            ActionButton { primary: true; text: "Save"; hint: "ctrl+s"; enabled_: !root.saving; onClicked: root.save() }
        }
    }
}
