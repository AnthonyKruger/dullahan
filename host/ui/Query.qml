import QtQuick

// One question to the selected server and its latest answer.
Item {
    id: query
    required property var app
    property string action: ""
    property string name: ""
    property string tag: action
    property var rows: null
    property string text: ""
    property string error: ""
    property bool loading: false
    property bool loaded: false
    signal done(var payload)
    visible: false
    function run(value) {
        if (value !== undefined)
            name = value;
        loading = true;
        app.ask(action, name, tag);
    }
    function clear() {
        rows = null;
        text = "";
        error = "";
        loaded = false;
        loading = false;
    }
    Connections {
        target: head
        function onReply(host, tag, action, payload) {
            if (host !== query.app.host || tag !== query.tag || action !== query.action || payload.name !== query.name)
                return;
            query.loading = false;
            query.loaded = true;
            query.text = payload.text;
            query.error = payload.ok ? "" : payload.error;
            query.rows = payload.ok ? payload.rows : null;
            query.done(payload);
        }
    }
}
