import QtQuick
import QtQuick.Layouts

ColumnLayout {
    id: page
    required property var app
    // requests that only read
    readonly property var quiet: ["processes", "storage", "network", "sockets", "firewall", "users", "groups", "logs", "services", "installed", "search", "show", "updates", "holds", "history", "repositories", "plan-install", "plan-remove"]
    spacing: 14
    Component.onCompleted: query.run()

    Query {
        id: query
        app: page.app
        action: "logs"
    }
    PageHeader {
        title: "Activity"
        subtitle: "What this Head asked the server to do, newest first. Times are the server's clock."
        Toggle {
            id: all
            text: "Include lookups"
        }
        Btn {
            text: "Refresh"
            enabled: !query.loading
            onClicked: query.run()
        }
    }
    DataTable {
        Layout.fillWidth: true
        Layout.fillHeight: true
        rows: query.rows ? query.rows.filter(r => all.checked || !page.quiet.includes(r.action)) : null
        raw: query.text
        error: query.error
        loading: query.loading
        emptyTitle: "No changes recorded"
        emptyText: "Installs, service changes and new accounts appear here."
        columns: [
            {
                "key": "time",
                "title": "Time",
                "width": 170,
                "mono": true
            },
            {
                "key": "action",
                "title": "Action",
                "width": 150,
                "strong": true
            },
            {
                "key": "target",
                "title": "Target",
                "width": 220,
                "mono": true
            },
            {
                "key": "result",
                "title": "Result",
                "label": r => r.ok ? (r.action === "manager" ? r.result : "") : r.result
            },
            {
                "key": "ok",
                "title": "Status",
                "width": 110,
                "kind": "pill",
                "label": r => r.action === "manager" ? "Note" : r.ok ? "Done" : "Failed",
                "tone": r => r.action === "manager" ? "info" : r.ok ? "good" : "bad"
            }
        ]
    }
}
