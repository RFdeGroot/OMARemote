.pragma library

// The panes of one SSH tab, as Ghostty splits them: an immutable tree. A leaf is a session id (a
// string); a node is {dir: "row" (a left of b) or "column" (a above b), ratio: a's share, a, b}.
// Every function returns a new tree or plain data and leaves its argument as it was.

// The smallest a pane is made, in logical pixels. A terminal under 50 sends no size at all.
var minWidth = 100
var minHeight = 80

function isLeaf(tree) {
    return typeof tree === "string"
}

// The session ids, left to right and top to bottom.
function leaves(tree) {
    if (!tree)
        return []
    return isLeaf(tree) ? [tree] : leaves(tree.a).concat(leaves(tree.b))
}

function node(dir, ratio, a, b) {
    return { dir: dir, ratio: ratio, a: a, b: b }
}

// Pane id in two: newId right of it ("row") or below it ("column").
function split(tree, id, dir, newId) {
    if (!tree)
        return tree
    if (isLeaf(tree))
        return tree === id ? node(dir, 0.5, id, newId) : tree
    return node(tree.dir, tree.ratio, split(tree.a, id, dir, newId), split(tree.b, id, dir, newId))
}

// The sibling takes the removed pane's place; null when nothing is left.
function remove(tree, id) {
    if (!tree)
        return null
    if (isLeaf(tree))
        return tree === id ? null : tree
    var a = remove(tree.a, id), b = remove(tree.b, id)
    if (a === null)
        return b
    if (b === null)
        return a
    return node(tree.dir, tree.ratio, a, b)
}

// The pane that gets the keyboard when id closes: the one next to it in the sibling that takes its
// place. "" when there is none.
function successor(tree, id) {
    if (!tree || isLeaf(tree))
        return ""
    if (tree.a === id)
        return leaves(tree.b)[0]
    if (tree.b === id) {
        var before = leaves(tree.a)
        return before[before.length - 1]
    }
    return successor(tree.a, id) || successor(tree.b, id)
}

function replace(tree, from, to) {
    if (!tree)
        return tree
    if (isLeaf(tree))
        return tree === from ? to : tree
    return node(tree.dir, tree.ratio, replace(tree.a, from, to), replace(tree.b, from, to))
}

// A node's two halves and the divider between them, on whole pixels: together exactly the area.
function halves(tree, x, y, w, h, gap) {
    var row = tree.dir === "row"
    var room = Math.max(0, (row ? w : h) - gap)
    var first = Math.max(0, Math.min(room, Math.round(room * tree.ratio)))
    return row ? { a: { x: x, y: y, width: first, height: h },
                   divider: { x: x + first, y: y, width: gap, height: h },
                   b: { x: x + first + gap, y: y, width: room - first, height: h } }
               : { a: { x: x, y: y, width: w, height: first },
                   divider: { x: x, y: y + first, width: w, height: gap },
                   b: { x: x, y: y + first + gap, width: w, height: room - first } }
}

// Calls leaf(id, rect) and inner(tree, path, rect, halves) down the tree. path: "a" and "b" steps.
function walk(tree, rect, gap, path, leaf, inner) {
    if (!tree)
        return
    if (isLeaf(tree)) {
        if (leaf)
            leaf(tree, rect)
        return
    }
    var parts = halves(tree, rect.x, rect.y, rect.width, rect.height, gap)
    if (inner)
        inner(tree, path, rect, parts)
    walk(tree.a, parts.a, gap, path + "a", leaf, inner)
    walk(tree.b, parts.b, gap, path + "b", leaf, inner)
}

function area(x, y, w, h) {
    return { x: Math.round(x), y: Math.round(y), width: Math.round(w), height: Math.round(h) }
}

// {id: {x, y, width, height}}
function rects(tree, x, y, w, h, gap) {
    var out = {}
    walk(tree, area(x, y, w, h), gap, "", function (id, r) { out[id] = r }, null)
    return out
}

// [{path, dir, x, y, width, height, area}]: the divider's rect, and the area of the node it parts
// (what a drag measures its ratio in).
function dividers(tree, x, y, w, h, gap) {
    var out = []
    walk(tree, area(x, y, w, h), gap, "", null, function (n, path, rect, parts) {
        out.push({ path: path, dir: n.dir, x: parts.divider.x, y: parts.divider.y,
                   width: parts.divider.width, height: parts.divider.height, area: rect })
    })
    return out
}

