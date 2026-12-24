import QtQuick
import QtQuick.Layouts

ColumnLayout {
    id: page
    required property var app
    spacing: 14
    function load() {
        links.run();
        ports.run();
    }
    Component.onCompleted: load()

    Query {
        id: links
        app: page.app
        action: "network"
    }
    Query {
        id: ports
        app: page.app
        action: "sockets"
    }
    PageHeader {
        title: "Network"
        subtitle: "Interfaces and open connections"
        Toggle {
            id: all
            text: "Active connections"
        }
        Btn {
            text: "Refresh"
            enabled: !links.loading && !ports.loading
            onClicked: page.load()
        }
    }
    RowLayout {
        visible: links.rows !== null
        spacing: 12
        Layout.fillWidth: true
        Repeater {
            model: (links.rows || []).filter(l => !l.loopback)
            delegate: Card {
                id: link
                required property var modelData
                spacing: 8
                Layout.fillWidth: true
                Layout.maximumWidth: 460
                RowLayout {
                    Layout.fillWidth: true
                    Text {
                        textFormat: Text.PlainText
                        text: link.modelData.name
                        color: Theme.text
                        font.pixelSize: 15
                        font.weight: Font.DemiBold
                        Layout.fillWidth: true
                    }
                    Pill {
                        text: link.modelData.up ? "Connected" : "Down"
                        tone: link.modelData.up ? "good" : "idle"
                    }
                }
                Repeater {
                    model: link.modelData.addresses
                    delegate: Text {
                        required property string modelData
                        text: modelData
                        color: Theme.soft
                        font.family: Theme.mono
                        font.pixelSize: 12
                    }
                }
                Text {
                    textFormat: Text.PlainText
                    text: link.modelData.received + " received  ·  " + link.modelData.sent + " sent" + (link.modelData.mac ? "  ·  " + link.modelData.mac : "")
                    color: Theme.muted
                    font.pixelSize: 12
                    elide: Text.ElideRight
                    Layout.fillWidth: true
                }
            }
        }
        Item {
            Layout.fillWidth: true
        }
    }
    DataTable {
        Layout.fillWidth: true
        Layout.fillHeight: true
        rows: ports.rows ? ports.rows.filter(r => all.checked || r.listening) : null
        raw: ports.text
        error: ports.error || links.error
        loading: ports.loading
        emptyTitle: "Nothing is listening"
        columns: [
            {
                "key": "process",
                "title": "Process",
                "strong": true
            },
            {
                "key": "protocol",
                "title": "Protocol",
                "width": 100,
                "label": r => r.protocol.toUpperCase()
            },
            {
                "key": "port",
                "title": "Port",
                "width": 100,
                "mono": true
            },
            {
                "key": "address",
                "title": "Address",
                "mono": true
            },
            {
                "key": "peer",
                "title": "Peer",
                "mono": true,
                "label": r => r.listening ? "—" : r.peer
            },
            {
                "key": "state",
                "title": "State",
                "width": 130,
                "kind": "pill",
                "label": r => r.listening ? "Listening" : "Connected",
                "tone": r => r.listening ? "good" : "info"
            }
        ]
    }
}
