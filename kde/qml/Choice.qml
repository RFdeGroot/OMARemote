import QtQuick
import QtQuick.Controls as QQC2
import "js/Plain.js" as Plain

// A combo box over {text, value} options that always shows `value` (the editor's state, not what
// was last clicked): a pick says `picked(value)`, and the caller decides what it changes.
QQC2.ComboBox {
    id: root

    property var options: []
    property string value: ""
    signal picked(string value)

    textRole: "text"
    valueRole: "value"
    // The items' own text is rich-text capable: group, credential and key names are other systems' words.
    model: root.options.map(o => ({ text: Plain.plain(o.text), value: o.value }))

    function follow() {
        root.currentIndex = Qt.binding(function () { root.count; root.options; return root.indexOfValue(root.value) })
    }

    onActivated: {
        root.picked(String(root.currentValue))
        root.follow()
    }
    Component.onCompleted: root.follow()
}
