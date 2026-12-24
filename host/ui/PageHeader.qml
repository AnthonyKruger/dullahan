import QtQuick
import QtQuick.Layouts

RowLayout {
    id: header
    property string title: ""
    property string subtitle: ""
    default property alias actions: tools.data
    spacing: 12
    Layout.fillWidth: true
    ColumnLayout {
        spacing: 3
        Layout.fillWidth: true
        Text {
            textFormat: Text.PlainText
            text: header.title
            color: Theme.accent
            font.family: Theme.display
            font.pixelSize: 23
            font.weight: Font.DemiBold
        }
        Text {
            textFormat: Text.PlainText
            visible: header.subtitle !== ""
            text: header.subtitle
            color: Theme.muted
            font.pixelSize: 13
            elide: Text.ElideRight
            Layout.fillWidth: true
        }
    }
    RowLayout {
        id: tools
        spacing: 8
        Layout.alignment: Qt.AlignVCenter
    }
}
