import QtQuick
import QtQuick.Window

Window {
    id: root
    readonly property real availableWidth: Screen.desktopAvailableWidth > 0 ? Screen.desktopAvailableWidth : 1280
    readonly property real availableHeight: Screen.desktopAvailableHeight > 0 ? Screen.desktopAvailableHeight : 860
    width: Math.min(1280, availableWidth)
    height: Math.min(860, availableHeight)
    minimumWidth: Math.min(960, availableWidth)
    minimumHeight: Math.min(620, availableHeight)
    visible: false
    title: "SyncClipboard"
    color: theme.bg

    readonly property bool compactMode: width < 1280
    readonly property bool singleColumn: width < 1280
    property bool sidebarCollapsed: false
    property string activePage: "overview"
    property bool doctorOpen: false
    property bool pairOpen: false
    property bool commandOpen: false
    readonly property int commandResultCount: commandPalette.results.length
    property string toastText: ""
    property var appBackend: syncBackend
    property string pageTitle: {
        if (activePage === "sync") return "同步设置"
        if (activePage === "devices") return "设备"
        if (activePage === "timeline") return "时间线"
        if (activePage === "logs") return "运行日志"
        if (activePage === "downloads") return "下载记录"
        if (activePage === "settings") return "设置"
        return "总览"
    }

    Theme { id: theme; dark: root.appBackend ? root.appBackend.dark : false }

    Row {
        anchors.fill: parent
        Sidebar {
            id: sidebar
            width: root.sidebarCollapsed ? 64 : 236
            height: parent.height
            theme: theme
            backend: root.appBackend
            activePage: root.activePage
            appearanceMode: root.appBackend ? root.appBackend.appearanceMode : "System"
            collapsed: root.sidebarCollapsed
            compact: root.compactMode
            onNavigate: function (key) { root.activePage = key }
            onOpenDoctor: { root.doctorOpen = true; root.appBackend.run_doctor() }
            onOpenPairing: root.pairOpen = true
            onThemeRequested: function (mode) { root.appBackend.preview_appearance(mode) }
            onToggleRequested: root.sidebarCollapsed = !root.sidebarCollapsed
        }
        Item {
            width: parent.width - sidebar.width
            height: parent.height

            TopBar {
                id: topbar
                width: parent.width
                height: 78
                theme: theme
                backend: root.appBackend
                pageTitle: root.pageTitle
                onOpenPairing: root.pairOpen = true
                onOpenPalette: root.openCommandPalette()
            }

            Item {
                y: 78
                width: parent.width
                height: parent.height - 78
                clip: true

                OverviewPage {
                    anchors.fill: parent
                    theme: theme
                    backend: root.appBackend
                    singleColumn: root.singleColumn
                    visible: root.activePage === "overview"
                    onOpenDoctor: { root.doctorOpen = true; root.appBackend.run_doctor() }
                    onOpenPairing: root.pairOpen = true
                    onNavigate: function (key) { root.activePage = key }
                }
                SyncPage {
                    anchors.fill: parent
                    theme: theme
                    backend: root.appBackend
                    singleColumn: root.singleColumn
                    visible: root.activePage === "sync"
                }
                DevicesPage {
                    anchors.fill: parent
                    theme: theme
                    backend: root.appBackend
                    visible: root.activePage === "devices"
                }
                TimelinePage {
                    anchors.fill: parent
                    theme: theme
                    backend: root.appBackend
                    visible: root.activePage === "timeline"
                }
                LogsPage {
                    anchors.fill: parent
                    theme: theme
                    backend: root.appBackend
                    visible: root.activePage === "logs"
                }
                DownloadsPage {
                    anchors.fill: parent
                    theme: theme
                    backend: root.appBackend
                    visible: root.activePage === "downloads"
                }
                SettingsPage {
                    anchors.fill: parent
                    theme: theme
                    backend: root.appBackend
                    singleColumn: root.singleColumn
                    visible: root.activePage === "settings"
                }
            }
        }
    }

    DoctorOverlay {
        anchors.fill: parent
        theme: theme
        backend: root.appBackend
        open: root.doctorOpen
        onCloseRequested: root.doctorOpen = false
    }
    PairingOverlay {
        anchors.fill: parent
        theme: theme
        backend: root.appBackend
        open: root.pairOpen
        onOpenChanged: {
            if (open && backend) backend.refresh_pairing()
        }
        onCloseRequested: root.pairOpen = false
    }
    CommandPalette {
        id: commandPalette
        anchors.fill: parent
        theme: theme
        backend: root.appBackend
        open: root.commandOpen
        onCloseRequested: root.commandOpen = false
        onNavigate: function (key) { root.activePage = key }
        onOpenDoctor: { root.doctorOpen = true; root.appBackend.run_doctor() }
        onOpenPairing: root.pairOpen = true
    }

    Rectangle {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 26
        visible: root.toastText.length > 0
        width: toastLabel.implicitWidth + 36
        height: 40
        radius: 12
        color: theme.dark ? "#e61a2538" : "#f20f1b2d"
        border.width: 1
        border.color: theme.border
        z: 80
        Text {
            id: toastLabel
            anchors.centerIn: parent
            text: root.toastText
            color: "#ffffff"
            font.pixelSize: 12
            font.family: theme.fontFamily
        }
    }

    Timer {
        id: toastTimer
        interval: 2200
        onTriggered: root.toastText = ""
    }

    function showToast(text) {
        root.toastText = text
        toastTimer.restart()
    }

    function openCommandPalette() {
        root.commandOpen = true
    }

    function setCommandQuery(text) {
        commandPalette.queryText = String(text)
    }

    function runCommandAt(index) {
        if (index < 0 || index >= commandPalette.results.length) return
        commandPalette.activate(commandPalette.results[index])
    }

    Shortcut {
        sequence: "Ctrl+K"
        context: Qt.WindowShortcut
        onActivated: root.openCommandPalette()
    }

    Connections {
        target: root.appBackend
        function onToast(message) {
            root.showToast(message)
        }
    }
}
