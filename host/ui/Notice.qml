import QtQuick
import QtQuick.Layouts

Item {
    id: notice
    property string title: ""
    property string text: ""
    property bool bad: false
    ColumnLayout {
        anchors.centerIn: parent
        width: Math.min(420, parent.width - 48)
        spacing: 6
        Text {
            textFormat: Text.PlainText
            visible: notice.title !== ""
            text: notice.title
            color: notice.bad ? Theme.danger : Theme.soft
            font.pixelSize: 14
            font.weight: Font.DemiBold
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            Layout.fillWidth: true
        }
        Text {
            textFormat: Text.PlainText
            visible: notice.text !== ""
            text: notice.text
            color: Theme.muted
            font.pixelSize: 13
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            lineHeight: 1.25
            Layout.fillWidth: true
        }
    }
}