// The least width ("row") or height ("column") at which every pane in the tree keeps its minimum.
function need(tree, dir, gap) {
    if (isLeaf(tree))
        return dir === "row" ? minWidth : minHeight
    if (tree.dir !== dir)
        return Math.max(need(tree.a, dir, gap), need(tree.b, dir, gap))
    var share = Math.max(0.01, Math.min(0.99, tree.ratio))
    return Math.ceil(Math.max(need(tree.a, dir, gap) / share, need(tree.b, dir, gap) / (1 - share))) + gap
}

function nodeAt(tree, path) {
    for (var i = 0; i < path.length && tree && !isLeaf(tree); i++)
        tree = path[i] === "a" ? tree.a : tree.b
    return i === path.length && tree && !isLeaf(tree) ? tree : null
}

function withRatio(tree, path, ratio) {
    if (path === "")
        return node(tree.dir, ratio, tree.a, tree.b)
    var first = path[0] === "a"
    return node(tree.dir, tree.ratio, first ? withRatio(tree.a, path.slice(1), ratio) : tree.a,
                first ? tree.b : withRatio(tree.b, path.slice(1), ratio))
}

// The divider at path to ratio. With the tab's size (w, h, gap), no pane goes under its minimum;
// where there is no room for that, the tree stays as it is. Without, the ratio stays within 0.1 to 0.9.
function setRatio(tree, path, ratio, w, h, gap) {
    var at = nodeAt(tree, path)
    if (!at || !isFinite(ratio))
        return tree
    var low = 0.1, high = 0.9
    if (w > 0 && h > 0) {
        var room = 0
        walk(tree, area(0, 0, w, h), gap, "", null, function (n, p, rect) {
            if (p === path)
                room = (at.dir === "row" ? rect.width : rect.height) - gap
        })
        if (room <= 0)
            return tree
        low = need(at.a, at.dir, gap) / room
        high = 1 - need(at.b, at.dir, gap) / room
        if (low > high)
            return tree
    }
    return withRatio(tree, path, Math.max(low, Math.min(high, ratio)))
}

// The pane nearest that way ("left", "right", "up", "down") that is beside this one, or "".
// Of two as near, the one that shares more of the edge, then the upper or left one.
function neighbour(rects, id, direction) {
    var from = rects[id]
    if (!from || ["left", "right", "up", "down"].indexOf(direction) < 0)
        return ""
    var across = direction === "left" || direction === "right"
    var best = "", bestFar = Infinity, bestShared = 0, bestStart = Infinity
    for (var other in rects) {
        if (other === id)
            continue
        var r = rects[other]
        var far = direction === "left" ? from.x - (r.x + r.width)
                : direction === "right" ? r.x - (from.x + from.width)
                : direction === "up" ? from.y - (r.y + r.height)
                : r.y - (from.y + from.height)
        var shared = across ? Math.min(from.y + from.height, r.y + r.height) - Math.max(from.y, r.y)
                            : Math.min(from.x + from.width, r.x + r.width) - Math.max(from.x, r.x)
        if (far < 0 || shared <= 0)
            continue
        var start = across ? r.y : r.x
        if (far < bestFar || (far === bestFar && (shared > bestShared || (shared === bestShared && start < bestStart)))) {
            best = other
            bestFar = far
            bestShared = shared
            bestStart = start
        }
    }
    return best
}

// Ghostty's resize_split: the nearest divider above the pane that moves that way goes px further.
function nudge(tree, id, direction, px, w, h, gap) {
    var dir = direction === "left" || direction === "right" ? "row"
            : direction === "up" || direction === "down" ? "column" : ""
    if (!dir || leaves(tree).indexOf(id) < 0)
        return tree
    var found = null
    gap = gap || 0
    walk(tree, area(0, 0, w, h), gap, "", null, function (n, path, rect) {
        // Walked from the top down: the last one that holds the pane is the nearest.
        if (n.dir === dir && leaves(n).indexOf(id) >= 0)
            found = { path: path, ratio: n.ratio, room: (dir === "row" ? rect.width : rect.height) - gap }
    })
    if (!found || found.room <= 0)
        return tree
    var sign = direction === "right" || direction === "down" ? 1 : -1
    // Measured from where the divider is drawn, so repeated steps do not drift.
    var at = Math.round(found.room * found.ratio)
    return setRatio(tree, found.path, (at + sign * px) / found.room, w, h, gap)
}
