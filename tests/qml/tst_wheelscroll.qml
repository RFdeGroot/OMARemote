import QtQuick
import QtTest

// Run by tests/test_wheelscroll.py through qmltestrunner (offscreen), with WheelScroll on the
// import path: the touchpad's one-to-one steps, its exponential glide and boost, the animated wheel steps, the clamps, and a real wheel event on a row, in the
// empty area, and on an inner pane inside an outer one.
Item {
    id: root
    width: 400
    height: 300

    ListView {
        id: list
        x: 20
        y: 20
        width: 150
        height: 200
        model: 100
        delegate: Rectangle { width: 150; height: 20; color: "gray" }
        WheelScroll { id: wheel; view: list }
    }

    // A short list: the wheel on the empty area below its rows.
    ListView {
        id: shortList
        x: 200
        y: 20
        width: 150
        height: 200
        model: 2
        delegate: Rectangle { width: 150; height: 20; color: "gray" }
        WheelScroll { id: shortWheel; view: shortList }
    }

    // A list whose model can shrink.
    ListView {
        id: shrinkList
        x: 360
        y: 20
        width: 30
        height: 200
        property int count: 100
        model: count
        delegate: Rectangle { width: 30; height: 20; color: "gray" }
        WheelScroll { id: shrinkWheel; view: shrinkList }
    }

    // An inner pane inside an outer one: only the inner takes the event.
    Flickable {
        id: outer
        x: 200
        y: 225
        width: 150
        height: 70
        contentHeight: 2000
        WheelScroll { view: outer }
        Flickable {
            id: inner
            width: 150
            height: 70
            contentHeight: 1000
            WheelScroll { view: inner }
        }
    }

    TestCase {
        name: "WheelScroll"
        when: windowShown

        function init() { list.contentY = 0; inner.contentY = 0; outer.contentY = 0 }

        function test_touchpad_is_one_to_one_and_clamped() {
            compare(wheel.scrollBy(-10, 0), true)
            compare(list.contentY, 10)
            wheel.scrollBy(4, 20)
            compare(list.contentY, 6)
            wheel.scrollBy(100, 40)
            compare(list.contentY, 0)
            wheel.scrollBy(-100000, 60)
            compare(list.contentY, list.contentHeight - list.height)
        }

        function fast(t0, dy) {
            for (let i = 0; i < 6; ++i)
                wheel.scrollBy(dy, t0 + i * 10)
        }

        function test_fast_gesture_glides_on() {
            fast(1000, -20)
            const before = list.contentY
            compare(before, 120)
            verify(wheel.velocity(1050) > -2100 && wheel.velocity(1050) < -1900)
            compare(wheel.endGesture(1060), true)
            verify(wheel.gliding)
            verify(wheel.glideVelocity < -1900 && wheel.glideVelocity > -2100)
            wheel.glideStep(0.008)
            verify(list.contentY > before)
            wheel.stopGlide()
        }

        function test_glide_decays_exponentially() {
            wheel.startGlide(-2000)
            const ratio = Math.exp(-0.008 / wheel.glideTau)
            let prev = wheel.glideVelocity
            for (let i = 0; i < 5; ++i) {
                wheel.glideStep(0.008)
                fuzzyCompare(wheel.glideVelocity / prev, ratio, 1e-6)
                prev = wheel.glideVelocity
            }
            wheel.stopGlide()
        }

        function test_glide_distance_is_v0_times_tau() {
            list.contentY = 0
            wheel.startGlide(-2000)
            let n = 0
            while (wheel.gliding && n++ < 5000)
                wheel.glideStep(0.008)
            verify(!wheel.gliding)
            const want = 2000 * wheel.glideTau
            verify(Math.abs(list.contentY - want) < want * 0.05, "distance " + list.contentY)
        }

        function test_glide_clamps_at_the_end_and_stops() {
            list.contentY = list.contentHeight - list.height - 10
            wheel.startGlide(-20000)
            wheel.glideStep(0.008)
            compare(list.contentY, list.contentHeight - list.height)
            verify(!wheel.gliding)
            compare(wheel.glideVelocity, 0)
            list.contentY = 5
            wheel.startGlide(20000)
            wheel.glideStep(0.008)
            compare(list.contentY, 0)
            verify(!wheel.gliding)
        }

        function test_velocity_is_capped() {
            for (let i = 0; i < 6; ++i)
                wheel.scrollBy(-2000, 1000 + i * 10)
            wheel.endGesture(1060)
            compare(wheel.glideVelocity, -wheel.maxVelocity)
            wheel.stopGlide()
        }

        function test_slow_gesture_does_not_glide() {
            for (let i = 0; i < 4; ++i)
                wheel.scrollBy(-20, 1000 + i * 150)
            compare(wheel.endGesture(1460), false)
            verify(!wheel.gliding)
            // Fast, but the fingers stopped before the lift.
            list.contentY = 0
            fast(2000, -20)
            compare(wheel.endGesture(2200), false)
            verify(!wheel.gliding)
        }

        function test_a_second_flick_in_the_same_direction_boosts() {
            fast(1000, -20)
            wheel.endGesture(1060)
            const first = wheel.glideVelocity
            wheel.glideStep(0.008)
            const running = wheel.glideVelocity
            // The new gesture begins: the glide stops at once.
            wheel.beginGesture()
            verify(!wheel.gliding)
            fast(2000, -20)
            wheel.endGesture(2060)
            verify(wheel.gliding)
            verify(wheel.glideVelocity < -3500)
            verify(wheel.glideVelocity > first + running - 200)
            wheel.stopGlide()
        }

        function test_first_movement_after_a_glide_also_boosts() {
            fast(1000, -20)
            wheel.endGesture(1060)
            fast(2000, -20)
            verify(wheel.gliding === false)
            wheel.endGesture(2060)
            verify(wheel.glideVelocity < -3500)
            wheel.stopGlide()
        }

        function test_the_other_direction_does_not_boost() {
            fast(1000, -20)
            wheel.endGesture(1060)
            wheel.beginGesture()
            list.contentY = 500
            fast(2000, 20)
            wheel.endGesture(2060)
            verify(wheel.glideVelocity > 1900 && wheel.glideVelocity < 2100)
            wheel.stopGlide()
        }

        function test_a_slow_lift_forgets_the_boost() {
            fast(1000, -20)
            wheel.endGesture(1060)
            wheel.beginGesture()
            wheel.scrollBy(-1, 2000)
            compare(wheel.endGesture(2500), false)
            fast(3000, -20)
            wheel.endGesture(3060)
            verify(wheel.glideVelocity > -2100)
            wheel.stopGlide()
        }

        function test_a_notch_and_a_touchpad_step_stop_the_glide() {
            wheel.startGlide(-2000)
            wheel.wheelNotch(-1)
            verify(!wheel.gliding)
            tryCompare(list, "contentY", 100)
            wheel.startGlide(-2000)
            wheel.scrollBy(-1, 0)
            verify(!wheel.gliding)
        }

        function test_a_notch_is_a_hundred_pixels_animated() {
            wheel.wheelNotch(-1)
            tryCompare(list, "contentY", 100)
            wheel.wheelNotch(2)
            tryCompare(list, "contentY", 0)
        }

        function test_quick_notches_add_up_and_clamp() {
            wheel.wheelNotch(-1)
            wheel.wheelNotch(-1)
            tryCompare(list, "contentY", 200)
            wheel.wheelNotch(-100)
            tryCompare(list, "contentY", list.contentHeight - list.height)
        }

        function test_notch_starts_from_the_real_position() {
            list.contentY = 500
            wheel.wheelNotch(-1)
            tryCompare(list, "contentY", 600)
        }

        function test_touchpad_stops_the_wheel_animation() {
            wheel.wheelNotch(-5)
            wheel.scrollBy(0, 0)
            const y = list.contentY
            wait(250)
            compare(list.contentY, y)
        }

        function test_a_real_wheel_event_on_a_row() {
            mouseWheel(list, 75, 50, 0, -120)
            tryCompare(list, "contentY", 100)
        }

        function test_a_real_wheel_event_on_empty_area() {
            // The short list has no row there, and nothing to scroll: stays at the top.
            mouseWheel(shortList, 75, 150, 0, -120)
            compare(shortList.contentY, 0)
            // A list with room below its last row still takes the wheel in the gap.
            list.height = 200
            list.contentY = 0
            mouseWheel(list, 75, 199, 0, -120)
            tryCompare(list, "contentY", 100)
        }

        // A gesture without ScrollBegin (it starts at ScrollUpdate, ends with an empty ScrollEnd)
        // during a glide still boosts, and the view rounding contentY by itself does not stop it.
        function test_gesture_without_begin_during_a_glide_boosts() {
            list.contentY = 0
            for (let i = 0; i < 6; ++i)
                wheel.scrollBy(-20.4, i * 10)
            verify(wheel.endGesture(50))
            verify(wheel.gliding)
            const first = wheel.glideVelocity
            list.contentY = Math.round(list.contentY)   // the view's own, later rounding
            verify(wheel.gliding)
            const mid = list.contentY
            for (let i = 0; i < 6; ++i)
                wheel.scrollBy(-20.4, 1000 + i * 10)
            verify(!wheel.gliding)
            verify(list.contentY > mid + 100)
            verify(wheel.endGesture(1050))
            verify(wheel.glideVelocity < first - 500)
            list.contentY = Math.round(list.contentY)
            verify(wheel.gliding)
            wheel.stopGlide()
        }

        function test_sub_pixel_rounding_does_not_stop_a_glide() {
            list.contentY = 500
            wheel.startGlide(-2000)
            wheel.glideStep(0.008)
            verify(wheel.gliding)
            list.contentY = list.contentY + 0.4
            verify(wheel.gliding)
            wheel.glideStep(0.008)
            verify(wheel.gliding)
            wheel.stopGlide()
        }

        // An outside write to contentY (keyboard jump, positionViewAtIndex, a reset) wins over a
        // running glide or wheel animation.
        function test_outside_write_stops_a_glide() {
            list.contentY = 500
            wheel.startGlide(-2000)
            wheel.glideStep(0.008)
            verify(wheel.gliding)
            list.contentY = 40
            verify(!wheel.gliding)
            wheel.glideStep(0.008)
            compare(list.contentY, 40)
            wait(100)
            compare(list.contentY, 40)
        }

        function test_position_view_at_index_stops_a_wheel_animation() {
            wheel.wheelNotch(-1)
            wheel.wheelNotch(-1)
            list.positionViewAtIndex(50, ListView.Beginning)
            const there = list.contentY
            compare(there, 1000)
            wait(300)
            compare(list.contentY, there)
            // The accumulated target is gone: the next notch starts from where the view is.
            wheel.wheelNotch(-1)
            tryCompare(list, "contentY", there + 100)
        }

        function test_content_shrinking_mid_wheel_animation_ends_at_the_new_max() {
            shrinkList.contentY = 0
            shrinkWheel.wheelNotch(-10)
            wait(40)
            shrinkList.count = 15
            const max = shrinkList.contentHeight - shrinkList.height
            tryCompare(shrinkWheel.wheelAnim, "running", false)
            verify(shrinkList.contentY <= max, "contentY " + shrinkList.contentY + " max " + max)
            shrinkList.count = 100
        }

        function test_inner_pane_takes_the_event_alone() {
            mouseWheel(inner, 50, 30, 0, -120)
            tryCompare(inner, "contentY", 100)
            compare(outer.contentY, 0)
        }
    }
}
