import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Sortable, filterable rows. Falls back to the server's own text when a
// reply could not be read as a table.
Rectangle {
    id: table
    // {key, title, width (0 shares the rest), right, mono, kind: "pill" | "bar",
    //  tone: function(row), label: function(row), sort: key to sort by}
    property var columns: []
    property var rows: null
    property string raw: ""
    property string error: ""
    property bool loading: false
    property string filter: ""
    property var filterKeys: []
    property string sortKey: ""
    property bool descending: false
    property Component actions: null
    property int actionsWidth: 0
    property string emptyTitle: "Nothing here yet"
    property string emptyText: ""
    property int rowHeight: 40
    readonly property int pad: 16
    readonly property real shared: {
        let fixed = 0, flexible = 0;
        for (const c of columns) {
            if (c.width)
                fixed += c.width;
            else
                flexible++;
        }
        return flexible ? Math.max(80, (width - 2 * pad - fixed - actionsWidth) / flexible) : 0;
    }
    readonly property var shown: {
        if (!rows)
            return [];
        let out = rows;
        const needle = filter.trim().toLowerCase();
        if (needle && filterKeys.length)
            out = out.filter(r => filterKeys.some(k => String(r[k]).toLowerCase().includes(needle)));
        if (sortKey) {
            const key = sortKey, flip = descending ? -1 : 1;
            out = out.slice().sort((a, b) => {
                const x = a[key], y = b[key];
                if (typeof x === "number" && typeof y === "number")
                    return (x - y) * flip;
                return String(x).localeCompare(String(y), undefined, {
                    "numeric": true
                }) * flip;
            });
        }
        return out;
    }
    color: Theme.card
    radius: Theme.radius
    border.width: 1
    border.color: Theme.line
    clip: true

    Rectangle {
        id: header
        visible: table.rows !== null
        x: 1
        y: 1
        width: parent.width - 2
        height: 36
        radius: Theme.radius
        color: Theme.card
        Row {
            anchors.fill: parent
            anchors.leftMargin: table.pad
            anchors.rightMargin: table.pad
            Repeater {
                model: table.columns
                delegate: Item {
                    id: heading
                    required property var modelData
                    readonly property string key: modelData.sort || modelData.key
                    width: modelData.width || table.shared
                    height: parent.height
                    Text {
                        textFormat: Text.PlainText
                        anchors.fill: parent
                        anchors.rightMargin: 22
                        text: heading.modelData.title + (table.sortKey === heading.key ? (table.descending ? "  ↓" : "  ↑") : "")
                        color: table.sortKey === heading.key ? Theme.soft : Theme.muted
                        font.pixelSize: 11
                        font.weight: Font.DemiBold
                        font.letterSpacing: 0.6
                        font.capitalization: Font.AllUppercase
                        verticalAlignment: Text.AlignVCenter
                        horizontalAlignment: heading.modelData.right ? Text.AlignRight : Text.AlignLeft
                        elide: Text.ElideRight
                    }
                    HoverHandler {
                        cursorShape: Qt.PointingHandCursor
                    }
                    TapHandler {
                        onTapped: {
                            if (table.sortKey === heading.key)
                                table.descending = !table.descending;
                            else {
                                table.sortKey = heading.key;
                                table.descending = typeof (table.rows[0] || {})[heading.key] === "number";
                            }
                        }
                    }
                }
            }
        }
        Rectangle {
            anchors.bottom: parent.bottom
            width: parent.width
            height: 1
            color: Theme.line
        }
    }
    ListView {
        id: list
        visible: table.rows !== null
        anchors.fill: parent
        anchors.topMargin: 37
        anchors.margins: 1
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        model: table.shown
        ScrollBar.vertical: ScrollBar {}
        delegate: Rectangle {
            id: line
            required property var modelData
            required property int index
            width: list.width
            height: table.rowHeight
            color: over.hovered ? Theme.raised : "transparent"
            HoverHandler {
                id: over
            }
            Rectangle {
                visible: line.index > 0
                x: table.pad
                width: parent.width - 2 * table.pad
                height: 1
                color: Theme.line
                opacity: 0.55
            }
            Row {
                anchors.fill: parent
                anchors.leftMargin: table.pad
                anchors.rightMargin: table.pad
                Repeater {
                    model: table.columns
                    delegate: Item {
                        id: cell
                        required property var modelData
                        readonly property var value: line.modelData[modelData.key]
                        width: modelData.width || table.shared
                        height: parent.height
                        Text {
                            textFormat: Text.PlainText
                            visible: !cell.modelData.kind
                            anchors.fill: parent
                            anchors.rightMargin: 22
                            text: cell.modelData.label ? cell.modelData.label(line.modelData) : cell.value === undefined || cell.value === null ? "" : String(cell.value)
                            color: cell.modelData.strong ? Theme.text : Theme.soft
                            font.pixelSize: cell.modelData.mono ? 12 : 13
                            font.family: cell.modelData.mono ? Theme.mono : Application.font.family
                            font.weight: cell.modelData.strong ? Font.Medium : Font.Normal
                            verticalAlignment: Text.AlignVCenter
                            horizontalAlignment: cell.modelData.right ? Text.AlignRight : Text.AlignLeft
                            elide: Text.ElideRight
                        }
                        Loader {
                            active: cell.modelData.kind === "pill"
                            anchors.verticalCenter: parent.verticalCenter
                            sourceComponent: Pill {
                                visible: text !== ""
                                text: cell.modelData.label ? cell.modelData.label(line.modelData) : String(cell.value || "")
                                tone: cell.modelData.tone ? cell.modelData.tone(line.modelData) : "idle"
                            }
                        }
                        Loader {
                            active: cell.modelData.kind === "bar"
                            anchors.fill: parent
                            anchors.rightMargin: 16
                            sourceComponent: RowLayout {
                                spacing: 10
                                Meter {
                                    value: Number(cell.value) || 0
                                    Layout.fillWidth: true
                                }
                                Text {
                                    textFormat: Text.PlainText
                                    text: (Number(cell.value) || 0) + "%"
                                    color: Theme.soft
                                    font.pixelSize: 12
                                    horizontalAlignment: Text.AlignRight
                                    Layout.preferredWidth: 34
                                }
                            }
                        }
                    }
                }
                Loader {
                    property var row: line.modelData
                    width: table.actionsWidth
                    height: parent.height
                    sourceComponent: table.actions
                }
            }
        }
    }
    Raw {
        visible: table.rows === null && table.raw !== "" && table.error === ""
        anchors.fill: parent
        border.width: 0
        text: visible ? table.raw : ""
    }
    Notice {
        anchors.fill: parent
        anchors.topMargin: 36
        visible: title !== ""
        bad: table.error !== ""
        title: {
            if (table.error)
                return "Could not load this";
            if (table.rows === null)
                return table.raw === "" ? (table.loading ? "Loading…" : "") : "";
            if (table.shown.length === 0)
                return table.rows.length ? "No matches" : table.emptyTitle;
            return "";
        }
        text: table.error || (table.rows !== null && table.rows.length === 0 ? table.emptyText : "")
    }
}
