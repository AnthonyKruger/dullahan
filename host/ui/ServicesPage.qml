import QtQuick
import QtQuick.Layouts

ColumnLayout {
    id: page
    required property var app
    spacing: 14
    Component.onCompleted: query.run()

    Query {
        id: query
        app: page.app
        action: "services"
    }
    PageHeader {
        title: "Services"
        subtitle: "Manage Debian services with systemctl in the admin terminal."
        Btn {
            text: "Refresh"
            enabled: !query.loading
            onClicked: query.run()
        }
        Btn {
            text: "Admin terminal"
            enabled: page.app.online
            onClicked: {
                const error = head.adminTerminal(page.app.host);
                if (error)
                    page.app.notify(error, true);
            }
        }
    }
    DataTable {
        Layout.fillWidth: true
        Layout.fillHeight: true
        rows: page.app.services
        error: query.error
        loading: query.loading
        emptyTitle: "No service units"
        columns: [
            { "key": "name", "title": "Unit", "mono": true, "width": 260 },
            { "key": "description", "title": "Description" },
            { "key": "state", "title": "State", "width": 125, "kind": "pill",
                "tone": r => Theme.serviceTone(r.state) }
        ]
    }
}
