import QtQuick

// The wheel and the touchpad on a pane that scrolls: `WheelScroll { view: pane }`, declared next to
// its ScrollHint. Omarchy sets Hyprland's touchpad scroll_factor to 0.4 for every app, so the
// touchpad's pixelDelta is already the right size: like Chrome and GTK the content follows it one
// to one while the fingers are down. When they lift (Wayland axis_stop, a ScrollEnd phase) it glides
// on with the speed the fingers had. Qt has no kinetic scrolling on Linux, and a Flickable flick
// slows at a constant rate and stops short and abruptly, so the glide is our own: the speed decays
// exponentially, like Chrome's, with a long soft tail. A new flick in the same direction while it
// still glides adds to its speed. A wheel notch (120) moves a hundred pixels, the same as
// Lockgroove, animated; notches in quick succession add up. The handler takes the event, so an
// inner pane scrolls alone, and a pane at its end does not pass it on. A write to contentY from
// outside (keyboard scrolling, positionViewAtIndex, a reset) stops the glide and the wheel
// animation. Not for the session view: its wheel goes to the remote session.
WheelHandler {
    id: handler
    required property Flickable view
    readonly property real wheelPixels: 100.0
    readonly property int wheelMs: 150
    // Samples older than this do not count towards the speed of the fingers.
    readonly property real historyMs: 100
    // The fingers must have moved this recently before the lift, else they had stopped: no glide.
    readonly property real lastSampleMs: 50
    // Below this speed (px/s) there is no glide.
    readonly property real minVelocity: 50
    // The glide's speed decays as exp(-t / glideTau): Chrome keeps about 0.97 of it per 8 ms frame.
    readonly property real glideTau: 0.30
    // The glide ends below this speed (px/s).
    readonly property real glideStopVelocity: 20
    // The fastest glide (px/s), a boosted quick flick included.
    readonly property real maxVelocity: 30000

    // Recent touchpad movement, content pixels with the time in ms: [{t, dy}].
    property var samples: []
    // The glide: its speed in px/s in flick's sign (positive: content down, contentY falls).
    property bool gliding: false
    property real glideVelocity: 0
    // The speed of a glide that a new gesture interrupted, for the boost at that gesture's lift.
    property real carryVelocity: 0
    property real wheelTarget: 0
    // The value the wheel animation is at; each step is clamped to the current bounds and written.
    property real wheelY: 0
    // The last contentY this handler wrote: another value in contentYChanged came from outside.
    property real lastWritten: NaN
    // True while writeY assigns contentY: the changes it causes are ours (a view may round it).
    property bool writing: false
    // The position the glide computes from: a view may round contentY, which would eat slow steps.
    property real exactY: 0

    onWheelYChanged: {
        if (wheelAnim.running)
            writeY(clampY(wheelY))
    }

    readonly property NumberAnimation wheelAnim: NumberAnimation {
        target: handler
        property: "wheelY"
        duration: handler.wheelMs
        easing.type: Easing.OutCubic
    }

    readonly property FrameAnimation glideAnim: FrameAnimation {
        running: handler.gliding
        onTriggered: handler.glideStep(frameTime)
    }

    readonly property Connections viewWatch: Connections {
        target: handler.view
        function onDraggingChanged() {
            if (handler.view.dragging) {
                handler.wheelAnim.stop()
                handler.stopGlide()
            }
        }
        function onContentYChanged() {
            if (handler.writing || handler.view.contentY === handler.lastWritten)
                return
            // A view may round the fractional contentY we wrote, later and on its own (a touchpad
            // log: 2034.2 -> 2034 right after the lift). Under a pixel is that, not an outside write.
            if (Math.abs(handler.view.contentY - handler.lastWritten) < 1) {
                handler.lastWritten = handler.view.contentY
                return
            }
            handler.wheelAnim.stop()
            handler.wheelTarget = handler.view.contentY
            handler.carryVelocity = 0
            handler.stopGlide()
        }
    }

    function writeY(y) {
        writing = true
        view.contentY = y
        writing = false
        lastWritten = view.contentY
        exactY = y
    }

    function clampY(y) {
        const minY = view.originY
        const maxY = Math.max(minY, minY + view.contentHeight - view.height)
        return Math.max(minY, Math.min(maxY, y))
    }

    // Ends the glide where it is. The speed it had is not kept here: see carry in beginGesture.
    function stopGlide() {
        if (!gliding)
            return
        gliding = false
        glideVelocity = 0
    }

    // Starts a glide with speed v (px/s, flick's sign).
    function startGlide(v) {
        exactY = view.contentY
        glideVelocity = v
        gliding = true
    }

    // One frame of the glide, dt in seconds. The speed decays, the view moves, and the glide ends
    // when it is slow or the view hits its end.
    function glideStep(dt) {
        if (!gliding)
            return
        const v = glideVelocity * Math.exp(-dt / glideTau)
        const want = exactY - v * dt
        const y = clampY(want)
        glideVelocity = v
        writeY(y)
        if (Math.abs(v) < glideStopVelocity || y !== want)
            stopGlide()
    }

    // A running glide stops for a new gesture, and its speed is kept for the boost.
    function interruptGlide() {
        if (gliding)
            carryVelocity = glideVelocity
        stopGlide()
    }

    // A touchpad gesture starts: stop a glide or a wheel animation, forget the old movement.
    function beginGesture() {
        wheelAnim.stop()
        view.cancelFlick()
        carryVelocity = 0
        interruptGlide()
        samples = []
    }

    // Moves the view one to one with the touchpad's pixelDelta (positive: content down, so contentY
    // falls), clamped, and remembers it for the speed. `now` in ms, for tests.
    function scrollBy(pixelDeltaY, now) {
        const t = now === undefined ? Date.now() : now
        wheelAnim.stop()
        view.cancelFlick()
        interruptGlide()
        writeY(clampY(view.contentY - pixelDeltaY))
        const keep = samples.filter(s => t - s.t <= historyMs)
        keep.push({ t: t, dy: pixelDeltaY })
        samples = keep
        return true
    }

    // The speed of the fingers in px/s, in flick's sign (positive: content down). 0 with fewer than
    // two recent samples.
    function velocity(now) {
        const t = now === undefined ? Date.now() : now
        const recent = samples.filter(s => t - s.t <= historyMs)
        if (recent.length < 2)
            return 0
        const span = recent[recent.length - 1].t - recent[0].t
        if (span <= 0)
            return 0
        let sum = 0
        for (let i = 1; i < recent.length; ++i)
            sum += recent[i].dy
        return sum / span * 1000
    }

    // The fingers lift: a fast, recent movement glides on, faster when it adds to a glide in the
    // same direction. A slow lift or the other direction forgets that glide. True when it glides.
    function endGesture(now) {
        const t = now === undefined ? Date.now() : now
        let v = velocity(t)
        const last = samples.length > 0 ? samples[samples.length - 1].t : -1e9
        const carry = carryVelocity
        samples = []
        carryVelocity = 0
        if (Math.abs(v) < minVelocity || t - last > lastSampleMs)
            return false
        if (carry * v > 0)
            v += carry
        v = Math.max(-maxVelocity, Math.min(maxVelocity, v))
        startGlide(v)
        return true
    }

    // One wheel step in notches (positive: up, contentY falls), animated. Notches in quick
    // succession add up from the target; from rest it starts at the real contentY.
    function wheelNotch(notches) {
        const base = wheelAnim.running ? wheelTarget : view.contentY
        const to = clampY(base - notches * wheelPixels)
        view.cancelFlick()
        carryVelocity = 0
        stopGlide()
        wheelAnim.stop()
        wheelTarget = to
        if (to === view.contentY)
            return true
        wheelY = view.contentY
        wheelAnim.from = view.contentY
        wheelAnim.to = to
        wheelAnim.start()
        return true
    }

    target: null
    acceptedDevices: PointerDevice.AllDevices
    acceptedModifiers: Qt.NoModifier
    orientation: Qt.Vertical
    onWheel: event => {
        // Only a touchpad has phases. A mouse wheel on Wayland also carries a pixelDelta (15 a
        // step whatever the wheel turned), so it goes by its angleDelta.
        const touchpad = event.phase !== Qt.NoScrollPhase
        if (!touchpad) {
            if (event.angleDelta.y === 0)
                return
            event.accepted = wheelNotch(event.angleDelta.y / 120.0)
            return
        }
        if (event.phase === Qt.ScrollBegin)
            beginGesture()
        if (event.pixelDelta.y !== 0)
            scrollBy(event.pixelDelta.y)
        if (event.phase === Qt.ScrollEnd)
            endGesture()
        event.accepted = true
    }
}
