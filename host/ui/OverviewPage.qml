import QtQuick
import QtQuick.Layouts

ColumnLayout {
    id: page
    required property var app
    readonly property var stats: app.stats || ({})
    spacing: 14

    PageHeader {
        title: "Overview"
        subtitle: page.app.stats ? "Up " + page.stats.uptime + "  ·  Linux " + page.stats.kernel : page.app.tried && !page.app.online ? "Waiting for the server" : "Connecting…"
        Btn {
            objectName: "dashboardLink"
            visible: page.app.online && !!page.stats.dashboardUrl
            text: page.stats.dashboardUrl || ""
            onClicked: Qt.openUrlExternally(text)
        }
    }
    RowLayout {
        spacing: 12
        Layout.fillWidth: true
        Layout.fillHeight: false
        Layout.preferredHeight: 138
        Layout.maximumHeight: 138
        Repeater {
            model: [
                {
                    "title": "CPU",
                    "value": "cpuText",
                    "meter": "cpu",
                    "detail": "load"
                },
                {
                    "title": "Memory",
                    "value": "memoryText",
                    "meter": "memory",
                    "detail": "memoryDetail"
                },
                {
                    "title": "Storage",
                    "value": "diskText",
                    "meter": "disk",
                    "detail": "diskDetail"
                }
            ]
            delegate: Card {
                id: tile
                required property var modelData
                spacing: 8
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredWidth: 100
                Text {
                    textFormat: Text.PlainText
                    text: tile.modelData.title
                    color: Theme.muted
                    font.pixelSize: 12
                    font.weight: Font.Medium
                }
                Text {
                    textFormat: Text.PlainText
                    text: page.stats[tile.modelData.value] || "—"
                    color: Theme.text
                    font.pixelSize: 26
                    font.weight: Font.DemiBold
                }
                Item {
                    Layout.fillHeight: true
                }
                Meter {
                    value: page.stats[tile.modelData.meter] || 0
                    Layout.fillWidth: true
                }
                Text {
                    textFormat: Text.PlainText
                    text: (tile.modelData.title === "CPU" && page.stats.load ? "Load " : "") + (page.stats[tile.modelData.detail] || " ")
                    color: Theme.muted
                    font.pixelSize: 12
                    elide: Text.ElideRight
                    Layout.fillWidth: true
                }
            }
        }
        Card {
            spacing: 8
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.preferredWidth: 100
            Text {
                textFormat: Text.PlainText
                text: "Network"
                color: Theme.muted
                font.pixelSize: 12
                font.weight: Font.Medium
            }
            Text {
                textFormat: Text.PlainText
                text: page.stats.down ? "↓ " + page.stats.down : "—"
                color: Theme.text
                font.pixelSize: 17
                font.weight: Font.DemiBold
            }
            Text {
                textFormat: Text.PlainText
                text: page.stats.up ? "↑ " + page.stats.up : " "
                color: Theme.text
                font.pixelSize: 17
                font.weight: Font.DemiBold
            }
            Text {
                textFormat: Text.PlainText
                text: page.stats.received ? page.stats.received + " in  ·  " + page.stats.sent + " out" : " "
                color: Theme.muted
                font.pixelSize: 12
                elide: Text.ElideRight
                Layout.fillWidth: true
            }
        }
    }
    RowLayout {
        spacing: 12
        Layout.fillWidth: true
        Layout.preferredHeight: page.app.power ? 248 : 200
        Layout.maximumHeight: page.app.power ? 248 : 200
        Layout.minimumHeight: page.app.power ? 218 : 160
        Card {
            Layout.fillWidth: true
            Layout.preferredWidth: 40
            Layout.fillHeight: true
            RowLayout {
                Layout.fillWidth: true
                Text {
                    textFormat: Text.PlainText
                    text: "CPU"
                    color: Theme.text
                    font.pixelSize: 14
                    font.weight: Font.DemiBold
                    Layout.fillWidth: true
                }
                Text {
                    textFormat: Text.PlainText
                    text: "Last 5 minutes"
                    color: Theme.muted
                    font.pixelSize: 12
                }
            }
            Canvas {
                id: graph
                Layout.fillWidth: true
                Layout.fillHeight: true
                property var points: page.app.history
                onPointsChanged: requestPaint()
                onWidthChanged: requestPaint()
                onHeightChanged: requestPaint()
                onPaint: {
                    const ctx = getContext("2d");
                    ctx.reset();
                    ctx.lineWidth = 1;
                    ctx.strokeStyle = Theme.line;
                    for (let n = 0; n <= 4; n++) {
                        const y = Math.round((height - 1) * n / 4) + 0.5;
                        ctx.beginPath();
                        ctx.moveTo(0, y);
                        ctx.lineTo(width, y);
                        ctx.stroke();
                    }
                    if (points.length < 2)
                        return;
                    const step = width / 59;
                    const left = width - (points.length - 1) * step;
                    const at = v => height - 2 - v * (height - 4) / 100;
                    ctx.beginPath();
                    ctx.moveTo(left, at(points[0]));
                    for (let j = 1; j < points.length; j++)
                        ctx.lineTo(left + j * step, at(points[j]));
                    ctx.strokeStyle = Theme.accent;
                    ctx.lineWidth = 2;
                    ctx.lineJoin = "round";
                    ctx.stroke();
                    ctx.lineTo(width, height);
                    ctx.lineTo(left, height);
                    ctx.closePath();
                    ctx.fillStyle = Qt.alpha(Theme.accent, 0.12);
                    ctx.fill();
                }
                Text {
                    textFormat: Text.PlainText
                    anchors.centerIn: parent
                    visible: graph.points.length < 2
                    text: page.app.online ? "Collecting samples…" : ""
                    color: Theme.faint
                    font.pixelSize: 12
                }
            }
        }
        BatteryCard {
            visible: page.app.power !== null
            power: page.app.power || ({})
            history: page.app.chargeHistory
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.preferredWidth: 60
        }
    }
    Card {
        Layout.fillWidth: true
        Layout.fillHeight: true
        RowLayout {
            Layout.fillWidth: true
            Text {
                textFormat: Text.PlainText
                text: "Services"
                color: Theme.text
                font.pixelSize: 14
                font.weight: Font.DemiBold
                Layout.fillWidth: true
            }
            Btn {
                kind: "ghost"
                compact: true
                text: "Manage"
                onClicked: page.app.go("services")
            }
        }
        ListView {
            id: list
            visible: count > 0
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            model: page.app.services
            Layout.fillWidth: true
            Layout.fillHeight: true
            delegate: Item {
                id: line
                required property var modelData
                width: list.width
                height: 38
                Text {
                    textFormat: Text.PlainText
                    anchors.verticalCenter: parent.verticalCenter
                    text: line.modelData.name
                    color: Theme.text
                    font.pixelSize: 13
                    font.weight: Font.Medium
                }
                Pill {
                    anchors.verticalCenter: parent.verticalCenter
                    anchors.right: parent.right
                    text: Theme.serviceLabel(line.modelData.state)
                    tone: Theme.serviceTone(line.modelData.state)
                }
            }
        }
        Notice {
            visible: list.count === 0
            title: page.app.online ? "No services yet" : ""
            text: page.app.online ? "Use the admin terminal to install packages and start units with systemctl." : ""
            Layout.fillWidth: true
            Layout.fillHeight: true
        }
    }
}
