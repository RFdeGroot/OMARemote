import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import "js/Limits.js" as Limits

// A question from a session: credentials, a certificate, or an ssh host key. It only asks; the
// SessionTab passes the answer to the view.
FocusScope {
    id: root

    // RdpView.prompt: {kind: auth|cert|hostkey, reason, user, domain, host, changed, ...}
    property var prompt: ({})
    property string sessionName: ""

    signal credentials(string user, string domain, string password)
    // 1 trust, 2 once
    signal certificate(int answer)
    signal cancelled()

    readonly property bool isAuth: prompt.kind === "auth"
    readonly property bool isTrust: prompt.kind === "cert" || prompt.kind === "hostkey"
    // A VNC password has no user; neither VNC form has a domain.
    readonly property bool needsUser: isAuth && prompt.reason !== "vnc-password"
    readonly property bool needsDomain: isAuth && String(prompt.reason).indexOf("vnc") !== 0
    // The first thing to fill in: the user name when none is known, else the password.
    readonly property bool userFirst: needsUser && !prompt.user

    implicitWidth: Math.min(Kirigami.Units.gridUnit * 30, parent ? parent.width - Kirigami.Units.gridUnit * 2 : 0)
    implicitHeight: frame.implicitHeight

    function focusFirst() {
        if (isAuth)
            (userFirst ? userField : passwordField).forceActiveFocus()
        else
            forceActiveFocus()
    }
    onPromptChanged: {
        passwordField.text = ""
        Qt.callLater(focusFirst)
    }
    Component.onCompleted: focusFirst()

    function cancel() {
        passwordField.text = ""
        root.cancelled()
    }

    function submit() {
        root.credentials(userField.text, domainField.text, passwordField.text)
        passwordField.text = ""
    }

    Keys.onPressed: function (event) {
        if (event.key === Qt.Key_Escape) {
            root.cancel()
            event.accepted = true
        } else if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter) && root.isTrust) {
            root.certificate(1)
            event.accepted = true
        }
    }

    Rectangle {
        id: frame
        anchors.fill: parent
        implicitHeight: body.implicitHeight + Kirigami.Units.gridUnit * 2
        radius: Kirigami.Units.cornerRadius
        color: Kirigami.Theme.backgroundColor
        border.width: 1
        border.color: root.prompt.changed ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.highlightColor

        ColumnLayout {
            id: body
            x: Kirigami.Units.gridUnit
            y: Kirigami.Units.gridUnit
            width: parent.width - Kirigami.Units.gridUnit * 2
            spacing: Kirigami.Units.largeSpacing

            Kirigami.Heading {
                Layout.fillWidth: true
                level: 3
                wrapMode: Text.Wrap
                textFormat: Text.PlainText
                text: root.prompt.kind === "cert" ? (root.prompt.changed ? qsTr("The certificate of %1 has changed").arg(root.prompt.host)
                                                                         : qsTr("Trust %1?").arg(root.prompt.host))
                    : root.prompt.kind === "hostkey" ? (root.prompt.changed ? qsTr("%1 shows a key of a new type").arg(root.prompt.host)
                                                                            : qsTr("Trust %1?").arg(root.prompt.host))
                    : root.prompt.reason === "gateway" ? qsTr("Sign in to the gateway")
                    : root.prompt.reason === "vnc-password" ? qsTr("Password for %1").arg(root.sessionName)
                    : qsTr("Sign in to %1").arg(root.sessionName)
            }

            QQC2.Label {
                Layout.fillWidth: true
                visible: root.prompt.kind === "cert"
                wrapMode: Text.Wrap
                textFormat: Text.PlainText
                color: root.prompt.changed ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.textColor
                text: !visible ? "" : (root.prompt.changed
                    ? qsTr("This can mean the server was reinstalled, or that someone is intercepting the connection. Only continue if you expected this.")
                    : qsTr("The server's certificate could not be verified, which is normal for servers with a self-signed certificate."))
                    + "\n\n" + qsTr("Subject:") + "  " + root.prompt.subject + "\n" + qsTr("Issuer:") + "   " + root.prompt.issuer + "\n" + root.prompt.fingerprint
            }

            QQC2.Label {
                Layout.fillWidth: true
                visible: root.prompt.kind === "hostkey"
                wrapMode: Text.Wrap
                textFormat: Text.PlainText
                color: root.prompt.changed ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.textColor
                text: !visible ? "" : (root.prompt.changed
                        ? qsTr("This computer already knows other keys of this host. That is expected after its ssh was upgraded, but can also mean someone is intercepting the connection. Only continue if you expected this.") + "\n\n"
                        : qsTr("This computer has not connected to it before. "))
                    + qsTr("Trusting adds its key to ~/.ssh/known_hosts, as ssh does when you answer yes. To check it, run ssh-keygen -lf /etc/ssh/ssh_host_%1_key.pub on that machine.")
                        .arg(String(root.prompt.key).split(" ")[0].toLowerCase() || "ed25519")
                    + "\n\n" + root.prompt.details
            }

            Kirigami.FormLayout {
                Layout.fillWidth: true
                visible: root.isAuth
                QQC2.TextField {
                    id: userField
                    Kirigami.FormData.label: qsTr("User name")
                    visible: root.needsUser
                    maximumLength: Limits.user
                    text: root.prompt.user || ""
                    onAccepted: (root.needsDomain ? domainField : passwordField).forceActiveFocus()
                }
                QQC2.TextField {
                    id: domainField
                    Kirigami.FormData.label: qsTr("Domain")
                    visible: root.needsDomain
                    maximumLength: Limits.domain
                    text: root.prompt.domain || ""
                    onAccepted: passwordField.forceActiveFocus()
                }
                Kirigami.PasswordField {
                    id: passwordField
                    Kirigami.FormData.label: qsTr("Password")
                    maximumLength: Limits.password
                    onAccepted: root.submit()
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Kirigami.Units.smallSpacing
                Item { Layout.fillWidth: true }
                QQC2.Button { text: qsTr("Cancel"); icon.name: "dialog-cancel"; onClicked: root.cancel() }
                QQC2.Button {
                    visible: root.prompt.kind === "cert"
                    text: qsTr("Once")
                    onClicked: root.certificate(2)
                }
                QQC2.Button {
                    highlighted: true
                    text: root.isTrust ? qsTr("Trust") : qsTr("Sign in") // plain-ok: constants
                    icon.name: root.isTrust ? "dialog-ok" : "network-connect"
                    onClicked: root.isTrust ? root.certificate(1) : root.submit()
                }
            }
        }
    }
}
