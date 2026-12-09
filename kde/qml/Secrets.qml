pragma Singleton

import QtQuick
import DeskHatch

// Passwords live in the keyring (Secret Service, through KWallet here) and only ever pass through
// `omaremote-session secret`: set reads the password on stdin, never on the command line.
// kind is "connection", "credential" or "gateway" (a connection's gateway password, by its id).
// Writes, clears and lookups go one at a time, in the order asked for, so none is dropped and a
// clear after a set wins. As Sessions.qml's secret queues in the Omarchy front end.
QtObject {
    id: root

    // "kind:id" -> true when the keyring holds that password, false when it does not. A missing key
    // is "not asked yet": see stored().
    property var known: ({})

    // true, false, or undefined (not asked yet). Reading it in a binding follows later answers.
    function stored(kind, id) {
        return id ? root.known[kind + ":" + id] : false
    }

    // Stores a password; done(ok) afterwards. The password is not kept: it is gone from the queue
    // the moment it is written.
    function set(kind, id, password, done) {
        enqueue({ op: "set", kind: kind, id: id, password: password, done: done || null })
    }

    function clear(kind, id, done) {
        enqueue({ op: "clear", kind: kind, id: id, done: done || null })
    }

    // Asks whether it is stored (the answer lands in `known`).
    function check(kind, id) {
        if (!id)
            return
        enqueue({ op: "has", kind: kind, id: id, done: null })
    }

    property var queue: []
    property bool running: false

    function enqueue(job) {
        root.queue = root.queue.concat([job])
        next()
    }

    function mark(kind, id, has) {
        const copy = Object.assign({}, root.known)
        copy[kind + ":" + id] = has
        root.known = copy
    }

    function next() {
        if (root.running || root.queue.length === 0)
            return
        const job = root.queue[0]
        root.queue = root.queue.slice(1)
        root.running = true
        // Nothing but the password goes on stdin, and only for set.
        const input = job.op === "set" ? job.password : undefined
        job.password = ""
        Backend.call(["secret", job.op, job.kind, job.id], input, function (answer, text, code) {
            const ok = code === 0
            if (job.op === "set")
                root.mark(job.kind, job.id, ok ? true : root.stored(job.kind, job.id) === true)
            else if (job.op === "clear")
                root.mark(job.kind, job.id, ok ? false : root.stored(job.kind, job.id))
            else
                root.mark(job.kind, job.id, ok)
            root.running = false
            if (job.done)
                job.done(ok)
            Qt.callLater(root.next)
        })
    }
}
