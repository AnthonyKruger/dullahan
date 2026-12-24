import QtQuick

Rectangle {
    id: seg
    property var options: []
    property int current: 0
    implicitHeight: 34
    implicitWidth: row.implicitWidth + 6
    radius: 2
    color: Theme.bg
    border.width: 1
    border.color: Theme.line
    Row {
        id: row
        anchors.centerIn: parent
        spacing: 2
        Repeater {
            model: seg.options
            delegate: Rectangle {
                id: option
                required property int index
                required property string modelData
                width: label.implicitWidth + 26
                height: 28
                radius: 2
                color: seg.current === index ? Theme.raised : area.hovered ? Theme.card : "transparent"
                Text {
                    textFormat: Text.PlainText
                    id: label
                    anchors.centerIn: parent
                    text: option.modelData
                    color: seg.current === option.index ? Theme.text : Theme.muted
                    font.pixelSize: 13
                    font.weight: Font.Medium
                }
                HoverHandler {
                    id: area
                    cursorShape: Qt.PointingHandCursor
                }
                TapHandler {
                    onTapped: seg.current = option.index
                }
            }
        }
    }
}
