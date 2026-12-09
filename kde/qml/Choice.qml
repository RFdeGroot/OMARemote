import QtQuick
import QtQuick.Controls as QQC2

// A combo box over {text, value} options that always shows `value` (the editor's state, not what
// was last clicked): a pick says `picked(value)`, and the caller decides what it changes.
QQC2.ComboBox {
    id: root

    property var options: []
    property string value: ""
    signal picked(string value)

    textRole: "text"
    valueRole: "value"
    model: root.options

    function follow() {
        root.currentIndex = Qt.binding(function () { root.count; root.options; return root.indexOfValue(root.value) })
    }

    onActivated: {
        root.picked(String(root.currentValue))
        root.follow()
    }
    Component.onCompleted: root.follow()
}
