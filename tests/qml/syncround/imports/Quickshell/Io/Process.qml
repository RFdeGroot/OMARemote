import QtQuick
QtObject {
    property var command: []
    property var environment: ({})
    property bool running: false
    property QtObject stdout
    signal exited(int code)
    onRunningChanged: {
        if (running)
            Rec.starts.push({ command: command, env: JSON.parse(JSON.stringify(environment || {})), proc: this })
    }
    // The test ends the process with this output.
    function finish(text) {
        if (stdout && stdout.text !== undefined)
            stdout.text = text
        running = false
        exited(0)
    }
}
