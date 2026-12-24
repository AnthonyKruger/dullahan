import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

Card {
    id: card
    required property var power
    required property var history
    readonly property bool known: power.charge !== undefined
    readonly property bool battery: power.state === "On battery"
    readonly property color ink: !known ? Theme.muted : power.charge <= 10 ? Theme.danger : power.charge <= 20 ? Theme.warn : Theme.accent
    readonly property int span: history.length > 1 ? history[history.length - 1].time - history[0].time : 0
    spacing: 12
    objectName: "batteryCard"

    RowLayout {
        Layout.fillWidth: true
        Text {
            textFormat: Text.PlainText
            text: "Battery"
            color: Theme.text
            font.pixelSize: 14
            font.weight: Font.DemiBold
            Layout.fillWidth: true
        }
        Pill {
            objectName: "powerState"
            text: card.power.state || "Waiting"
            tone: card.battery ? "good" : text.startsWith("USB") ? "info" : "idle"
        }
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: 10
        ColumnLayout {
            spacing: 4
            RowLayout {
                spacing: 12
                Rectangle {
                    implicitWidth: 26
                    implicitHeight: 14
                    radius: 3
                    color: "transparent"
                    border.color: card.ink
                    Rectangle {
                        anchors.left: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        width: 2
                        height: 6
                        radius: 1
                        color: card.ink
                    }
                    Rectangle {
                        x: 3
                        y: 3
                        width: card.known ? 20 * card.power.charge / 100 : 0
                        height: 8
                        radius: 1
                        color: card.ink
                    }
                }
                Text {
                    textFormat: Text.PlainText
                    objectName: "batteryCharge"
                    text: card.known ? card.power.charge.toFixed(2) + "%" : "—"
                    font.pixelSize: 22
                    font.weight: Font.DemiBold
                    color: Theme.text
                }
            }
            Text {
                textFormat: Text.PlainText
                text: "Charge estimate"
                color: Theme.muted
                font.pixelSize: 12
            }
        }
        Item { Layout.fillWidth: true }
        ColumnLayout {
            spacing: 4
            Text {
                textFormat: Text.PlainText
                objectName: "batteryRuntime"
                text: card.power.runtime || "—"
                font.pixelSize: 22
                font.weight: Font.DemiBold
                color: Theme.text
            }
            Text {
                textFormat: Text.PlainText
                text: "Est. runtime  ⓘ"
                color: Theme.muted
                font.pixelSize: 12
                ToolTip.visible: hover.hovered
                ToolTip.delay: 250
                ToolTip.text: "Low confidence. Based on five minutes of discharge and assumed capacity. Unavailable on USB."
                HoverHandler { id: hover }
            }
        }
        Item { Layout.fillWidth: true }
        ColumnLayout {
            spacing: 4
            Text {
                textFormat: Text.PlainText
                objectName: "batteryTemp"
                text: card.power.temp || "—"
                font.pixelSize: 22
                font.weight: Font.DemiBold
                color: Theme.text
            }
            Text {
                textFormat: Text.PlainText
                text: "Temperature"
                color: Theme.muted
                font.pixelSize: 12
            }
        }
    }
    ColumnLayout {
        Layout.fillWidth: true
        Layout.fillHeight: true
        spacing: 6
        RowLayout {
            Layout.fillWidth: true
            Text {
                textFormat: Text.PlainText
                text: "Charge history"
                font.pixelSize: 12
                color: Theme.muted
                Layout.fillWidth: true
            }
            Text {
                textFormat: Text.PlainText
                visible: card.span > 0
                text: card.span < 60 ? "Last " + card.span + "s" : "Last " + Math.floor(card.span / 60) + "m " + card.span % 60 + "s"
                font.pixelSize: 12
                color: Theme.muted
            }
        }
        RowLayout {
            Layout.fillHeight: true
            Layout.fillWidth: true
            spacing: 8
            Canvas {
                id: chart
                objectName: "batteryGraph"
                Layout.fillHeight: true
                Layout.fillWidth: true
                property var points: card.history
                readonly property real low: points.length ? Math.min(...points.map(p => p.charge)) : 0
                readonly property real high: points.length ? Math.max(...points.map(p => p.charge)) : 0
                readonly property real range: Math.min(100, Math.max(0.1, high - low + 0.04))
                readonly property real floorValue: Math.max(0, Math.min(100 - range, Math.floor((high + low - range) * 50) / 100))
                onPointsChanged: requestPaint()
                onWidthChanged: requestPaint()
                onHeightChanged: requestPaint()
                onPaint: {
                    const ctx = getContext("2d");
                    ctx.reset();
                    const w = width - 4, h = height - 6;
                    ctx.strokeStyle = Theme.line;
                    for (let n = 0; n < 3; n++) {
                        const y = Math.round(3 + h * n / 2) + 0.5;
                        ctx.beginPath();
                        ctx.moveTo(0, y);
                        ctx.lineTo(width, y);
                        ctx.stroke();
                    }
                    if (points.length < 2 || !card.span)
                        return;
                    ctx.beginPath();
                    let y = 0;
                    for (let j = 0; j < points.length; j++) {
                        const x = 1 + w * (points[j].time - points[0].time) / card.span;
                        y = 3 + h * (1 - (points[j].charge - floorValue) / range);
                        if (j === 0)
                            ctx.moveTo(x, y);
                        else
                            ctx.lineTo(x, y);
                    }
                    ctx.strokeStyle = Theme.info;
                    ctx.lineWidth = 2;
                    ctx.lineJoin = "round";
                    ctx.stroke();
                    ctx.lineTo(1 + w, height);
                    ctx.lineTo(1, height);
                    ctx.closePath();
                    ctx.fillStyle = Qt.alpha(Theme.info, 0.12);
                    ctx.fill();
                    ctx.beginPath();
                    ctx.arc(1 + w, y, 3, 0, 2 * Math.PI);
                    ctx.fillStyle = Theme.info;
                    ctx.fill();
                }
                Text {
                    textFormat: Text.PlainText
                    anchors.centerIn: parent
                    visible: chart.points.length < 2
                    text: card.known ? "Collecting samples…" : "Waiting for battery readings"
                    color: Theme.muted
                    font.pixelSize: 12
                }
            }
            ColumnLayout {
                visible: card.span > 0
                Layout.fillHeight: true
                Text {
                    textFormat: Text.PlainText
                    text: (chart.floorValue + chart.range).toFixed(2) + "%"
                    color: Theme.muted
                    font.pixelSize: 11
                }
                Item { Layout.fillHeight: true }
                Text {
                    textFormat: Text.PlainText
                    text: chart.floorValue.toFixed(2) + "%"
                    color: Theme.muted
                    font.pixelSize: 11
                }
            }
        }
    }
}
