pragma Singleton
import QtQuick
QtObject {
    property bool loaded: true
    property bool broken: false
    property var ui: ({ sync: { folder: "/sync", interval: 0 } })
    property var uiSet: []
    signal edited()
    function setUi(key, value) { uiSet.push([key, value]) }
    function run(op, args, cb) { }
    function read() { }
}
