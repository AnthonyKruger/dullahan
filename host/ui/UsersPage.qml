import QtQuick
import QtQuick.Layouts

ColumnLayout {
    id: page
    required property var app
    readonly property bool groups: kind.current === 1
    readonly property var query: groups ? groupQuery : userQuery
    spacing: 14
    function load() {
        userQuery.run();
        groupQuery.run();
    }
    Component.onCompleted: load()

    Query {
        id: userQuery
        app: page.app
        action: "users"
    }
    Query {
        id: groupQuery
        app: page.app
        action: "groups"
    }
    Connections {
        target: page.app
        function onChanged(action, ok) {
            if (action === "create-user" || action === "create-group")
                page.load();
        }
    }
    PageHeader {
        title: "Users & groups"
        subtitle: "Accounts inside the server environment. Services each run under their own."
        Btn {
            kind: "primary"
            text: page.groups ? "Add group" : "Add user"
            enabled: page.app.ready
            onClicked: {
                nameField.clear();
                adder.fault = "";
                adder.open();
                nameField.forceActiveFocus();
            }
        }
    }
    RowLayout {
        spacing: 14
        Layout.fillWidth: true
        Seg {
            id: kind
            options: ["Users", "Groups"]
        }
        Item {
            Layout.fillWidth: true
        }
        Toggle {
            id: all
            text: "System accounts"
        }
    }
    DataTable {
        Layout.fillWidth: true
        Layout.fillHeight: true
        rows: page.query.rows ? page.query.rows.filter(r => all.checked || !r.system) : null
        raw: page.query.text
        error: page.query.error
        loading: page.query.loading
        sortKey: "id"
        emptyTitle: page.groups ? "No groups yet" : "No users yet"
        columns: page.groups ? [
            {
                "key": "name",
                "title": "Group",
                "strong": true
            },
            {
                "key": "id",
                "title": "ID",
                "width": 110,
                "right": true,
                "mono": true
            },
            {
                "key": "members",
                "title": "Members"
            }
        ] : [
            {
                "key": "name",
                "title": "User",
                "strong": true
            },
            {
                "key": "id",
                "title": "ID",
                "width": 110,
                "right": true,
                "mono": true
            },
            {
                "key": "home",
                "title": "Home",
                "mono": true
            },
            {
                "key": "role",
                "title": "Used for",
                "label": r => {
                    if (r.name === "steward")
                        return "Terminal and files";
                    return "";
                }
            },
            {
                "key": "shell",
                "title": "Shell",
                "width": 110,
                "mono": true
            }
        ]
    }
    Modal {
        id: adder
        property string fault: ""
        title: page.groups ? "Add a group" : "Add a user"
        width: 400
        function submit() {
            const name = nameField.text.trim();
            if (!/^[a-z][a-z0-9_-]{0,30}$/.test(name)) {
                fault = "Start with a letter, then lower-case letters, digits, dashes or underscores.";
                return;
            }
            close();
            if (page.groups)
                page.app.run("create-group", name, "Creating group " + name, "Group " + name + " created");
            else
                page.app.run("create-user", name, "Creating account " + name, "Account " + name + " created");
        }
        Field {
            id: nameField
            placeholderText: "Name"
            Layout.fillWidth: true
            onAccepted: adder.submit()
        }
        Text {
            textFormat: Text.PlainText
            text: adder.fault || (page.groups ? "" : "The account gets a home directory and no password. It cannot sign in remotely.")
            visible: text !== ""
            color: adder.fault ? Theme.danger : Theme.faint
            font.pixelSize: 12
            wrapMode: Text.Wrap
            Layout.fillWidth: true
        }
        footer: [
            Btn {
                kind: "primary"
                text: "Add"
                onClicked: adder.submit()
            },
            Btn {
                text: "Cancel"
                onClicked: adder.close()
            }
        ]
    }
}
