import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: page
    required property var app
    readonly property int tab: tabs.current
    readonly property var held: holds.rows || []
    readonly property var names: (installed.rows || []).map(p => p.name)
    // the name asked for first, then names starting with it
    readonly property var found: {
        if (!search.rows)
            return null;
        const term = search.name;
        const rank = p => p.name === term ? 0 : p.name.startsWith(term) ? 1 : 2;
        return search.rows.slice().sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name));
    }
    property string fault: ""
    spacing: 14

    function load() {
        installed.run();
        holds.run();
        updates.run();
    }
    function listing(items) {
        const shown = items.slice(0, 6).map(p => p.name).join(", ");
        return items.length > 6 ? shown + " and " + (items.length - 6) + " more" : shown;
    }
    function find() {
        const term = finder.text.trim().toLowerCase();
        if (!/^[a-z0-9][a-z0-9-]{0,60}$/.test(term)) {
            fault = "Search with letters, digits and dashes.";
            return;
        }
        fault = "";
        tabs.current = 2;
        search.clear();
        search.run(term);
    }
    function change(verb, name) {
        plan.action = "plan-" + verb;
        plan.clear();
        plan.run(name);
    }
    function inspect(name) {
        info.clear();
        info.run(name);
        sheet.open();
    }
    function maintain(action, label, done, question) {
        page.app.confirm({
            "title": label + "?",
            "body": question,
            "accept": label,
            "then": () => page.app.run(action, "", label, done)
        });
    }
    Component.onCompleted: load()
    Component.onDestruction: page.app.working = ""
    Binding {
        target: page.app
        property: "working"
        value: plan.loading ? "Checking what " + plan.name + " needs" : ""
    }

    Query {
        id: installed
        app: page.app
        action: "installed"
    }
    Query {
        id: holds
        app: page.app
        action: "holds"
    }
    Query {
        id: updates
        app: page.app
        action: "updates"
    }
    Query {
        id: search
        app: page.app
        action: "search"
    }
    Query {
        id: info
        app: page.app
        action: "show"
    }
    Query {
        id: report
        app: page.app
        property string heading: ""
        onDone: payload => {
            if (payload.ok && payload.text.trim() !== "")
                page.app.show(heading, payload.text);
            else
                page.app.notify(action === "history" ? "No package changes recorded yet" : payload.error || "Nothing to show", !payload.ok && action !== "history");
        }
    }
    Query {
        // an APT simulation, shown before anything changes
        id: plan
        app: page.app
        action: "plan-install"
        onDone: payload => {
            if (!payload.ok || !payload.rows) {
                page.app.notify(payload.error || "The server could not work out this change", true, payload.text);
                return;
            }
            const target = name, steps = payload.rows;
            if (action === "plan-install") {
                const total = steps.install.length + steps.upgrade.length;
                if (total === 0) {
                    page.app.notify(target + " is already installed and up to date");
                    return;
                }
                page.app.confirm({
                    "title": "Install " + target + "?",
                    "body": (total === 1 ? "One package" : total + " packages") + " will be installed: " + page.listing(steps.install.concat(steps.upgrade)) + "." + (steps.remove.length ? "\n\nRemoved to make room: " + page.listing(steps.remove) + "." : ""),
                    "detail": payload.text,
                    "accept": "Install",
                    "then": () => page.app.run("install", target, "Installing " + target, target + " installed")
                });
            } else {
                page.app.confirm({
                    "title": "Remove " + target + "?",
                    "body": steps.remove.length > 1 ? steps.remove.length + " packages will be removed: " + page.listing(steps.remove) + "." : "The package is removed. Its configuration and your files stay.",
                    "warning": steps.essential ? "This removes essential system packages and is likely to break the server." : "",
                    "detail": payload.text,
                    "accept": "Remove",
                    "danger": true,
                    "then": () => page.app.run("remove", target, "Removing " + target, target + " removed")
                });
            }
        }
    }
    Connections {
        target: page.app
        function onChanged(action, ok) {
            if (["install", "remove", "upgrade", "update", "repair", "configure", "hold", "unhold"].includes(action))
                page.load();
        }
    }

    PageHeader {
        title: "Packages"
        subtitle: page.fault || "Debian software on this server"
        Field {
            id: finder
            placeholderText: "Search Debian packages"
            invalid: page.fault !== ""
            enabled: page.app.ready
            Layout.preferredWidth: 250
            onAccepted: page.find()
            onTextEdited: page.fault = ""
        }
        Btn {
            text: "Search"
            enabled: page.app.ready && finder.text.trim() !== ""
            onClicked: page.find()
        }
        Btn {
            id: moreButton
            text: "Maintenance"
            enabled: page.app.ready
            onClicked: menu.open()
            Popup {
                id: menu
                y: parent.height + 6
                x: parent.width - width
                width: 250
                padding: 6
                background: Rectangle {
                    color: Theme.raised
                    radius: 8
                    border.width: 1
                    border.color: Theme.line
                }
                contentItem: Column {
                    spacing: 1
                    Repeater {
                        model: [
                            {
                                "text": "Check for updates",
                                "run": () => page.app.run("update", "", "Checking for updates", "Package lists are up to date")
                            },
                            {
                                "text": "Clear download cache",
                                "run": () => page.app.run("clean", "", "Clearing the download cache", "Download cache cleared")
                            },
                            {
                                "text": "Repair broken packages",
                                "run": () => page.maintain("repair", "Repair packages", "Repair finished", "APT installs or removes whatever is needed to satisfy broken dependencies.")
                            },
                            {
                                "text": "Finish interrupted setup",
                                "run": () => page.maintain("configure", "Finish setup", "Setup finished", "Configures packages that were unpacked but never set up, for example after a power loss.")
                            },
                            {
                                "text": "View history",
                                "run": () => {
                                    report.action = "history";
                                    report.heading = "Package history";
                                    report.run();
                                }
                            },
                            {
                                "text": "View repositories",
                                "run": () => {
                                    report.action = "repositories";
                                    report.heading = "Repositories";
                                    report.run();
                                }
                            }
                        ]
                        delegate: Rectangle {
                            id: item
                            required property var modelData
                            width: 238
                            height: 32
                            radius: 5
                            color: over.hovered ? Theme.hover : "transparent"
                            Text {
                                textFormat: Text.PlainText
                                x: 10
                                anchors.verticalCenter: parent.verticalCenter
                                text: item.modelData.text
                                color: Theme.text
                                font.pixelSize: 13
                            }
                            HoverHandler {
                                id: over
                                cursorShape: Qt.PointingHandCursor
                            }
                            TapHandler {
                                onTapped: {
                                    menu.close();
                                    item.modelData.run();
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    RowLayout {
        spacing: 12
        Layout.fillWidth: true
        Seg {
            id: tabs
            options: ["Installed" + (installed.rows ? "  " + installed.rows.length : ""), "Updates" + (updates.rows ? "  " + updates.rows.length : ""), "Search results"]
        }
        Field {
            id: narrow
            visible: page.tab === 0
            placeholderText: "Filter installed"
            Layout.preferredWidth: 200
        }
        Item {
            Layout.fillWidth: true
        }
        Btn {
            visible: page.tab === 1 && !!updates.rows && updates.rows.length > 0
            kind: "primary"
            text: "Install all updates"
            enabled: page.app.ready
            onClicked: page.app.confirm({
                "title": "Install " + updates.rows.length + (updates.rows.length === 1 ? " update?" : " updates?"),
                "body": page.listing(updates.rows) + ".\n\nRunning services keep their old version until you restart them.",
                "detail": updates.text,
                "accept": "Install updates",
                "then": () => page.app.run("upgrade", "", "Installing updates", "Updates installed")
            })
        }
    }
    DataTable {
        id: grid
        readonly property var source: [installed, updates, search][page.tab]
        Layout.fillWidth: true
        Layout.fillHeight: true
        rows: page.tab === 2 ? page.found : source.rows
        raw: page.tab === 2 && !search.loaded && !search.loading ? "" : source.rows === null ? source.text : ""
        error: source.error
        loading: source.loading || (page.app.job !== null && source.rows === null)
        filter: page.tab === 0 ? narrow.text : ""
        filterKeys: ["name"]
        emptyTitle: ["No packages installed", "Everything is up to date", search.loaded ? "No package matches “" + search.name + "”" : "Search Debian's catalogue"][page.tab]
        emptyText: ["", "Use Maintenance → Check for updates to look again.", search.loaded ? "Search looks at package names. Try a shorter word, or check for updates first to fetch the catalogue." : "Type a name above, such as nginx or python3."][page.tab]
        actionsWidth: [80, 0, 170][page.tab]
        actions: page.tab === 1 ? null : rowActions
        columns: [[
                {
                    "key": "name",
                    "title": "Package",
                    "strong": true
                },
                {
                    "key": "version",
                    "title": "Version",
                    "mono": true
                },
                {
                    "key": "held",
                    "title": "",
                    "width": 90,
                    "kind": "pill",
                    "label": r => page.held.includes(r.name) ? "Held" : "",
                    "tone": r => "warn"
                }
            ], [
                {
                    "key": "name",
                    "title": "Package",
                    "strong": true
                },
                {
                    "key": "summary",
                    "title": "Installed",
                    "mono": true
                },
                {
                    "key": "version",
                    "title": "Available",
                    "mono": true
                }
            ], [
                {
                    "key": "name",
                    "title": "Package",
                    "width": 240,
                    "strong": true
                },
                {
                    "key": "summary",
                    "title": "Description"
                }
            ]][page.tab]
    }
    Component {
        id: rowActions
        RowLayout {
            spacing: 6
            layoutDirection: Qt.RightToLeft
            readonly property bool present: page.names.includes(row.name)
            Btn {
                visible: page.tab === 2 && !parent.present
                compact: true
                text: "Install"
                enabled: page.app.ready && !plan.loading
                onClicked: page.change("install", row.name)
            }
            Text {
                textFormat: Text.PlainText
                visible: page.tab === 2 && parent.present
                text: "Installed"
                color: Theme.muted
                font.pixelSize: 12
                horizontalAlignment: Text.AlignHCenter
                Layout.preferredWidth: 62
            }
            Btn {
                compact: true
                kind: "ghost"
                text: "Details"
                enabled: page.app.ready
                onClicked: page.inspect(row.name)
            }
            Item {
                Layout.fillWidth: true
            }
        }
    }
    Modal {
        id: sheet
        readonly property var item: info.rows || ({})
        readonly property bool present: page.names.includes(info.name)
        readonly property bool kept: page.held.includes(info.name)
        title: info.name
        width: 540
        Text {
            textFormat: Text.PlainText
            visible: info.loading || info.error !== ""
            text: info.error || "Loading…"
            color: info.error ? Theme.danger : Theme.muted
            font.pixelSize: 13
            wrapMode: Text.Wrap
            Layout.fillWidth: true
        }
        Text {
            textFormat: Text.PlainText
            visible: !!sheet.item.summary
            text: sheet.item.summary || ""
            color: Theme.text
            font.pixelSize: 14
            wrapMode: Text.Wrap
            Layout.fillWidth: true
        }
        Flickable {
            visible: !!sheet.item.description
            clip: true
            contentHeight: about.implicitHeight
            boundsBehavior: Flickable.StopAtBounds
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(150, about.implicitHeight)
            Text {
                textFormat: Text.PlainText
                id: about
                width: parent.width
                text: sheet.item.description || ""
                color: Theme.muted
                font.pixelSize: 13
                lineHeight: 1.3
                wrapMode: Text.Wrap
            }
        }
        GridLayout {
            visible: !!sheet.item.name
            columns: 2
            columnSpacing: 18
            rowSpacing: 7
            Layout.fillWidth: true
            Layout.topMargin: 4
            Repeater {
                model: [["Version", "version"], ["Installed size", "installedSize"], ["Download", "download"], ["Section", "section"], ["Homepage", "homepage"]]
                delegate: Text {
                    required property var modelData
                    visible: !!sheet.item[modelData[1]]
                    text: modelData[0]
                    color: Theme.muted
                    font.pixelSize: 12
                    Layout.row: index
                    Layout.column: 0
                    required property int index
                }
            }
            Repeater {
                model: ["version", "installedSize", "download", "section", "homepage"]
                delegate: Text {
                    required property string modelData
                    required property int index
                    visible: !!sheet.item[modelData]
                    text: sheet.item[modelData] || ""
                    color: Theme.soft
                    font.pixelSize: 12
                    font.family: index === 0 ? Theme.mono : Application.font.family
                    elide: Text.ElideRight
                    Layout.row: index
                    Layout.column: 1
                    Layout.fillWidth: true
                }
            }
        }
        Text {
            textFormat: Text.PlainText
            visible: sheet.kept
            text: "Held at this version. Updates skip it until you release it."
            color: Theme.warn
            font.pixelSize: 12
            wrapMode: Text.Wrap
            Layout.fillWidth: true
        }
        footer: [
            Btn {
                text: "Close"
                onClicked: sheet.close()
            },
            Btn {
                visible: !!sheet.item.name
                kind: sheet.present ? "danger" : "primary"
                text: sheet.present ? "Remove" : "Install"
                enabled: page.app.ready
                onClicked: {
                    sheet.close();
                    page.change(sheet.present ? "remove" : "install", info.name);
                }
            },
            Btn {
                visible: sheet.present
                kind: "ghost"
                text: sheet.kept ? "Release hold" : "Hold version"
                enabled: page.app.ready
                onClicked: {
                    sheet.close();
                    if (sheet.kept)
                        page.app.run("unhold", info.name, "Releasing " + info.name, info.name + " will update again");
                    else
                        page.app.run("hold", info.name, "Holding " + info.name, info.name + " held at its current version");
                }
            }
        ]
    }
}
