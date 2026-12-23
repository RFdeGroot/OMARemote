import QtQuick
import QtQuick.Shapes

// OMARemote's mark, the app icon in the theme's colours: a screen on a stand, its frame open on the
// left where an arrow goes in. The geometry of share/omarchy-icons/papercraft/omaremote.svg.tpl
// without its hard shadows, in that file's units (the drawing spans 59..428 by 86..416), scaled into
// 21 by 22 cells with its aspect ratio kept and centred.
Item {
    id: root
    property int cell: 1
    property color frameColor: Theme.accent
    property color markColor: Theme.iconMark

    implicitWidth: 21 * cell
    implicitHeight: 22 * cell

    Shape {
        id: drawing
        readonly property real k: Math.min(root.width / 369, root.height / 330)
        width: 369
        height: 330
        preferredRendererType: Shape.CurveRenderer
        transform: [
            Translate { x: -59; y: -86 },
            Scale { xScale: drawing.k; yScale: drawing.k },
            Translate { x: (root.width - 369 * drawing.k) / 2; y: (root.height - 330 * drawing.k) / 2 }
        ]

        // The stand: its neck and its foot.
        ShapePath {
            strokeColor: "transparent"
            fillColor: root.frameColor
            PathSvg { path: "M240 344H280V396H240Z" }
        }
        ShapePath {
            strokeColor: "transparent"
            fillColor: root.frameColor
            PathSvg { path: "M183 386H337Q352 386 352 401Q352 416 337 416H183Q168 416 168 401Q168 386 183 386Z" }
        }
        // The screen behind the frame.
        ShapePath {
            strokeColor: "transparent"
            fillColor: Qt.alpha(Theme.muted, 0.2)
            PathSvg { path: "M132 106H388Q408 106 408 126V314Q408 334 388 334H132Q112 334 112 314V126Q112 106 132 106Z" }
        }
        // The frame, open on the left.
        ShapePath {
            strokeColor: root.frameColor
            strokeWidth: 40
            fillColor: "transparent"
            capStyle: ShapePath.RoundCap
            joinStyle: ShapePath.RoundJoin
            PathSvg { path: "M112 160V126Q112 106 132 106H388Q408 106 408 126V314Q408 334 388 334H132Q112 334 112 314V280" }
        }
        // The arrow: into another machine.
        ShapePath {
            strokeColor: root.markColor
            strokeWidth: 42
            fillColor: "transparent"
            capStyle: ShapePath.RoundCap
            joinStyle: ShapePath.RoundJoin
            PathSvg { path: "M80 220H300M242 162L300 220L242 278" }
        }
    }
}
