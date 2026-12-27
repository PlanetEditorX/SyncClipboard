import QtQuick

Rectangle {
    id: sidebar
    property QtObject theme
    property var backend
    property string activePage: "overview"
    property string appearanceMode: "System"
    property bool collapsed: false
    property bool compact: false
    signal navigate(string key)
    signal openDoctor()
    signal openPairing()
    signal themeRequested(string mode)
    signal toggleRequested()

    color: theme.sidebar
    Rectangle {
        width: 1
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        color: theme.sidebarBorder
    }

    component SideNav: Rectangle {
        id: navItem
        property string label: ""
        property string icon: "overview"
        property string pageKey: ""
        property bool active: false
        property string badge: ""
        width: sidebar.width - 28
        height: 40
        radius: 11
        color: active ? theme.accentSoft : (navMouse.hovered ? theme.cardAlt : "transparent")
        border.width: active ? 1 : 0
        border.color: theme.accentSoftBorder
        Behavior on color { ColorAnimation { duration: 130 } }
        Icon {
            x: sidebar.collapsed ? (navItem.width - 18) / 2 : 13
            anchors.verticalCenter: parent.verticalCenter
            name: navItem.icon
            size: 18
            color: navItem.active ? theme.accentStrong : theme.muted
        }
        Text {
            visible: !sidebar.collapsed
            x: 38
            anchors.verticalCenter: parent.verticalCenter
            text: navItem.label
            color: navItem.active ? theme.accentStrong : theme.muted
            font.pixelSize: 13
            font.weight: navItem.active ? Font.DemiBold : Font.Normal
            font.family: theme.fontFamily
        }
        Rectangle {
            visible: !sidebar.collapsed && navItem.badge.length > 0
            anchors.right: parent.right
            anchors.rightMargin: 10
            anchors.verticalCenter: parent.verticalCenter
            width: 22
            height: 17
            radius: 9
            color: theme.accent
            Text {
                anchors.centerIn: parent
                text: navItem.badge
                color: "#ffffff"
                font.pixelSize: 10
                font.weight: Font.Bold
                font.family: theme.fontFamily
            }
        }
        MouseArea {
            id: navMouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: sidebar.navigate(navItem.pageKey)
        }
    }

    component ToolItem: Rectangle {
        id: toolItem
        property string label: ""
        property string icon: "doctor"
        property string action: ""
        width: sidebar.width - 28
        height: 38
        radius: 11
        color: toolMouse.hovered ? theme.cardAlt : "transparent"
        Icon {
            x: sidebar.collapsed ? (toolItem.width - 17) / 2 : 13
            anchors.verticalCenter: parent.verticalCenter
            name: toolItem.icon
            size: 17
            color: theme.muted
        }
        Text {
            visible: !sidebar.collapsed
            x: 38
            anchors.verticalCenter: parent.verticalCenter
            text: toolItem.label
            color: theme.muted
            font.pixelSize: 13
            font.family: theme.fontFamily
        }
        MouseArea {
            id: toolMouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: {
                if (toolItem.action === "doctor") sidebar.openDoctor()
                else if (toolItem.action === "pairing") sidebar.openPairing()
                else sidebar.navigate(toolItem.action)
            }
        }
    }

    Column {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.topMargin: 22
        anchors.leftMargin: 14
        anchors.rightMargin: 14
        spacing: 5

        Row {
            spacing: 11
            Rectangle {
                width: sidebar.collapsed ? 36 : 40
                height: sidebar.collapsed ? 36 : 40
                radius: 13
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0.0; color: "#3b82f6" }
                    GradientStop { position: 1.0; color: "#0ea5a4" }
                }
                Icon {
                    anchors.centerIn: parent
                    name: "clipboard"
                    size: 21
                    color: "#ffffff"
                }
            }
            Column {
                visible: !sidebar.collapsed
                anchors.verticalCenter: parent.verticalCenter
                spacing: 1
                Text {
                    text: "SyncClipboard"
                    color: theme.text
                    font.pixelSize: 15
                    font.weight: Font.Bold
                    font.family: theme.fontFamily
                }
                Text {
                    text: "跨设备同步中心"
                    color: theme.muted
                    font.pixelSize: 11
                    font.family: theme.fontFamily
                }
            }
        }
        Rectangle {
            visible: sidebar.compact
            width: sidebar.width - 28
            height: 30
            radius: 9
            color: collapseMouse.hovered ? theme.cardAlt : "transparent"
            border.width: 1
            border.color: theme.border
            Text {
                anchors.centerIn: parent
                text: sidebar.collapsed ? "»" : "« 收起侧栏"
                color: theme.muted
                font.pixelSize: 11
                font.family: theme.fontFamily
            }
            MouseArea {
                id: collapseMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: sidebar.toggleRequested()
            }
        }
        Item { width: 1; height: 14 }
        Text {
            visible: !sidebar.collapsed
            x: 12
            text: "工作台"
            color: theme.faint
            font.pixelSize: 10
            font.weight: Font.Bold
            font.family: theme.fontFamily
            height: 24
            verticalAlignment: Text.AlignBottom
        }
        SideNav { label: "总览"; icon: "overview"; pageKey: "overview"; active: sidebar.activePage === "overview" }
        SideNav { label: "同步设置"; icon: "sync"; pageKey: "sync"; active: sidebar.activePage === "sync" }
        SideNav {
            label: "设备"; icon: "devices"; pageKey: "devices"
            active: sidebar.activePage === "devices"
            badge: sidebar.backend && sidebar.backend.devices.length > 0 ? String(sidebar.backend.devices.length) : ""
        }
        SideNav { label: "时间线"; icon: "timeline"; pageKey: "timeline"; active: sidebar.activePage === "timeline" }
        SideNav { label: "运行日志"; icon: "logs"; pageKey: "logs"; active: sidebar.activePage === "logs" }
        SideNav { label: "设置"; icon: "settings"; pageKey: "settings"; active: sidebar.activePage === "settings" }
        Item { width: 1; height: 6 }
        Text {
            visible: !sidebar.collapsed
            x: 12
            text: "工具"
            color: theme.faint
            font.pixelSize: 10
            font.weight: Font.Bold
            font.family: theme.fontFamily
            height: 24
            verticalAlignment: Text.AlignBottom
        }
        ToolItem { label: "连接诊断"; icon: "doctor"; action: "doctor" }
        ToolItem { label: "扫码配对"; icon: "pairing"; action: "pairing" }
        ToolItem { label: "下载记录"; icon: "downloads"; action: "downloads" }
    }

    Column {
        visible: !sidebar.collapsed
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.leftMargin: 14
        anchors.rightMargin: 14
        anchors.bottomMargin: 16
        spacing: 10

        Rectangle {
            width: sidebar.width - 28
            height: 54
            radius: 13
            color: theme.cardAlt
            border.width: 1
            border.color: theme.border
            Rectangle {
                x: 12
                anchors.verticalCenter: parent.verticalCenter
                width: 8
                height: 8
                radius: 4
                color: theme.success
            }
            Column {
                x: 30
                anchors.verticalCenter: parent.verticalCenter
                spacing: 1
                Text {
                    text: sidebar.backend ? sidebar.backend.localName : "DESKTOP-PC"
                    color: theme.text
                    font.pixelSize: 12
                    font.weight: Font.DemiBold
                    font.family: theme.fontFamily
                }
                Text {
                    text: sidebar.backend && sidebar.backend.managed
                          ? (sidebar.backend.serverRunning || sidebar.backend.clientRunning ? "服务进程运行中" : (sidebar.backend.serverEnabled || sidebar.backend.clientEnabled ? "服务等待启动" : "本机服务已停止"))
                          : (sidebar.backend && sidebar.backend.online ? "本机服务运行中" : "等待连接服务端")
                    color: theme.muted
                    font.pixelSize: 10
                    font.family: theme.fontFamily
                }
            }
        }
        Rectangle {
            width: sidebar.width - 28
            height: 34
            radius: 11
            color: theme.cardAlt
            border.width: 1
            border.color: theme.border
            Row {
                anchors.fill: parent
                anchors.margins: 3
                spacing: 3
                Repeater {
                    model: [
                        { label: "跟随", mode: "System" },
                        { label: "浅色", mode: "Light" },
                        { label: "深色", mode: "Dark" }
                    ]
                    Rectangle {
                        width: (sidebar.width - 28 - 12) / 3
                        height: 28
                        radius: 8
                        color: sidebar.appearanceMode === modelData.mode ? theme.accent : "transparent"
                        Text {
                            anchors.centerIn: parent
                            text: modelData.label
                            color: sidebar.appearanceMode === modelData.mode ? (theme.dark ? "#0a1220" : "#ffffff") : theme.muted
                            font.pixelSize: 11
                            font.weight: sidebar.appearanceMode === modelData.mode ? Font.DemiBold : Font.Normal
                            font.family: theme.fontFamily
                        }
                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: sidebar.themeRequested(modelData.mode)
                        }
                    }
                }
            }
        }
    }
}
