import QtQuick
import Quickshell.Io

// Run by tests/test_sync_round.py: ui/Sync.qml (as a plain item) against stub Store, Sessions and
// Process types. Prints one "RESULT {json}" line.
Item {
    function last(op) {
        var s = Rec.starts.filter(function (x) { return x.command[1] === op })
        return s[s.length - 1]
    }
    function count(op) {
        return Rec.starts.filter(function (x) { return x.command[1] === op }).length
    }
    readonly property string ok: JSON.stringify({ system: "laptop", purged: [], report: {
        added: [], updated: [], restored: [], trashed: [], pendingDeletions: [], pendingAddress: [], errors: [] } })
    function allowed(start) {
        return [JSON.parse(start.env.OMAREMOTE_ALLOW_DELETIONS), JSON.parse(start.env.OMAREMOTE_ALLOW_ADDRESS)]
    }
    function round(r, key, args, ending) {
        Sync.syncNow.apply(Sync, args)
        var start = last("sync")
        r[key] = allowed(start)
        last("sync").proc.finish(ending)
    }
    Component.onCompleted: {
        var r = {}
        try {
            r.startup = Sync.busy ? count("sync") : 0 // the first use starts the singleton, and its first round
            if (r.startup)
                last("sync").proc.finish(ok)
            var a1 = { id: "c1", key: "k1" }, a2 = { id: "c2", key: "k2" }
            var d1 = { system: "laptop", ids: ["c1", "c2"] }, d2 = { system: "tablet", ids: ["c3"] }
            // An allowance belongs to one round: after every kind of end, the next round has none.
            var endings = { answer: ok, error: '{"error":"x"}', silent: "", late: "not json" }
            for (var k in endings) {
                round(r, "first_" + k, [[d1], [a1]], endings[k])
                round(r, "next_" + k, [], ok)
            }
            // An answer given while a round runs is sent with the next one, then cleared.
            Sync.syncNow()
            var running = last("sync")
            var before = count("sync")
            Sync.syncNow([], [a1])
            Sync.syncNow([d2], [a2])
            Sync.syncNow([], [a2])
            r.during = count("sync") - before
            running.proc.finish(ok)
            r.running = allowed(running)
            Sync.syncNow()
            r.deferred = allowed(last("sync"))
            last("sync").proc.finish('{"error":"x"}')
            Sync.syncNow()
            r.afterwards = allowed(last("sync"))
            last("sync").proc.finish(ok)
            // The answer to changed addresses and deletions names what was shown.
            Sync.pendingAddress = [{ system: "laptop", id: "c1", name: "Files", from: "files.acme.test", to: "new.example.com", key: "k1" }]
            Sync.confirmAddress(true)
            r.accepted = allowed(last("sync"))
            last("sync").proc.finish(ok)
            Sync.pending = { system: "laptop", ids: ["c1", "c2"], names: ["A", "B"] }
            Sync.confirmPending(true)
            r.trashed = allowed(last("sync"))
            last("sync").proc.finish(ok)
            // Keep withdraws an Accept that is still waiting for the same ones.
            Sync.syncNow()
            var busyRound = last("sync")
            Sync.syncNow([d1], [a1, a2])
            Sync.pendingAddress = [{ system: "laptop", id: "c1", name: "Files", from: "a", to: "b", key: "k1" }]
            Sync.confirmAddress(false)
            Sync.pending = { system: "laptop", ids: ["c1", "c2"], names: ["A", "B"] }
            Sync.confirmPending(false)
            busyRound.proc.finish(ok)
            Sync.syncNow()
            r.kept = allowed(last("sync"))
            last("sync").proc.finish(ok)
            // What waits too long is dropped.
            Sync.syncNow()
            var slow = last("sync")
            Sync.syncNow([d2], [a2])
            Sync.waitTimeout = 0
            slow.proc.finish(ok)
            Sync.syncNow()
            Sync.waitTimeout = 60000
            r.expired = allowed(last("sync"))
            last("sync").proc.finish(ok)
            // What waits is dropped when the store breaks, or when sync is switched off.
            Sync.syncNow()
            var third = last("sync")
            Sync.syncNow([d2], [a2])
            Store.broken = true
            r.cleared = [Sync.waitingAllow.length, Sync.waitingAddress.length]
            Store.broken = false
            third.proc.finish(ok)
            Sync.syncNow()
            var fourth = last("sync")
            Sync.syncNow([d2], [a2])
            Store.ui = { sync: { folder: "" } }
            Sync.syncNow()
            r.disabled = [Sync.waitingAllow.length, Sync.waitingAddress.length]
            Store.ui = { sync: { folder: "/sync", interval: 0 } }
            fourth.proc.finish(ok)
            // Only the folder is remembered, never an import file named after a server.
            Store.uiSet = []
            Sync.chosen("import", "/home/user/files/acme-server.json", ["/home/user/files/acme-server.json"])
            Sync.chosen("export", "/home/user/out/mine.json")
            Sync.chosen("import", "/top.json", ["/top.json"])
            r.remembered = Store.uiSet
            Store.ui = { sync: { folder: "/sync", interval: 0 }, lastFolder: "/home/user/files" }
            Sync.browse("import", "import", "Import", Sync.lastPath, "")
            r.argv = last("pick").command
            r.pickEnv = last("pick").env
        } catch (e) {
            r.error = String(e)
        }
        console.log("RESULT " + JSON.stringify(r))
        Qt.exit(0)
    }
}
