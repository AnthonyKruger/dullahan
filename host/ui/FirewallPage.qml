import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

ColumnLayout {
    id: page
    required property var app
    spacing: 14
    property bool canRemember: false
    property var rememberedPorts: []
    property string portWarning: ""
    Component.onCompleted: query.run()

    Connections {
        target: page.app
        function onChanged(action, ok) {
            if (action === "firewall-open" || action === "firewall-close" || action === "firewall-remember")
                query.run();
        }
    }

    Query {
        id: query
        app: page.app
        action: "firewall"
        onDone: payload => {
            page.canRemember = !!payload.canRemember;
            page.rememberedPorts = payload.rememberedPorts || [];
            page.portWarning = payload.portWarning || "";
            if (!page.canRemember)
                remember.checked = false;
        }
    }
    PageHeader {
        title: "Firewall"
        subtitle: "Allow new IPv4 connections from the local subnet. Temporary rules reset after a restart."
        Btn {
            text: "Refresh"
            enabled: !query.loading
            onClicked: query.run()
        }
    }
    RowLayout {
        spacing: 8
        ComboBox {
            id: protocol
            model: ["TCP", "UDP"]
            Accessible.name: "Protocol"
        }
        Field {
            id: port
            Layout.preferredWidth: 115
            placeholderText: "Port"
            Accessible.name: "Port number"
            inputMethodHints: Qt.ImhDigitsOnly
            validator: IntValidator { bottom: 1; top: 65535 }
        }
        Btn {
            text: "Open port"
            enabled: page.app.ready && port.acceptableInput && !query.loading
            onClicked: page.app.run(remember.checked ? "firewall-remember" : "firewall-open",
                                    protocol.currentText.toLowerCase() + "/" + Number(port.text),
                                    "Opening port " + port.text,
                                    remember.checked ? "Port opened and remembered" : "Port opened")
        }
        Btn {
            text: "Close port"
            enabled: page.app.ready && port.acceptableInput && !query.loading
            onClicked: page.app.run("firewall-close", protocol.currentText.toLowerCase() + "/" + Number(port.text), "Closing port " + port.text, "Port closed to new connections")
        }
    }
    CheckBox {
        id: remember
        text: "Remember for this Wi-Fi"
        enabled: page.canRemember && page.app.ready && !query.loading
    }
    Text {
        textFormat: Text.PlainText
        Layout.fillWidth: true
        visible: page.portWarning !== "" || (query.loaded && !query.error && !page.canRemember)
        text: page.portWarning || "Requires the v0.21 boot image and paired Wi-Fi."
        color: Theme.muted
        wrapMode: Text.WordWrap
    }
    DataTable {
        Layout.fillWidth: true
        Layout.fillHeight: true
        rows: query.rows
        raw: query.text
        error: query.error
        loading: query.loading
        emptyTitle: "No ports are open"
        columns: [
            {
                "key": "port",
                "title": "Port",
                "width": 110,
                "strong": true,
                "mono": true
            },
            {
                "key": "protocol",
                "title": "Protocol",
                "width": 110,
                "label": r => r.protocol.toUpperCase()
            },
            {
                "key": "source",
                "title": "Allowed from",
                "mono": true
            },
            {
                "key": "use",
                "title": "Used by",
                "label": r => {
                    if (r.port === "80")
                        return "Read-only dashboard";
                    if (r.port === "2223")
                        return "Paired Head";
                    return "Application";
                }
            },
            {
                "key": "saved",
                "title": "Remembered",
                "width": 115,
                "label": r => page.rememberedPorts.includes(r.protocol + "/" + r.port) ? "Yes" : ""
            },
            {
                "key": "interface",
                "title": "Interface",
                "width": 110
            },
            {
                "key": "packets",
                "title": "Packets",
                "width": 100,
                "right": true,
                "mono": true
            },
            {
                "key": "target",
                "title": "Rule",
                "width": 110,
                "kind": "pill",
                "label": r => r.target === "ACCEPT" ? "Allow" : r.target,
                "tone": r => r.target === "ACCEPT" ? "good" : "bad"
            }
        ]
    }
}
