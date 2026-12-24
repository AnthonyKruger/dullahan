import QtQuick

Rectangle {
    id: meter
    property real value: 0
    readonly property color fill: value >= 90 ? Theme.danger : value >= 75 ? Theme.warn : Theme.accent
    implicitHeight: 4
    implicitWidth: 80
    radius: height / 2
    color: Theme.line
    Rectangle {
        height: parent.height
        radius: parent.radius
        width: Math.max(0, Math.min(1, meter.value / 100)) * parent.width
        color: meter.fill
        Behavior on width {
            NumberAnimation {
                duration: 250
                easing.type: Easing.OutCubic
            }
        }
    }
}
