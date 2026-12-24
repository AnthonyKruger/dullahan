import QtQuick
import QtQuick.Layouts

Rectangle {
    id: card
    default property alias content: inner.data
    property string title: ""
    property alias spacing: inner.spacing
    property int padding: 18
    color: Theme.card
    radius: Theme.radius
    border.width: 1
    border.color: Theme.line
    implicitHeight: inner.implicitHeight + 2 * padding
    implicitWidth: inner.implicitWidth + 2 * padding
    property Item rivets: Item {
        parent: card
        anchors.fill: parent
        Repeater {
            model: 4
            delegate: Rectangle {
                required property int index
                width: 5
                height: 5
                x: (index % 2 ? card.width - 8 : 3)
                y: (index > 1 ? card.height - 8 : 3)
                color: "#987444"
                rotation: 45
            }
        }
    }
    ColumnLayout {
        id: inner
        anchors.fill: parent
        anchors.margins: card.padding
        spacing: 12
        Text {
            textFormat: Text.PlainText
            visible: card.title !== ""
            text: card.title
            color: Theme.text
            font.family: Theme.display
            font.pixelSize: 14
            font.weight: Font.DemiBold
        }
    }
}
