import QtQuick

Rectangle {
    id: pill
    property string text: ""
    property string tone: "idle"
    implicitHeight: 22
    implicitWidth: row.implicitWidth + 18
    radius: 11
    color: Theme.dim(tone)
    Row {
        id: row
        anchors.centerIn: parent
        spacing: 6
        Rectangle {
            width: 6
            height: 6
            radius: 3
            color: Theme.tone(pill.tone)
            anchors.verticalCenter: parent.verticalCenter
        }
        Text {
            textFormat: Text.PlainText
            text: pill.text
            color: Theme.tone(pill.tone)
            font.pixelSize: 12
            font.weight: Font.Medium
        }
    }
}
