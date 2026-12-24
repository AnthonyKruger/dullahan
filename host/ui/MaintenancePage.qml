import QtQuick
import QtQuick.Layouts

ColumnLayout {
    id: page
    required property var app
    readonly property var profile: profiles[app.host] || ({})
    readonly property bool available: !profile.demo && !app.job && app.usable
    spacing: 14
    function invoke(action, label, data, warning) {
        if (!warning) {
            app.maintain(action, label, data);
            return;
        }
        const selected = app.host;
        app.confirm({
            title: label,
            body: profile.name + "   ·   " + profile.id,
            detail: Object.values(data).join("\n"),
            warning: warning,
            accept: label,
            then: function () {
                if (selected === app.host && page.available)
                    app.maintain(action, label, data);
            }
        });
    }
    PageHeader {
        title: "Updates & backup"
        subtitle: page.profile.demo ? "Demo only. Connect a paired Body to use local files." : page.profile.name + "   ·   " + page.profile.id
        Btn {
            text: "Manager status"
            enabled: page.app.ready
            onClicked: page.invoke("manager-info", text, {})
        }
    }
    Seg {
        id: tabs
        options: ["Manager", "Back up", "Restore", "Stock images"]
    }
    Card {
        Layout.fillWidth: true
        title: ["Signed wireless update", "Save a prepared workload", "Rehearse before restoring", "Stock backup for this Body"][tabs.current]
        Text {
            textFormat: Text.PlainText
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: Theme.soft
            text: [
                "Choose the ARM64 Body .deb. Keep its detached .sig beside it. The Head verifies the release before sending it over paired SSH. Launcher changes require USB.",
                "Prepare a .tar.gz in the steward home on the Body. Enter its filename, the SHA-256 from the export and a new private local folder.",
                "Verify a local bundle or unpack its regular files into a new folder on this Head. Staging uploads a verified archive for administrator review. No live files are replaced.",
                "Register this Body’s trusted original RH3 V3.05 backup once. Later, verify all 38 files against the record on this Head. No flashing or restore is performed."
            ][tabs.current]
        }
        Field {
            id: file
            Layout.fillWidth: true
            visible: tabs.current === 0
            placeholderText: "/path/to/dullahan-body_VERSION_arm64.deb"
        }
        Field {
            id: remote
            visible: tabs.current === 1
            placeholderText: "Workload filename on Body"
            Layout.fillWidth: true
        }
        Field {
            id: digest
            visible: tabs.current === 1
            placeholderText: "Export SHA-256"
            Layout.fillWidth: true
        }
        Field {
            id: bundle
            visible: tabs.current !== 0
            placeholderText: ["", "New folder on Head", "Existing backup folder", "Extracted stock images folder"][tabs.current]
            Layout.fillWidth: true
        }
        Field {
            id: destination
            visible: tabs.current === 2
            placeholderText: "New local rehearsal folder"
            Layout.fillWidth: true
        }
        RowLayout {
            spacing: 8
            Btn {
                visible: tabs.current === 0
                kind: "primary"
                text: "Verify and update"
                enabled: page.available && page.app.ready && file.text.trim() !== ""
                onClicked: page.invoke("signed-update", text, {"package": file.text}, "The manager will restart. Keep this Head connected until confirmation. Back up your workload first.")
            }
            Btn {
                visible: tabs.current === 1
                kind: "primary"
                text: "Save backup"
                enabled: page.available && page.app.ready && remote.text !== "" && /^[0-9a-fA-F]{64}$/.test(digest.text) && bundle.text !== ""
                onClicked: page.invoke("save-backup", text, {folder: bundle.text, remote: remote.text, sha: digest.text}, "The local archive may contain private data. Use protected storage.")
            }
            Btn {
                visible: tabs.current === 3
                text: "Register original"
                enabled: page.available && bundle.text.trim() !== ""
                onClicked: page.invoke("register-stock", text, {folder: bundle.text}, "Confirm this backup came from the selected Body. The Head cannot prove its origin. The first record cannot be overwritten.")
            }
            Btn {
                visible: tabs.current >= 2
                text: "Verify files"
                kind: "primary"
                enabled: page.available && bundle.text !== ""
                onClicked: page.invoke(tabs.current === 2 ? "check-backup" : "check-stock", text, {folder: bundle.text})
            }
            Btn {
                visible: tabs.current === 2
                text: "Rehearse restore"
                enabled: page.available && bundle.text !== "" && destination.text !== ""
                onClicked: page.invoke("restore-preview", text, {folder: bundle.text, destination: destination.text}, "Creates a private copy on this Head. Review files before installing anything.")
            }
            Btn {
                visible: tabs.current === 2
                text: "Stage on Body"
                enabled: page.available && page.app.ready && bundle.text !== ""
                onClicked: page.invoke("stage-restore", text, {folder: bundle.text}, "The steward account will be able to read this archive. Verify the selected Body.")
            }
        }
    }
    Item { Layout.fillHeight: true }
}
