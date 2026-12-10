import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import OMARemote
import DeskHatch
import "js/Plain.js" as Plain

// One session: the remote picture fills the tab; in front of it, while connecting a busy
// indicator, a question from the session, or why it ended.
Item {
    id: root

    // The backend's record of this session (Sessions.sessions entry).
    property var session: null
    property bool current: false
    readonly property var connection: session ? Store.get(session.connection) : null
    readonly property bool live: Sessions.isActive(session)
    readonly property alias view: view
    readonly property bool hasPrompt: view.prompt && view.prompt.kind !== undefined
    readonly property bool hasFocus: view.activeFocus

    signal reconnectRequested()
    signal closeRequested()

    // The keyboard goes to what is on screen: a prompt, or the remote computer.
    function focusContent() {
        if (hasPrompt)
            card.focusFirst()
        else if (view.state === "connected" && live)
            view.forceActiveFocus()
    }
    onCurrentChanged: if (current) Qt.callLater(focusContent)
    onHasPromptChanged: if (current) Qt.callLater(focusContent)
    onLiveChanged: if (current) Qt.callLater(focusContent)

    Rectangle {
        anchors.fill: parent
        color: Qt.darker(Kirigami.Theme.backgroundColor, 1.25)
    }

    RdpView {
        id: view
        anchors.fill: parent
        socketPath: root.live && root.session && root.session.socket ? root.session.socket : ""
        // RDP: the desktop follows the tab unless fixed. VNC: fit scales the picture to the tab,
        // native shows it pixel for pixel, resize asks the server to follow the tab. SSH and Gliff
        // follow the tab.
        followSize: !root.connection ? true
                  : root.connection.protocol === "vnc" ? root.connection.vncScaling !== "fit"
                  : root.connection.protocol === "ssh" || root.connection.protocol === "gliff" ? true
                  : root.connection.display !== "fixed"
        desktopScale: root.connection && (root.connection.protocol || "rdp") === "rdp" && root.connection.scale !== "auto"
                      ? parseInt(root.connection.scale) : 0
        focus: root.current && !root.hasPrompt
        captureShortcuts: false
        shareClipboard: !!root.connection && root.connection.protocol !== "gliff"
                        && (root.connection.protocol === "ssh" || root.connection.clipboard !== false)
        offerAtConnect: !!root.connection && root.connection.protocol !== "vnc"
        // The remote desktop stays opaque; -1 leaves the terminal's own background.
        terminalAlpha: -1
        withholdPasswords: !root.connection || (root.connection.protocol === "vnc"
                                                 && root.connection.clipboardPasswords !== true)
    }

    // Connecting: what the backend says it is doing.
    ColumnLayout {
        anchors.centerIn: parent
        visible: root.live && view.state !== "connected" && !root.hasPrompt
        spacing: Kirigami.Units.largeSpacing
        QQC2.BusyIndicator {
            Layout.alignment: Qt.AlignHCenter
            running: parent.visible
        }
        QQC2.Label {
            Layout.alignment: Qt.AlignHCenter
            text: root.session && root.session.stage ? root.session.stage : qsTr("Connecting…")
            textFormat: Text.PlainText
            color: Kirigami.Theme.textColor
        }
    }

    // A question: dims the picture.
    Rectangle {
        anchors.fill: parent
        visible: root.hasPrompt
        color: Qt.alpha(Kirigami.Theme.backgroundColor, 0.85)
    }
    PromptCard {
        id: card
        anchors.centerIn: parent
        visible: root.hasPrompt
        prompt: root.hasPrompt ? view.prompt : ({})
        sessionName: root.session ? root.session.name : ""
        onCredentials: (user, domain, password) => view.answerCredentials(user, domain, password)
        onCertificate: answer => view.answerCertificate(answer)
        onCancelled: view.cancelPrompt()
    }

    // Ended or failed.
    Rectangle {
        anchors.fill: parent
        visible: !!root.session && !root.live
        color: Kirigami.Theme.backgroundColor
        Kirigami.PlaceholderMessage {
            anchors.centerIn: parent
            width: parent.width - Kirigami.Units.gridUnit * 4
            icon.name: root.session && root.session.state === "failed" ? "dialog-error" : "network-disconnect"
            text: root.session && root.session.state === "failed" ? qsTr("The connection failed") : qsTr("The session has ended") // plain-ok: constants
            explanation: root.session && root.session.error ? Plain.plain(root.session.error) : ""
            helpfulAction: Kirigami.Action {
                icon.name: "view-refresh"
                text: qsTr("Reconnect")
                onTriggered: root.reconnectRequested()
            }
            QQC2.Button {
                Layout.alignment: Qt.AlignHCenter
                icon.name: "tab-close"
                text: qsTr("Close Tab")
                onClicked: root.closeRequested()
            }
        }
    }
}
