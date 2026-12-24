import QtQuick
import QtQuick.Controls

Switch {
    id: control
    spacing: 9
    font.pixelSize: 13
    opacity: enabled ? 1 : 0.45
    indicator: Rectangle {
        implicitWidth: 34
        implicitHeight: 20
        x: control.leftPadding
        y: (control.height - height) / 2
        radius: 10
        color: control.checked ? Theme.accent : Theme.raised
        border.width: control.visualFocus ? 2 : 1
        border.color: control.visualFocus ? Theme.accent : control.checked ? Theme.accent : Theme.line
        Rectangle {
            x: control.checked ? parent.width - width - 3 : 3
            y: 3
            width: 14
            height: 14
            radius: 7
            color: control.checked ? Theme.accentInk : Theme.muted
            Behavior on x {
                NumberAnimation {
                    duration: 120
                }
            }
        }
    }
    contentItem: Text {
        text: control.text
        font: control.font
        color: Theme.soft
        verticalAlignment: Text.AlignVCenter
        leftPadding: control.indicator.width + control.spacing
    }
    HoverHandler {
        cursorShape: Qt.PointingHandCursor
    }
}
