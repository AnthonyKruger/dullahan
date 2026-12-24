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
        action: "processes"
    }
    PageHeader {
        title: "Processes"
        subtitle: query.rows ? query.rows.length + " running in the server environment" : ""
        Field {
            id: find
            placeholderText: "Filter"
            Layout.preferredWidth: 200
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
        rows: query.rows
        raw: query.text
        error: query.error
        loading: query.loading
        filter: find.text
        filterKeys: ["command", "user", "pid"]
        columns: [
            {
                "key": "command",
                "title": "Command",
                "strong": true
            },
            {
                "key": "user",
                "title": "User",
                "width": 150
            },
            {
                "key": "pid",
                "title": "PID",
                "width": 90,
                "right": true,
                "mono": true
            },
            {
                "key": "cpuText",
                "sort": "cpu",
                "title": "CPU",
                "width": 90,
                "right": true,
                "mono": true
            },
            {
                "key": "memoryText",
                "sort": "memory",
                "title": "Memory",
                "width": 110,
                "right": true,
                "mono": true
            },
            {
                "key": "elapsedText",
                "sort": "elapsed",
                "title": "Running for",
                "width": 130,
                "right": true,
                "mono": true
            }
        ]
    }
}
