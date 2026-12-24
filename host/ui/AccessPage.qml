import QtQuick
import QtQuick.Layouts

ColumnLayout {
    id: page
    required property var app
    property string fault: ""
    spacing: 14

    PageHeader {
        title: "Terminal & files"
        subtitle: "Choose a Debian administrator session or use the unprivileged steward account."
    }
    Card {
        Layout.fillWidth: true
        RowLayout {
            Layout.fillWidth: true
            Text {
                textFormat: Text.PlainText
                Layout.fillWidth: true
                text: "Debian root  ·  Manage packages with apt and services with systemctl. Trusted owners only."
                color: Theme.text
                font.pixelSize: 13
                wrapMode: Text.Wrap
            }
            Btn {
                text: "Admin terminal"
                kind: "primary"
                enabled: page.app.online
                onClicked: page.fault = head.adminTerminal(page.app.host)
            }
        }
    }
    RowLayout {
        spacing: 12
        Layout.fillWidth: true
        Repeater {
            model: [
                {
                    "title": "Steward terminal",
                    "text": "Open a shell on the server in a new terminal window.",
                    "button": "Open terminal",
                    "sftp": false
                },
                {
                    "title": "Files",
                    "text": "Move files to and from the server with SFTP.",
                    "button": "Open SFTP",
                    "sftp": true
                }
            ]
            delegate: Card {
                id: way
                required property var modelData
                readonly property string line: head ? head.command(page.app.host, modelData.sftp) : ""
                spacing: 10
                Layout.fillWidth: true
                Layout.preferredWidth: 100
                Layout.alignment: Qt.AlignTop
                Text {
                    textFormat: Text.PlainText
                    text: way.modelData.title
                    color: Theme.text
                    font.pixelSize: 15
                    font.weight: Font.DemiBold
                }
                Text {
                    textFormat: Text.PlainText
                    text: way.modelData.text
                    color: Theme.muted
                    font.pixelSize: 13
                    wrapMode: Text.Wrap
                    Layout.fillWidth: true
                }
                Rectangle {
                    color: Theme.bg
                    radius: 6
                    border.width: 1
                    border.color: Theme.line
                    Layout.fillWidth: true
                    Layout.preferredHeight: 64
                    Text {
                        textFormat: Text.PlainText
                        anchors.fill: parent
                        anchors.margins: 10
                        text: way.line
                        color: Theme.muted
                        font.family: Theme.mono
                        font.pixelSize: 11
                        wrapMode: Text.WrapAnywhere
                        maximumLineCount: 3
                        elide: Text.ElideRight
                    }
                }
                RowLayout {
                    spacing: 8
                    Btn {
                        kind: "primary"
                        text: way.modelData.button
                        enabled: page.app.online
                        onClicked: page.fault = head.terminal(page.app.host, way.modelData.sftp)
                    }
                    Btn {
                        text: "Copy command"
                        onClicked: {
                            head.copy(way.line);
                            page.app.notify("Command copied");
                        }
                    }
                }
            }
        }
    }
    Text {
        textFormat: Text.PlainText
        visible: page.fault !== ""
        text: page.fault
        color: Theme.danger
        font.pixelSize: 13
        wrapMode: Text.Wrap
        Layout.fillWidth: true
    }
    Text {
        textFormat: Text.PlainText
        text: "Admin terminal requires the v0.19 manager and this Head’s admin key. Debian shares the phone’s kernel and network."
        color: Theme.faint
        font.pixelSize: 12
        wrapMode: Text.Wrap
        Layout.fillWidth: true
    }
    Item {
        Layout.fillHeight: true
    }
}
