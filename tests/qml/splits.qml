import QtQuick
import "../../ui/js/Splits.js" as Splits

// Run by tests/test_splits.py: qml6 -platform offscreen splits.qml. Prints one "RESULT {json}" line.
Item {
    // How often each pixel of the area is in a pane.
    function cover(tree, w, h) {
        var rects = Splits.rects(tree, 0, 0, w, h, 1)
        var count = new Array(w * h).fill(0)
        var whole = true
        for (var id in rects) {
            var r = rects[id]
            whole = whole && [r.x, r.y, r.width, r.height].every(Number.isInteger)
                    && r.x >= 0 && r.y >= 0 && r.x + r.width <= w && r.y + r.height <= h
            for (var y = r.y; y < r.y + r.height; y++)
                for (var x = r.x; x < r.x + r.width; x++)
                    count[y * w + x]++
        }
        var lines = 0
        Splits.dividers(tree, 0, 0, w, h, 1).forEach(function (d) { lines += d.width * d.height })
        return { bare: count.filter(function (n) { return n === 0 }).length,
                 twice: count.filter(function (n) { return n > 1 }).length, dividers: lines, whole: whole }
    }

    Component.onCompleted: {
        var r = {}
        try {
            r.one = Splits.split("a", "a", "row", "b")
            var three = Splits.split(r.one, "b", "column", "c")
            r.three = three
            r.oneAfter = Splits.split("a", "a", "row", "b")
            r.leaves = Splits.leaves(three)
            r.withoutA = Splits.remove(three, "a")
            r.withoutB = Splits.remove(three, "b")
            r.last = Splits.remove("a", "a")
            r.successor = [Splits.successor(three, "a"), Splits.successor(three, "b"), Splits.successor(three, "c"),
                           Splits.successor("a", "a")]
            r.replaced = Splits.leaves(Splits.replace(three, "b", "z"))
            r.rects = Splits.rects(three, 0, 0, 1001, 601, 1)
            r.cover = [[101, 77], [100, 100], [333, 200]].map(function (s) { return [s[0], s[1], cover(three, s[0], s[1])] })
            r.dividers = Splits.dividers(three, 0, 0, 1001, 601, 1)
            r.dragged = Splits.setRatio(three, "", 0.3, 1001, 601, 1).ratio
            r.widths = [0, 1].map(function (ratio) {
                var all = Splits.rects(Splits.setRatio(r.one, "", ratio, 1001, 601, 1), 0, 0, 1001, 601, 1)
                return [all.a.width, all.b.width]
            })
            var wide = Splits.split(Splits.split("a", "a", "row", "b"), "b", "row", "c")
            var squeezed = Splits.rects(Splits.setRatio(wide, "", 1, 1001, 601, 1), 0, 0, 1001, 601, 1)
            r.nested = { a: squeezed.a.width, b: squeezed.b.width, c: squeezed.c.width }
            r.noRoom = Splits.setRatio(r.one, "", 0.9, 150, 600, 1).ratio
            r.plain = [Splits.setRatio(r.one, "", 0).ratio, Splits.setRatio(r.one, "", 2).ratio]
            var shown = Splits.rects(three, 0, 0, 1001, 601, 1)
            r.beside = {}
            var ids = ["a", "b", "c"]
            for (var i = 0; i < ids.length; i++)
                r.beside[ids[i]] = ["left", "right", "up", "down"].map(function (d) {
                    return Splits.neighbour(shown, ids[i], d)
                })
            var right = Splits.nudge(three, "c", "right", 10, 1001, 601, 1)
            var after = Splits.rects(right, 0, 0, 1001, 601, 1)
            r.nudged = { a: after.a.width, b: after.b.width, c: after.c.width }
            r.back = Splits.rects(Splits.nudge(right, "a", "left", 10, 1001, 601, 1), 0, 0, 1001, 601, 1).a.width
            var down = Splits.rects(Splits.nudge(three, "b", "down", 10, 1001, 601, 1), 0, 0, 1001, 601, 1)
            r.down = [down.b.height, down.c.height]
            r.noAxis = Splits.nudge(r.one, "a", "down", 10, 1001, 601, 1) === r.one
            r.unknown = [JSON.stringify(Splits.split(three, "q", "row", "n")) === JSON.stringify(three),
                         JSON.stringify(Splits.remove(three, "q")) === JSON.stringify(three),
                         JSON.stringify(Splits.replace(three, "q", "n")) === JSON.stringify(three),
                         Splits.neighbour(shown, "q", "left") === "", Splits.neighbour(shown, "a", "sideways") === "",
                         Splits.successor(three, "q") === "", Splits.nudge(three, "q", "left", 10, 1001, 601, 1) === three,
                         Splits.setRatio(three, "aa", 0.2) === three, Splits.leaves(null).length === 0,
                         Splits.remove(null, "a") === null]
        } catch (e) {
            r.error = String(e) + " " + e.stack
        }
        console.log("RESULT " + JSON.stringify(r))
        Qt.exit(0)
    }
}
