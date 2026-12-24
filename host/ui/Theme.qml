pragma Singleton
import QtQuick

QtObject {
    readonly property color bg: "#12131e"
    readonly property color side: "#191925"
    readonly property color card: "#21222f"
    readonly property color raised: "#302d3a"
    readonly property color hover: "#403648"
    readonly property color line: "#56483c"
    readonly property color text: "#f9ebce"
    readonly property color soft: "#dbceb5"
    readonly property color muted: "#b7acc2"
    readonly property color faint: "#9d93aa"
    readonly property color accent: "#e8bb69"
    readonly property color accentDim: "#403326"
    readonly property color accentInk: "#221808"
    readonly property color info: "#92c7d2"
    readonly property color infoDim: "#1f3946"
    readonly property color warn: "#efac70"
    readonly property color warnDim: "#483127"
    readonly property color danger: "#ff9385"
    readonly property color dangerDim: "#49282d"
    readonly property color neutralDim: "#343142"
    readonly property int radius: 3
    readonly property string display: "DejaVu Serif"
    readonly property color emerald: "#85d3ae"
    property string mono: "monospace"

    // good | info | warn | bad | idle
    function tone(name) {
        return {
            "good": emerald,
            "info": info,
            "warn": warn,
            "bad": danger
        }[name] || muted;
    }
    function dim(name) {
        return {
            "good": accentDim,
            "info": infoDim,
            "warn": warnDim,
            "bad": dangerDim
        }[name] || neutralDim;
    }
    function serviceTone(state) {
        if (state === "running" || state === "exited")
            return "good";
        if (state === "activating" || state === "deactivating" || state === "reloading")
            return "warn";
        if (state === "failed")
            return "bad";
        return "idle";
    }
    function serviceLabel(state) {
        return state.charAt(0).toUpperCase() + state.slice(1);
    }
}
