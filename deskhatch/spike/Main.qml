import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window
import OMARemote

Window {
    width: 1280
    height: 860
    visible: true
    title: "DeskHatch spike · " + sessionId

    readonly property var prompt: view.prompt
    readonly property bool hasPrompt: prompt && prompt.kind !== undefined

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        Label {
            Layout.fillWidth: true
            Layout.margins: 6
            elide: Text.ElideRight
            text: sessionState + (view.state ? " · view " + view.state : "")
        }

        // The session's questions (SessionView.qml has the real ones): sign-in, certificate, host key.
        Frame {
            Layout.fillWidth: true
            visible: hasPrompt
            ColumnLayout {
                anchors.fill: parent
                Label {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    text: !hasPrompt ? ""
                        : prompt.kind === "auth" ? "Sign in to " + (prompt.domain || "the server") + " (" + prompt.reason + ")"
                        : prompt.kind === "cert" ? (prompt.changed ? "CHANGED certificate" : "New certificate") + " for "
                              + prompt.host + ":" + prompt.port + "\n" + prompt.subject + "\nissuer " + prompt.issuer
                              + "\n" + prompt.fingerprint
                        : prompt.host + (prompt.changed ? " shows a key of a new type" : " is new") + "\n" + prompt.details
                }
                RowLayout {
                    visible: hasPrompt && prompt.kind === "auth"
                    TextField { id: user; placeholderText: "user"; text: hasPrompt && prompt.user ? prompt.user : "" }
                    TextField { id: domain; placeholderText: "domain"; text: hasPrompt && prompt.domain ? prompt.domain : "" }
                    TextField { id: password; placeholderText: "password"; echoMode: TextInput.Password
                                onAccepted: signIn.clicked() }
                    Button {
                        id: signIn
                        text: "Sign in"
                        onClicked: { view.answerCredentials(user.text, domain.text, password.text); password.text = "" }
                    }
                }
                RowLayout {
                    Button { text: "Cancel"; onClicked: view.cancelPrompt() }
                    Button { visible: hasPrompt && prompt.kind === "cert"; text: "Once"; onClicked: view.answerCertificate(2) }
                    Button { visible: hasPrompt && prompt.kind !== "auth"; text: "Trust"; onClicked: view.answerCertificate(1) }
                }
            }
        }

        RdpView {
            id: view
            Layout.fillWidth: true
            Layout.fillHeight: true
            socketPath: sessionSocket
            followSize: true
            shareClipboard: true
            focus: !hasPrompt
        }
    }
}
