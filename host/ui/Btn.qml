import QtQuick
import QtQuick.Controls

AbstractButton {
    id: control
    // primary | default | danger | ghost
    property string kind: "default"
    property bool compact: false
    readonly property color ink: kind === "primary" ? Theme.accentInk : kind === "danger" ? Theme.danger : kind === "ghost" ? Theme.soft : Theme.text
    implicitHeight: compact ? 28 : 34
    implicitWidth: label.implicitWidth + (compact ? 22 : 30)
    hoverEnabled: true
    opacity: enabled ? 1 : 0.4
    font.pixelSize: 13
    font.weight: Font.Medium
    background: Rectangle {
        radius: 2
        color: {
            if (control.kind === "primary")
                return control.down ? Qt.darker(Theme.accent, 1.2) : control.hovered ? Qt.lighter(Theme.accent, 1.1) : Theme.accent;
            if (control.kind === "danger")
                return control.down || control.hovered ? Theme.dangerDim : "transparent";
            if (control.kind === "ghost")
                return control.down || control.hovered ? Theme.hover : "transparent";
            return control.down ? Theme.line : control.hovered ? Theme.hover : Theme.raised;
        }
        border.width: control.visualFocus ? 2 : control.kind === "default" || control.kind === "danger" ? 1 : 0
        border.color: control.visualFocus ? Theme.accent : control.kind === "danger" ? Qt.alpha(Theme.danger, 0.45) : Theme.line
    }
    contentItem: Text {
        id: label
        text: control.text
        font: control.font
        color: control.ink
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
    HoverHandler {
        cursorShape: Qt.PointingHandCursor
    }
}
