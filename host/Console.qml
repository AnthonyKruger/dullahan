import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "ui"

ApplicationWindow {
    id: app
    visible: true
    width: 1180
    height: 780
    minimumWidth: 980
    minimumHeight: 640
    color: Theme.bg
    title: (profiles.length ? profiles[host].name + " — " : "") + "Dullahan Head"
    palette.windowText: Theme.text
    palette.text: Theme.text
    palette.base: Theme.bg
    palette.window: Theme.bg
    palette.button: Theme.raised
    palette.buttonText: Theme.text
    palette.highlight: Theme.accentDim
    palette.highlightedText: Theme.text
    palette.placeholderText: Theme.faint
    palette.mid: Theme.faint
    palette.dark: Theme.faint
    font.pixelSize: 13

    readonly property var nav: [
        {
            "group": "Monitor",
            "items": [["overview", "Overview"], ["processes", "Processes"], ["storage", "Storage"], ["network", "Network"]]
        },
        {
            "group": "Manage",
            "items": [["services", "Services"], ["packages", "Packages"], ["users", "Users & groups"], ["firewall", "Firewall"]]
        },
        {
            "group": "Access",
            "items": [["access", "Terminal & files"], ["maintenance", "Updates & backup"], ["activity", "Activity"]]
        }
    ]
    readonly property var lengthy: ({
            "install": true,
            "remove": true,
            "upgrade": true,
            "update": true,
            "repair": true,
            "configure": true
        })
    property int host: 0
    property string page: "overview"
    // unknown until the first answer arrives
    property bool tried: false
    property bool online: false
    property string problem: ""
    property var stats: null
    property var services: []
    property var history: []
    property var power: null
    property var chargeHistory: []
    // the change in progress: {label, action, done}
    property var job: null
    property int elapsed: 0
    // a lookup worth showing, such as an APT simulation
    property string working: ""
    property var toast: null
    // pages reload once a lost server answers again
    property bool dropped: false
    readonly property bool usable: profiles.length > 0 && profiles[host].error === ""
    readonly property bool ready: usable && online && job === null

    // a change finished on the server; pages reload what it touched
    signal changed(string action, bool ok)

    function ask(action, name, tag) {
        head.ask(host, action, name || "", tag);
    }
    function run(action, name, label, done) {
        if (job)
            return;
        job = {
            "label": label,
            "action": action,
            "done": done || ""
        };
        elapsed = 0;
        toast = null;
        head.ask(host, action, name || "", "job");
    }
    // {title, body, detail, accept, danger, then}
    function confirm(options) {
        confirmer.options = options;
        confirmer.open();
    }
    function notify(text, bad, detail) {
        toast = {
            "text": text,
            "bad": !!bad,
            "detail": detail || ""
        };
        if (bad)
            toastTimer.stop();
        else
            toastTimer.restart();
    }
    function show(title, text) {
        viewer.title = title;
        viewerText.text = text;
        viewer.open();
    }
    function go(name) {
        page = name;
        view.setSource("ui/" + name.charAt(0).toUpperCase() + name.slice(1) + "Page.qml", {
            "app": app
        });
    }
    function connect(index) {
        host = index;
        tried = false;
        online = false;
        problem = "";
        stats = null;
        services = [];
        history = [];
        power = null;
        chargeHistory = [];
        batteryMonitor.select(index);
        job = null;
        dropped = false;
        working = "";
        toast = null;
        view.source = "";
        go("overview");
        if (usable) {
            ask("dashboard", "", "poll");
            warmup.restart();
        }
    }
    function maintain(action, label, data) {
        if (app.job || !app.usable) return;
        app.job = {"label": label, "action": action};
        app.elapsed = 0;
        head.maintain(app.host, action, JSON.stringify(data));
    }
    function clock(seconds) {
        return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
    }

    Component.onCompleted: {
        Theme.mono = monoFamily;
        connect(0);
    }
    Connections {
        target: batteryMonitor
        function onUpdated(sample) {
            app.power = sample;
            if (sample.charge === undefined) {
                app.chargeHistory = [];
                return;
            }
            const records = app.chargeHistory;
            const previous = records[records.length - 1];
            // Never join a trace across a restart or a missing interval.
            if (!previous || sample.time < previous.time || sample.time - previous.time > 15)
                app.chargeHistory = [sample];
            else if (sample.time > previous.time)
                app.chargeHistory = records.filter(p => sample.time - p.time <= 1800).concat([sample]);
        }
    }
    Connections {
        target: head
        function onMaintenanceDone(index, action, ok, message) {
            if (index !== app.host || !app.job || app.job.action !== action)
                return;
            app.job = null;
            app.show(ok ? "Operation complete" : "Operation stopped", message);
            app.changed(action, ok);
        }
        function onReply(index, tag, action, payload) {
            if (index !== app.host)
                return;
            app.tried = true;
            app.online = !payload.offline;
            if (payload.offline) {
                app.problem = payload.error;
                app.history = [];
                app.dropped = true;
            } else {
                if (payload.services != null)
                    app.services = payload.services;
                if (app.dropped && tag === "poll") {
                    app.dropped = false;
                    app.go(app.page);
                }
            }
            if (tag === "poll" && payload.ok) {
                app.stats = payload.stats;
                if (payload.stats.cpu !== null)
                    app.history = app.history.slice(-59).concat([payload.stats.cpu]);
            }
            if (tag !== "job" || !app.job)
                return;
            const job = app.job;
            app.job = null;
            if (payload.ok)
                app.notify(job.done || job.label + " finished", false, app.lengthy[action] ? payload.text : "");
            else
                app.notify(payload.error, true, payload.text);
            warmup.restart();
            app.changed(action, payload.ok);
        }
    }
    Timer {
        interval: app.online && app.page !== "overview" ? 15000 : 5000
        running: app.visible && app.usable
        repeat: true
        onTriggered: app.ask("dashboard", "", "poll")
    }
    Timer {
        // a second sample gives the first CPU reading
        id: warmup
        interval: 1200
        onTriggered: app.ask("dashboard", "", "poll")
    }
    Timer {
        interval: 1000
        running: app.job !== null
        repeat: true
        onTriggered: app.elapsed++
    }
    Timer {
        id: toastTimer
        interval: 6000
        onTriggered: app.toast = null
    }

    RowLayout {
        anchors.fill: parent
        spacing: 0
        Rectangle {
            color: Theme.side
            Layout.fillHeight: true
            Layout.preferredWidth: 228
            Rectangle {
                anchors.right: parent.right
                width: 1
                height: parent.height
                color: Theme.line
            }
            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 14
                anchors.topMargin: 22
                spacing: 2
                RowLayout {
                    Layout.leftMargin: 3
                    Layout.bottomMargin: 14
                    spacing: 10
                    Crest {}
                    Column {
                        spacing: 3
                        Text {
                            textFormat: Text.PlainText
                            text: "DULLAHAN"
                            font.family: Theme.display
                            font.pixelSize: 17
                            font.bold: true
                            font.letterSpacing: 1.2
                            color: Theme.accent
                        }
                        Text {
                            textFormat: Text.PlainText
                            text: "HEAD CONSOLE"
                            font.pixelSize: 10
                            font.letterSpacing: 2.1
                            color: Theme.soft
                        }
                    }
                }
                ListView {
                    id: bodies
                    Layout.fillWidth: true
                    Layout.preferredHeight: Math.min(count, app.height < 730 ? 1 : 2) * 54
                    currentIndex: app.host
                    clip: true
                    spacing: 4
                    ScrollBar.vertical: ScrollBar { policy: bodies.count > 1 ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff }
                    model: profiles
                    delegate: Rectangle {
                        id: server
                        required property int index
                        required property var modelData
                        readonly property bool current: app.host === index
                        width: bodies.width
                        height: 50
                        radius: 3
                        color: current ? Theme.raised : pick.hovered ? Theme.card : "transparent"
                        border.width: current ? 1 : 0
                        border.color: Theme.line
                        Rectangle {
                            id: lamp
                            x: 12
                            anchors.verticalCenter: parent.verticalCenter
                            width: 8
                            height: 8
                            radius: 4
                            color: server.modelData.error ? Theme.danger : !server.current || !app.tried ? Theme.faint : app.online ? Theme.accent : Theme.danger
                        }
                        Column {
                            anchors.left: lamp.right
                            anchors.leftMargin: 10
                            anchors.right: parent.right
                            anchors.rightMargin: 8
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 2
                            Text {
                                textFormat: Text.PlainText
                                width: parent.width
                                text: server.modelData.name
                                color: Theme.text
                                font.pixelSize: 13
                                font.weight: Font.DemiBold
                                elide: Text.ElideRight
                            }
                            Text {
                                textFormat: Text.PlainText
                                width: parent.width
                                text: server.modelData.error ? "Profile unreadable" : !server.current ? server.modelData.address : !app.tried ? "Connecting…" : app.online ? (app.stats?.address || server.modelData.address) : "Offline"
                                color: Theme.muted
                                font.pixelSize: 12
                                elide: Text.ElideRight
                            }
                        }
                        HoverHandler {
                            id: pick
                            cursorShape: server.current ? Qt.ArrowCursor : Qt.PointingHandCursor
                        }
                        TapHandler {
                            enabled: !server.current && app.job === null
                            onTapped: app.connect(server.index)
                        }
                    }
                }
                Item {
                    Layout.preferredHeight: 10
                }
                Repeater {
                    model: app.nav
                    delegate: ColumnLayout {
                        id: group
                        required property var modelData
                        spacing: 2
                        Layout.fillWidth: true
                        Text {
                            textFormat: Text.PlainText
                            text: group.modelData.group
                            color: Theme.faint
                            font.pixelSize: 11
                            font.weight: Font.DemiBold
                            font.letterSpacing: 0.8
                            font.capitalization: Font.AllUppercase
                            font.family: Theme.display
                            Layout.leftMargin: 10
                            Layout.topMargin: 12
                            Layout.bottomMargin: 4
                        }
                        Repeater {
                            model: group.modelData.items
                            delegate: Rectangle {
                                id: entry
                                required property var modelData
                                readonly property bool current: app.page === modelData[0]
                                Layout.fillWidth: true
                                Layout.preferredHeight: 32
                                radius: 2
                                border.color: current ? "#896236" : "transparent"
                                color: current ? Theme.accentDim : over.hovered ? Theme.card : "transparent"
                                Text {
                                    textFormat: Text.PlainText
                                    anchors.verticalCenter: parent.verticalCenter
                                    x: 10
                                    text: entry.modelData[1]
                                    color: entry.current ? Theme.accent : Theme.soft
                                    font.pixelSize: 13
                                    font.weight: entry.current ? Font.DemiBold : Font.Normal
                                }
                                Text {
                                    textFormat: Text.PlainText
                                    visible: entry.modelData[0] === "services" && app.services.length > 0
                                    anchors.verticalCenter: parent.verticalCenter
                                    anchors.right: parent.right
                                    anchors.rightMargin: 10
                                    text: app.services.filter(s => s.state === "running").length + "/" + app.services.length
                                    color: Theme.muted
                                    font.pixelSize: 12
                                }
                                HoverHandler {
                                    id: over
                                    cursorShape: Qt.PointingHandCursor
                                }
                                TapHandler {
                                    onTapped: if (!entry.current)
                                        app.go(entry.modelData[0])
                                }
                            }
                        }
                    }
                }
                Item {
                    Layout.fillHeight: true
                    Layout.fillWidth: true
                    Horizon {
                        visible: parent.height > 120
                        height: 124
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.bottom: parent.bottom
                        anchors.bottomMargin: -14
                        anchors.leftMargin: -14
                        anchors.rightMargin: -13
                    }
                }
            }
        }
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 0
            Rectangle {
                visible: app.usable && app.tried && !app.online
                color: Theme.dangerDim
                Layout.fillWidth: true
                Layout.preferredHeight: 40
                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 28
                    anchors.rightMargin: 28
                    spacing: 10
                    Text {
                        textFormat: Text.PlainText
                        text: "Offline"
                        color: Theme.danger
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                    }
                    Text {
                        textFormat: Text.PlainText
                        text: app.problem + "  Retrying every 5 seconds."
                        color: Theme.soft
                        font.pixelSize: 13
                        elide: Text.ElideRight
                        Layout.fillWidth: true
                    }
                }
            }
            Item {
                Layout.fillWidth: true
                Layout.fillHeight: true
                Loader {
                    id: view
                    anchors.fill: parent
                    anchors.margins: 28
                    anchors.topMargin: 24
                    visible: app.usable
                }
                Notice {
                    anchors.fill: parent
                    visible: !app.usable
                    bad: profiles.length > 0
                    title: profiles.length ? "This profile could not be opened" : "No server paired yet"
                    text: profiles.length ? profiles[app.host].error + ". A profile must be a private directory owned by you." : "1. Try dullahan-console --demo without a phone.\n2. For RH3 development only, verify backups and follow the paired USB guide. Setup erases Android data.\n3. Install the signed Body manager, start Debian and reopen the Head."
                }
                Rectangle {
                    // the change in progress
                    visible: app.job !== null || app.working !== ""
                    anchors.bottom: parent.bottom
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.bottomMargin: 22
                    width: progress.implicitWidth + 34
                    height: 42
                    radius: 8
                    color: Theme.raised
                    border.width: 1
                    border.color: Qt.alpha(Theme.accent, 0.5)
                    RowLayout {
                        id: progress
                        anchors.centerIn: parent
                        spacing: 10
                        Spinner {}
                        Text {
                            textFormat: Text.PlainText
                            text: (app.job ? app.job.label : app.working) + "…"
                            color: Theme.text
                            font.pixelSize: 13
                            font.weight: Font.Medium
                        }
                        Text {
                            textFormat: Text.PlainText
                            visible: app.job !== null && app.elapsed >= 3
                            text: app.clock(app.elapsed)
                            color: Theme.muted
                            font.pixelSize: 12
                            font.family: Theme.mono
                        }
                        Text {
                            textFormat: Text.PlainText
                            visible: app.job !== null && app.elapsed >= 8
                            text: "Other changes wait until this finishes."
                            color: Theme.muted
                            font.pixelSize: 13
                        }
                    }
                }
                Rectangle {
                    id: toaster
                    visible: app.toast !== null && app.job === null && app.working === ""
                    anchors.bottom: parent.bottom
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.bottomMargin: 22
                    width: Math.min(parent.width - 56, note.implicitWidth + 30)
                    height: Math.max(42, note.implicitHeight + 20)
                    radius: 8
                    color: Theme.raised
                    border.width: 1
                    border.color: app.toast && app.toast.bad ? Qt.alpha(Theme.danger, 0.6) : Theme.line
                    RowLayout {
                        id: note
                        anchors.fill: parent
                        anchors.leftMargin: 15
                        anchors.rightMargin: 8
                        spacing: 10
                        Rectangle {
                            width: 8
                            height: 8
                            radius: 4
                            color: app.toast && app.toast.bad ? Theme.danger : Theme.accent
                        }
                        Text {
                            textFormat: Text.PlainText
                            text: app.toast ? app.toast.text : ""
                            color: Theme.text
                            font.pixelSize: 13
                            wrapMode: Text.Wrap
                            maximumLineCount: 3
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                            Layout.maximumWidth: 560
                        }
                        Btn {
                            visible: !!app.toast && app.toast.detail !== ""
                            kind: "ghost"
                            compact: true
                            text: "View output"
                            onClicked: app.show(app.toast.text, app.toast.detail)
                        }
                        Btn {
                            kind: "ghost"
                            compact: true
                            text: "Dismiss"
                            onClicked: app.toast = null
                        }
                    }
                }
            }
        }
    }

    Modal {
        id: confirmer
        property var options: ({})
        title: options.title || ""
        Text {
            textFormat: Text.PlainText
            visible: text !== ""
            text: confirmer.options.body || ""
            color: Theme.soft
            font.pixelSize: 13
            lineHeight: 1.3
            wrapMode: Text.Wrap
            Layout.fillWidth: true
        }
        Rectangle {
            visible: !!confirmer.options.warning
            color: Theme.dangerDim
            radius: 6
            Layout.fillWidth: true
            Layout.preferredHeight: caution.implicitHeight + 20
            Text {
                textFormat: Text.PlainText
                id: caution
                anchors.fill: parent
                anchors.margins: 10
                text: confirmer.options.warning || ""
                color: Theme.danger
                font.pixelSize: 13
                wrapMode: Text.Wrap
            }
        }
        Raw {
            visible: !!confirmer.options.detail
            text: confirmer.options.detail || ""
            Layout.fillWidth: true
            Layout.preferredHeight: 150
        }
        footer: [
            Btn {
                kind: confirmer.options.danger ? "danger" : "primary"
                text: confirmer.options.accept || "Confirm"
                onClicked: {
                    const then = confirmer.options.then;
                    confirmer.close();
                    if (then)
                        then();
                }
            },
            Btn {
                text: "Cancel"
                onClicked: confirmer.close()
            }
        ]
    }
    Modal {
        id: viewer
        width: Math.min(app.width - 120, 820)
        Raw {
            id: viewerText
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(app.height - 260, 460)
        }
        footer: [
            Btn {
                text: "Close"
                onClicked: viewer.close()
            },
            Btn {
                kind: "ghost"
                text: "Copy"
                onClicked: {
                    head.copy(viewerText.text);
                    text = "Copied";
                }
            }
        ]
        onAboutToShow: footer[1].text = "Copy"
    }
}
