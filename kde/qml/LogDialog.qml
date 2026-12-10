import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import DeskHatch
import "js/Format.js" as Format
import "js/Plain.js" as Plain

// A session's log (`omaremote-session read log`: the end of its own file), compacted into lines
// like Omarchy's log view, with warnings and errors alone as an option.
Kirigami.Dialog {
    id: root

    property var session: null
    property string raw: ""
    property bool problemsOnly: false
    readonly property var lines: Format.logLines(raw, problemsOnly)

    title: session ? Plain.plain(qsTr("Log of %1 · %2").arg(session.name).arg(Format.clock(session.started))) : qsTr("Log")
    standardButtons: Kirigami.Dialog.Close
    padding: Kirigami.Units.smallSpacing
    preferredWidth: Kirigami.Units.gridUnit * 50
    preferredHeight: Kirigami.Units.gridUnit * 28

    function show(s) {
        session = s
        raw = ""
        Backend.call(["read", "log", s.id], undefined, function (answer) {
            if (answer && typeof answer.text === "string")
                root.raw = answer.text
            else
                root.raw = ""
        })
        open()
    }

    customFooterActions: [
        Kirigami.Action {
            text: qsTr("Warnings and errors only")
            icon.name: "view-filter"
            checkable: true
            checked: root.problemsOnly
            onTriggered: root.problemsOnly = checked
        }
    ]

    ListView {
        id: view
        implicitHeight: Kirigami.Units.gridUnit * 24
        clip: true
        model: root.lines
        onCountChanged: Qt.callLater(positionViewAtEnd)
        QQC2.ScrollBar.vertical: QQC2.ScrollBar {}
        delegate: QQC2.Label {
            required property var modelData
            width: ListView.view.width
            text: modelData.text
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            font: Kirigami.Theme.fixedWidthFont
            color: modelData.level === "ERROR" ? Kirigami.Theme.negativeTextColor
                 : modelData.level === "WARN" ? Kirigami.Theme.neutralTextColor : Kirigami.Theme.textColor
        }
        QQC2.Label {
            anchors.centerIn: parent
            visible: view.count === 0
            opacity: 0.7
            text: qsTr("Nothing in the log.")
        }
    }
}
