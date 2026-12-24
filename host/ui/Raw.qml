import QtQuick
import QtQuick.Controls

// Plain output exactly as the server wrote it.
Rectangle {
    id: raw
    property alias text: area.text
    property bool tail: false
    color: Theme.bg
    radius: Theme.radius
    border.width: 1
    border.color: Theme.line
    onTextChanged: Qt.callLater(function () {
        area.cursorPosition = raw.tail ? area.length : 0;
    })
    ScrollView {
        anchors.fill: parent
        anchors.margins: 1
        clip: true
        TextArea {
            id: area
            readOnly: true
            selectByMouse: true
            padding: 14
            color: Theme.soft
            selectionColor: Theme.accentDim
            selectedTextColor: Theme.text
            font.family: Theme.mono
            font.pixelSize: 12
            wrapMode: TextEdit.WrapAnywhere
            background: null
        }
    }
}
