import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Popup {
    id: modal
    property string title: ""
    default property alias body: content.data
    property alias footer: buttons.data
    property int bodySpacing: 12
    parent: Overlay.overlay
    anchors.centerIn: parent
    width: 460
    modal: true
    focus: true
    padding: 0
    closePolicy: Popup.CloseOnEscape
    Overlay.modal: Rectangle {
        color: "#b3070b0e"
    }
    background: Rectangle {
        color: Theme.card
        radius: 10
        border.width: 1
        border.color: Theme.line
    }
    enter: Transition {
        NumberAnimation {
            property: "opacity"
            from: 0
            to: 1
            duration: 110
        }
    }
    contentItem: ColumnLayout {
        spacing: 0
        Text {
            textFormat: Text.PlainText
            text: modal.title
            color: Theme.text
            font.pixelSize: 16
            font.weight: Font.DemiBold
            wrapMode: Text.Wrap
            Layout.fillWidth: true
            Layout.margins: 22
            Layout.bottomMargin: 14
        }
        ColumnLayout {
            id: content
            spacing: modal.bodySpacing
            Layout.fillWidth: true
            Layout.leftMargin: 22
            Layout.rightMargin: 22
        }
        Item {
            // the first button declared sits at the right edge
            implicitHeight: buttons.implicitHeight
            Layout.fillWidth: true
            Layout.margins: 22
            Layout.topMargin: 20
            Row {
                id: buttons
                anchors.right: parent.right
                spacing: 8
                layoutDirection: Qt.RightToLeft
            }
        }
    }
}
