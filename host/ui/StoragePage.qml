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
        action: "storage"
    }
    PageHeader {
        title: "Storage"
        subtitle: "Filesystems visible to the server environment"
        Toggle {
            id: all
            text: "Temporary filesystems"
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
        rows: query.rows ? query.rows.filter(r => all.checked || !r.virtual) : null
        raw: query.text
        error: query.error
        loading: query.loading
        rowHeight: 46
        columns: [
            {
                "key": "mount",
                "title": "Mounted at",
                "strong": true,
                "mono": true
            },
            {
                "key": "device",
                "title": "Device",
                "mono": true
            },
            {
                "key": "type",
                "title": "Type",
                "width": 80
            },
            {
                "key": "percent",
                "title": "Used",
                "width": 200,
                "kind": "bar"
            },
            {
                "key": "free",
                "title": "Free",
                "width": 100,
                "right": true,
                "mono": true
            },
            {
                "key": "size",
                "title": "Size",
                "width": 100,
                "right": true,
                "mono": true
            }
        ]
    }
}
