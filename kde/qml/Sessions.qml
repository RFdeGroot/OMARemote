pragma Singleton

import QtQuick
import DeskHatch

// Running and recent sessions. Each is supervised by omaremote-session outside this process; this
// side asks it to launch and stop, and reads the list again whenever it says something changed.
QtObject {
    id: root

    property var sessions: []
    property bool loaded: false
    readonly property int activeCount: sessions.filter(isActive).length

    function isActive(s) {
        return !!s && (s.state === "connecting" || s.state === "connected")
    }

    function get(sid) {
        for (let i = 0; i < sessions.length; i++)
            if (sessions[i].id === sid)
                return sessions[i]
        return null
    }

    function activeFor(id) {
        return sessions.filter(function (s) { return s.connection === id && isActive(s) })
    }

    // The sessions of one connection, newest first (the order of the list).
    function forConnection(id) {
        return sessions.filter(function (s) { return s.connection === id })
    }

    // The newest session of a connection decides the dot beside it: connecting, connected, failed or "".
    function stateFor(id) {
        const mine = sessions.filter(function (s) { return s.connection === id })
        if (mine.length === 0)
            return ""
        for (let i = 0; i < mine.length; i++)
            if (isActive(mine[i]))
                return mine[i].state
        return mine[0].state === "failed" ? "failed" : ""
    }

    // width and height are the tab's size in device pixels.
    function launchInTab(id, width, height, scale) {
        Backend.detach(["launch", id, "--tab", Math.round(width) + "x" + Math.round(height) + "@" + scale])
    }

    function stop(sid) {
        Backend.detach(["stop", sid])
    }

    function forget(sid) {
        Backend.detach(["forget", sid])
    }

    property bool listing: false
    property bool again: false

    // Overlapping asks are coalesced: one more read after the running one.
    function refresh() {
        if (root.listing) {
            root.again = true
            return
        }
        root.listing = true
        Backend.call(["list"], undefined, function (answer) {
            root.listing = false
            if (Array.isArray(answer)) {
                root.sessions = answer
                root.loaded = true
            } else {
                console.warn("omaremote-session list gave no list")
            }
            if (root.again) {
                root.again = false
                root.refresh()
            }
        })
    }

    // Only watched: the change is what counts.
    property FileWatch watch: FileWatch { onChanged: root.refresh() }

    // A supervisor killed outright writes nothing; a slow poll while something runs catches it.
    property Timer poll: Timer {
        interval: 3000
        repeat: true
        running: root.activeCount > 0
        onTriggered: root.refresh()
    }

    Component.onCompleted: {
        Backend.call(["paths"], undefined, function (answer) {
            if (answer && answer.changes)
                root.watch.path = answer.changes
            root.refresh()
        })
    }
}
