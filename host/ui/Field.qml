import QtQuick
import QtQuick.Controls

TextField {
    id: control
    property bool invalid: false
    implicitHeight: 34
    leftPadding: 11
    rightPadding: 11
    color: Theme.text
    font.pixelSize: 13
    placeholderTextColor: Theme.faint
    selectionColor: Theme.accentDim
    selectedTextColor: Theme.text
    selectByMouse: true
    opacity: enabled ? 1 : 0.5
    background: Rectangle {
        radius: 2
        color: Theme.bg
        border.width: control.activeFocus ? 2 : 1
        border.color: control.invalid ? Theme.danger : control.activeFocus ? Theme.accent : Theme.line
    }
}
