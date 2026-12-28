import QtQuick

Item {
    id: page
    property QtObject theme
    property var backend
    property bool singleColumn: false
    signal openDoctor()
    signal openPairing()
    signal navigate(string key)

    component ModeRow: Item {
        id: modeRow
        property string label: ""
        property string current: "both"
        property string modeKind: "text"
        width: parent ? parent.width : 320
        height: 34
        Text {
            anchors.verticalCenter: parent.verticalCenter
            text: modeRow.label
            color: theme.muted
            font.pixelSize: 12
            font.family: theme.fontFamily
        }
        Rectangle {
            x: 72
            anchors.verticalCenter: parent.verticalCenter
            width: 204
            height: 32
            radius: 10
            color: theme.cardAlt
            border.width: 1
            border.color: theme.border
            Row {
                anchors.fill: parent
                anchors.margins: 3
                spacing: 3
                Repeater {
                    model: [
                        { label: "双向", value: "both" },
                        { label: "只发送", value: "send" },
                        { label: "只接收", value: "receive" }
                    ]
                    Rectangle {
                        width: 64
                        height: 26
                        radius: 7
                        color: modeRow.current === modelData.value ? theme.accent : "transparent"
                        Text {
                            anchors.centerIn: parent
                            text: modelData.label
                            color: modeRow.current === modelData.value ? (theme.dark ? "#0a1220" : "#ffffff") : theme.muted
                            font.pixelSize: 11
                            font.weight: modeRow.current === modelData.value ? Font.DemiBold : Font.Normal
                            font.family: theme.fontFamily
                        }
                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                if (modeRow.modeKind === "text") backend.preview_text_mode(modelData.value)
                                else backend.preview_file_mode(modelData.value)
                            }
                        }
                    }
                }
            }
        }
    }

    Flickable {
        anchors.fill: parent
        contentWidth: width
        contentHeight: contentColumn.height + 48
        clip: true
        boundsBehavior: Flickable.StopAtBounds

        Column {
            id: contentColumn
            x: 28
            y: 20
            width: page.width - 56
            spacing: 16

            // ---------------- Hero ----------------
            Rectangle {
                width: parent.width
                height: 172
                radius: 20
                clip: true
                border.width: 1
                border.color: theme.accentSoftBorder
                gradient: Gradient {
                    GradientStop { position: 0.0; color: theme.heroA }
                    GradientStop { position: 1.0; color: theme.heroB }
                }
                Rectangle {
                    width: 460; height: 460; radius: 230
                    x: parent.width - 380; y: -260
                    color: theme.heroGlow
                }
                Rectangle {
                    width: 260; height: 260; radius: 130
                    x: parent.width - 180; y: -120
                    color: theme.dark ? "#1a2dd4bf" : "#142dd4bf"
                }

                Column {
                    x: 26
                    y: 20
                    spacing: 6
                    Rectangle {
                        height: 24
                        width: eyebrowText.implicitWidth + 22
                        radius: 12
                        color: theme.dark ? "#3310254a" : "#ccffffff"
                        border.width: 1
                        border.color: theme.accentSoftBorder
                        Text {
                            id: eyebrowText
                            x: 11
                            anchors.verticalCenter: parent.verticalCenter
                            text: "✓ 一切已同步 · 刚刚更新"
                            color: theme.accentStrong
                            font.pixelSize: 10
                            font.weight: Font.DemiBold
                            font.family: theme.fontFamily
                        }
                    }
                    Text {
                        text: "随手复制，所有设备立刻可用"
                        color: theme.text
                        font.pixelSize: 23
                        font.weight: Font.Bold
                        font.family: theme.fontFamily
                    }
                    Text {
                        text: "本机服务器与同步客户端运行正常，剪贴板内容会在局域网内实时流转。"
                        color: theme.muted
                        font.pixelSize: 12
                        font.family: theme.fontFamily
                    }
                    Row {
                        spacing: 10
                        Rectangle {
                            height: 34
                            width: stat1Text.implicitWidth + 20
                            radius: 11
                            color: theme.dark ? "#660f1728" : "#ccffffff"
                            border.width: 1
                            border.color: theme.border
                            Text { id: stat1Text; x: 10; anchors.verticalCenter: parent.verticalCenter; text: String(backend ? backend.devices.length : 0) + "  在线设备"; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily }
                        }
                        Rectangle {
                            height: 34
                            width: stat2Text.implicitWidth + 20
                            radius: 11
                            color: theme.dark ? "#660f1728" : "#ccffffff"
                            border.width: 1
                            border.color: theme.border
                            Text { id: stat2Text; x: 10; anchors.verticalCenter: parent.verticalCenter; text: String(backend ? backend.historyCount : 0) + "  今日同步"; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily }
                        }
                        Rectangle {
                            height: 34
                            width: stat3Text.implicitWidth + 20
                            radius: 11
                            color: theme.dark ? "#660f1728" : "#ccffffff"
                            border.width: 1
                            border.color: theme.border
                            Text { id: stat3Text; x: 10; anchors.verticalCenter: parent.verticalCenter; text: String(backend ? backend.outboxCount : 0) + "  离线队列"; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily }
                        }
                        Rectangle {
                            height: 34
                            width: stat4Text.implicitWidth + 20
                            radius: 11
                            color: theme.dark ? "#660f1728" : "#ccffffff"
                            border.width: 1
                            border.color: theme.border
                            Text { id: stat4Text; x: 10; anchors.verticalCenter: parent.verticalCenter; text: "1  传输中"; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily }
                        }
                    }
                }

                Item {
                    visible: page.width > 760
                    width: 300
                    height: 120
                    anchors.right: parent.right
                    anchors.rightMargin: 24
                    anchors.top: parent.top
                    anchors.topMargin: 26

                    Rectangle {
                        x: 6; y: 22
                        width: 132; height: 72; radius: 14
                        color: theme.card
                        border.width: 1; border.color: theme.border
                        Rectangle {
                            anchors.horizontalCenter: parent.horizontalCenter
                            y: 10; width: 30; height: 30; radius: 10
                            color: theme.accentSoft
                            Icon { anchors.centerIn: parent; name: "monitor"; size: 17; color: theme.accentStrong }
                        }
                        Text { anchors.horizontalCenter: parent.horizontalCenter; y: 46; text: backend ? backend.localName : "DESKTOP-PC"; color: theme.text; font.pixelSize: 11; font.weight: Font.DemiBold; font.family: theme.fontFamily }
                    }
                    Rectangle {
                        x: 132; y: 58; width: 62; height: 2; radius: 1
                        gradient: Gradient {
                            orientation: Gradient.Horizontal
                            GradientStop { position: 0.0; color: theme.accent }
                            GradientStop { position: 1.0; color: theme.teal }
                        }
                    }
                    Rectangle {
                        x: 190; y: 10
                        width: 106; height: 64; radius: 14
                        color: theme.card
                        border.width: 1; border.color: theme.border
                        Rectangle {
                            anchors.horizontalCenter: parent.horizontalCenter
                            y: 8; width: 30; height: 30; radius: 10
                            color: theme.tealSoft
                            Icon { anchors.centerIn: parent; name: "phone"; size: 16; color: theme.teal }
                        }
                        Text { anchors.horizontalCenter: parent.horizontalCenter; y: 42; text: "手机"; color: theme.text; font.pixelSize: 11; font.weight: Font.DemiBold; font.family: theme.fontFamily }
                    }
                    Rectangle {
                        x: 128; y: 86
                        width: 76; height: 22; radius: 11
                        color: theme.successSoft
                        border.width: 1; border.color: theme.success
                        Text { anchors.centerIn: parent; text: "✓ 实时同步"; color: theme.success; font.pixelSize: 10; font.weight: Font.DemiBold; font.family: theme.fontFamily }
                    }
                }
            }

            // ---------------- Service cards ----------------
            Grid {
                width: parent.width
                columns: page.singleColumn ? 1 : 2
                columnSpacing: 16
                rowSpacing: 16

                Rectangle {
                    width: page.singleColumn ? parent.width : (parent.width - 16) / 2
                    height: 78
                    radius: 18
                    color: theme.card
                    border.width: 1
                    border.color: theme.border
                    Rectangle {
                        x: 18; anchors.verticalCenter: parent.verticalCenter
                        width: 42; height: 42; radius: 13
                        color: theme.accentSoft
                        Icon { anchors.centerIn: parent; name: "server"; size: 21; color: theme.accentStrong }
                    }
                    Column {
                        x: 74; anchors.verticalCenter: parent.verticalCenter
                        spacing: 3
                        Row {
                            spacing: 8
                            Text { text: "本机服务器"; color: theme.text; font.pixelSize: 13; font.weight: Font.Bold; font.family: theme.fontFamily }
                            Rectangle {
                                height: 19; width: 64; radius: 10
                                color: backend && backend.serverRunning ? theme.successSoft : theme.cardAlt
                                Text {
                                    anchors.centerIn: parent
                                    text: backend && backend.serverRunning ? "运行中" : (backend && backend.serverEnabled ? "已启用·未运行" : "已停止")
                                    color: backend && backend.serverRunning ? theme.success : theme.muted
                                    font.pixelSize: 10; font.weight: Font.DemiBold; font.family: theme.fontFamily
                                }
                            }
                        }
                        Text { text: "监听 " + (backend ? backend.serverPort : 8000) + " · 21 个鉴权路由 · 局域网中转"; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily }
                    }
                    Rectangle {
                        id: serverActionButton
                        property bool active: backend && (backend.serverRunning || backend.serverEnabled)
                        anchors.right: parent.right; anchors.rightMargin: 18
                        anchors.verticalCenter: parent.verticalCenter
                        width: 94; height: 34; radius: 10
                        color: active ? (serverActionMouse.hovered ? theme.danger : theme.cardAlt) : theme.accent
                        border.width: active ? 1 : 0
                        border.color: theme.danger
                        Text {
                            anchors.centerIn: parent
                            text: serverActionButton.active ? "关闭服务" : "启动服务"
                            color: serverActionButton.active ? (serverActionMouse.hovered ? "#ffffff" : theme.danger) : (theme.dark ? "#0a1220" : "#ffffff")
                            font.pixelSize: 12
                            font.weight: Font.DemiBold
                            font.family: theme.fontFamily
                        }
                        MouseArea {
                            id: serverActionMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: backend.set_service_enabled("server", !backend.serverEnabled)
                        }
                    }
                }

                Rectangle {
                    width: page.singleColumn ? parent.width : (parent.width - 16) / 2
                    height: 78
                    radius: 18
                    color: theme.card
                    border.width: 1
                    border.color: theme.border
                    Rectangle {
                        x: 18; anchors.verticalCenter: parent.verticalCenter
                        width: 42; height: 42; radius: 13
                        color: theme.tealSoft
                        Icon { anchors.centerIn: parent; name: "sync"; size: 20; color: theme.teal }
                    }
                    Column {
                        x: 74; anchors.verticalCenter: parent.verticalCenter
                        spacing: 3
                        Row {
                            spacing: 8
                            Text { text: "同步客户端"; color: theme.text; font.pixelSize: 13; font.weight: Font.Bold; font.family: theme.fontFamily }
                            Rectangle {
                                height: 19; width: 64; radius: 10
                                color: backend && backend.clientRunning ? theme.successSoft : theme.cardAlt
                                Text {
                                    anchors.centerIn: parent
                                    text: backend && backend.clientRunning ? "运行中" : (backend && backend.clientEnabled ? "已启用·未运行" : "已停止")
                                    color: backend && backend.clientRunning ? theme.success : theme.muted
                                    font.pixelSize: 10; font.weight: Font.DemiBold; font.family: theme.fontFamily
                                }
                            }
                        }
                        Text {
                            text: "双向同步 · 离线队列 " + (backend ? backend.outboxCount : 0) + " 条 · 文件服务 " + (backend ? backend.fileServerPort : 8899)
                            color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily
                        }
                    }
                    Rectangle {
                        id: clientActionButton
                        property bool active: backend && (backend.clientRunning || backend.clientEnabled)
                        anchors.right: parent.right; anchors.rightMargin: 18
                        anchors.verticalCenter: parent.verticalCenter
                        width: 94; height: 34; radius: 10
                        color: active ? (clientActionMouse.hovered ? theme.danger : theme.cardAlt) : theme.accent
                        border.width: active ? 1 : 0
                        border.color: theme.danger
                        Text {
                            anchors.centerIn: parent
                            text: clientActionButton.active ? "关闭服务" : "启动服务"
                            color: clientActionButton.active ? (clientActionMouse.hovered ? "#ffffff" : theme.danger) : (theme.dark ? "#0a1220" : "#ffffff")
                            font.pixelSize: 12
                            font.weight: Font.DemiBold
                            font.family: theme.fontFamily
                        }
                        MouseArea {
                            id: clientActionMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: backend.set_service_enabled("client", !backend.clientEnabled)
                        }
                    }
                }
            }

            // ---------------- Recent sync + Devices ----------------
            Grid {
                width: parent.width
                columns: page.singleColumn ? 1 : 2
                columnSpacing: 16
                rowSpacing: 16

                Rectangle {
                    width: page.singleColumn ? parent.width : (parent.width - 16) * 0.52
                    height: 318
                    radius: 18
                    color: theme.card
                    border.width: 1
                    border.color: theme.border
                    Text { x: 20; y: 18; text: "最近同步"; color: theme.text; font.pixelSize: 14; font.weight: Font.Bold; font.family: theme.fontFamily }
                    Text { anchors.right: parent.right; anchors.rightMargin: 20; y: 19; text: "查看全部 →"; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily }
                    MouseArea { anchors.right: parent.right; anchors.rightMargin: 12; y: 12; width: 86; height: 24; cursorShape: Qt.PointingHandCursor; onClicked: page.navigate("timeline") }

                    Column {
                        id: recentList
                        x: 12
                        y: 48
                        width: parent.width - 24
                        spacing: 2
                        property var items: backend ? backend.historyItems.slice(0, 4) : []
                        Repeater {
                            model: recentList.items
                            Rectangle {
                                width: recentList.width
                                height: 60
                                radius: 12
                                color: rowMouse.hovered ? theme.cardAlt : "transparent"
                                Rectangle {
                                    x: 8; anchors.verticalCenter: parent.verticalCenter
                                    width: 30; height: 30; radius: 10
                                    color: modelData.type === "file" ? theme.tealSoft : theme.accentSoft
                                    Icon {
                                        anchors.centerIn: parent
                                        name: modelData.type === "file" ? "file" : "logs"
                                        size: 15
                                        color: modelData.type === "file" ? theme.teal : theme.accentStrong
                                    }
                                }
                                Column {
                                    x: 48; anchors.verticalCenter: parent.verticalCenter
                                    width: parent.width - 108
                                    spacing: 2
                                    Text {
                                        width: parent.width
                                        text: modelData.preview
                                        color: theme.text
                                        font.pixelSize: 12
                                        font.weight: Font.Medium
                                        font.family: theme.fontFamily
                                        elide: Text.ElideRight
                                    }
                                    Text {
                                        text: "来自 " + modelData.source + " · " + modelData.meta
                                        color: theme.muted
                                        font.pixelSize: 11
                                        font.family: theme.fontFamily
                                    }
                                }
                                Text {
                                    anchors.right: parent.right; anchors.rightMargin: 10
                                    y: 14
                                    text: modelData.time
                                    color: theme.faint
                                    font.pixelSize: 10
                                    font.family: theme.fontFamily
                                }
                                MouseArea {
                                    id: rowMouse
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: backend.copy_text(modelData.content)
                                }
                            }
                        }
                        Text {
                            visible: recentList.items.length === 0
                            width: parent.width
                            height: 120
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            text: "暂无同步记录，复制任意文字后这里会出现时间线"
                            color: theme.muted
                            font.pixelSize: 12
                            font.family: theme.fontFamily
                            wrapMode: Text.WordWrap
                        }
                    }
                }

                Rectangle {
                    width: page.singleColumn ? parent.width : (parent.width - 16) * 0.48
                    height: 318
                    radius: 18
                    color: theme.card
                    border.width: 1
                    border.color: theme.border
                    Text { x: 20; y: 18; text: "设备"; color: theme.text; font.pixelSize: 14; font.weight: Font.Bold; font.family: theme.fontFamily }
                    Text { anchors.right: parent.right; anchors.rightMargin: 20; y: 19; text: "管理设备 →"; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily }
                    MouseArea { anchors.right: parent.right; anchors.rightMargin: 8; y: 12; width: 96; height: 24; cursorShape: Qt.PointingHandCursor; onClicked: page.navigate("devices") }

                    Column {
                        id: deviceList
                        x: 12
                        y: 48
                        width: parent.width - 24
                        spacing: 4
                        property var items: backend ? backend.devices.slice(0, 3) : []
                        Repeater {
                            model: deviceList.items
                            Rectangle {
                                width: deviceList.width
                                height: 52
                                radius: 12
                                color: devMouse.hovered ? theme.cardAlt : "transparent"
                                Rectangle {
                                    x: 8; anchors.verticalCenter: parent.verticalCenter
                                    width: 34; height: 34; radius: 11
                                    color: index === 1 ? theme.tealSoft : (index === 2 ? theme.orangeSoft : theme.accentSoft)
                                    Text {
                                        anchors.centerIn: parent
                                        text: modelData.avatar
                                        color: index === 1 ? theme.teal : (index === 2 ? theme.orange : theme.accentStrong)
                                        font.pixelSize: 12
                                        font.weight: Font.Bold
                                        font.family: theme.fontFamily
                                    }
                                }
                                Column {
                                    x: 52; anchors.verticalCenter: parent.verticalCenter
                                    width: parent.width - 130
                                    spacing: 1
                                    Text { text: modelData.name; color: theme.text; font.pixelSize: 12; font.weight: Font.DemiBold; font.family: theme.fontFamily }
                                    Text { width: parent.width; text: modelData.meta; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily; elide: Text.ElideRight }
                                }
                                Rectangle {
                                    anchors.right: parent.right; anchors.rightMargin: 10
                                    anchors.verticalCenter: parent.verticalCenter
                                    height: 20
                                    width: statusLabel.implicitWidth + 16
                                    radius: 10
                                    color: modelData.statusKind === "on" ? theme.successSoft : theme.cardAlt
                                    border.width: modelData.statusKind === "on" ? 0 : 1
                                    border.color: theme.border
                                    Text {
                                        id: statusLabel
                                        anchors.centerIn: parent
                                        text: modelData.status
                                        color: modelData.statusKind === "on" ? theme.success : theme.muted
                                        font.pixelSize: 10
                                        font.weight: Font.DemiBold
                                        font.family: theme.fontFamily
                                    }
                                }
                                MouseArea { id: devMouse; anchors.fill: parent; hoverEnabled: true }
                            }
                        }
                        Text {
                            visible: deviceList.items.length === 0
                            width: parent.width
                            text: "暂无已登记设备"
                            color: theme.muted
                            font.pixelSize: 12
                            font.family: theme.fontFamily
                            topPadding: 20
                        }
                    }

                    Row {
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.bottom: parent.bottom
                        anchors.margins: 14
                        spacing: 8
                        Repeater {
                            model: [
                                { label: "连接诊断", icon: "doctor", action: "doctor" },
                                { label: "时间线", icon: "timeline", action: "timeline" },
                                { label: "扫码配对", icon: "pairing", action: "pairing" }
                            ]
                            Rectangle {
                                width: (parent.width - 16) / 3
                                height: 48
                                radius: 12
                                color: qMouse.hovered ? theme.accentSoft : theme.cardAlt
                                border.width: 1
                                border.color: qMouse.hovered ? theme.accentSoftBorder : theme.border
                                Icon { anchors.horizontalCenter: parent.horizontalCenter; y: 7; name: modelData.icon; size: 16; color: theme.accent }
                                Text { anchors.horizontalCenter: parent.horizontalCenter; y: 27; text: modelData.label; color: theme.muted; font.pixelSize: 11; font.weight: Font.DemiBold; font.family: theme.fontFamily }
                                MouseArea {
                                    id: qMouse
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: {
                                        if (modelData.action === "doctor") page.openDoctor()
                                        else if (modelData.action === "pairing") page.openPairing()
                                        else page.navigate("timeline")
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // ---------------- Sync direction + Transfer ----------------
            Grid {
                width: parent.width
                columns: page.singleColumn ? 1 : 2
                columnSpacing: 16
                rowSpacing: 16

                Rectangle {
                    width: page.singleColumn ? parent.width : (parent.width - 16) * 0.5
                    height: 168
                    radius: 18
                    color: theme.card
                    border.width: 1
                    border.color: theme.border
                    Text { x: 20; y: 18; text: "同步方向"; color: theme.text; font.pixelSize: 14; font.weight: Font.Bold; font.family: theme.fontFamily }
                    Text { anchors.right: parent.right; anchors.rightMargin: 20; y: 19; text: "保存后自动生效"; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily }
                    Column {
                        x: 20; y: 50
                        width: parent.width - 40
                        spacing: 8
                        ModeRow { label: "文字同步"; current: backend ? backend.textMode : "both"; modeKind: "text"; width: parent.width }
                        ModeRow { label: "文件同步"; current: backend ? backend.fileMode : "both"; modeKind: "file"; width: parent.width }
                        Text {
                            width: parent.width
                            text: "复制文件夹会按清单逐文件传输；超过 10 GB 或 3000 个文件会先弹通知确认。"
                            color: theme.muted
                            font.pixelSize: 11
                            font.family: theme.fontFamily
                            wrapMode: Text.WordWrap
                        }
                    }
                }

                Rectangle {
                    width: page.singleColumn ? parent.width : (parent.width - 16) * 0.5
                    height: 168
                    radius: 18
                    color: theme.card
                    border.width: 1
                    border.color: theme.border
                    Text { x: 20; y: 18; text: "文件传输"; color: theme.text; font.pixelSize: 14; font.weight: Font.Bold; font.family: theme.fontFamily }
                    Text {
                        id: downloadRecordsLink
                        anchors.right: parent.right
                        anchors.rightMargin: 20
                        y: 19
                        text: "查看下载记录 →"
                        color: downloadRecordsMouse.hovered ? theme.accentStrong : theme.muted
                        font.pixelSize: 11
                        font.family: theme.fontFamily
                    }
                    MouseArea {
                        id: downloadRecordsMouse
                        anchors.fill: downloadRecordsLink
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: page.navigate("downloads")
                    }
                    Item {
                        x: 20; y: 52
                        width: parent.width - 40
                        height: 20
                        Row {
                            anchors.left: parent.left
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 6
                            Icon { name: "file"; size: 14; color: theme.accentStrong; anchors.verticalCenter: parent.verticalCenter }
                            Text {
                                text: "设计稿-v2-final.pdf"
                                color: theme.text
                                font.pixelSize: 12
                                font.weight: Font.DemiBold
                                font.family: theme.fontFamily
                                anchors.verticalCenter: parent.verticalCenter
                            }
                        }
                        Text {
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            text: "72%"
                            color: theme.muted
                            font.pixelSize: 11
                            font.family: theme.fontFamily
                        }
                    }
                    Rectangle {
                        x: 20; y: 82
                        width: parent.width - 40
                        height: 8
                        radius: 4
                        color: theme.cardAlt
                        border.width: 1
                        border.color: theme.border
                        Rectangle {
                            width: (parent.width - 2) * 0.72
                            height: 6
                            x: 1; y: 1
                            radius: 3
                            gradient: Gradient {
                                orientation: Gradient.Horizontal
                                GradientStop { position: 0.0; color: theme.accent }
                                GradientStop { position: 1.0; color: theme.teal }
                            }
                        }
                    }
                    Item {
                        x: 20; y: 98
                        width: parent.width - 40
                        height: 16
                        Text { anchors.left: parent.left; anchors.verticalCenter: parent.verticalCenter; text: "8.9 MB / 12.4 MB"; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily }
                        Text { anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; text: "支持断点续传 · SHA-256 校验"; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily }
                    }
                    Text {
                        x: 20; y: 120
                        width: parent.width - 40
                        text: "上传采用分块续传与内容校验，网络中断可继续；完成时自动撤销共享登记。"
                        color: theme.muted
                        font.pixelSize: 11
                        font.family: theme.fontFamily
                        wrapMode: Text.WordWrap
                    }
                }
            }

            Rectangle {
                width: parent.width
                height: 104
                radius: 18
                color: theme.card
                border.width: 1
                border.color: theme.border
                Text { x: 20; y: 16; text: "快速操作"; color: theme.text; font.pixelSize: 14; font.weight: Font.Bold; font.family: theme.fontFamily }
                Row {
                    x: 20
                    y: 46
                    width: parent.width - 40
                    height: 40
                    spacing: 10
                    Repeater {
                        model: [
                            { label: "获取共享文件", action: "fetch", primary: true },
                            { label: "打开下载目录", action: "downloads_folder", primary: false },
                            { label: "重启已启用服务", action: "restart", primary: false },
                            { label: "打开配置目录", action: "config_folder", primary: false },
                            { label: "查看仓库", action: "repo", primary: false },
                            { label: "退出程序", action: "quit", primary: false }
                        ]
                        Rectangle {
                            width: (parent.width - 50) / 6
                            height: 38
                            radius: 11
                            color: modelData.primary ? theme.accent : (actionMouse.hovered ? theme.accentSoft : theme.cardAlt)
                            border.width: modelData.primary ? 0 : 1
                            border.color: actionMouse.hovered ? theme.accentSoftBorder : theme.border
                            Text {
                                anchors.centerIn: parent
                                text: modelData.label
                                color: modelData.primary ? (theme.dark ? "#0a1220" : "#ffffff") : theme.text
                                font.pixelSize: 11
                                font.weight: modelData.primary ? Font.DemiBold : Font.Normal
                                font.family: theme.fontFamily
                            }
                            MouseArea {
                                id: actionMouse
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: {
                                    if (modelData.action === "fetch") backend.fetch_shared_file()
                                    else if (modelData.action === "downloads_folder") backend.open_download_folder()
                                    else if (modelData.action === "restart") backend.restart_services()
                                    else if (modelData.action === "config_folder") backend.open_config_folder()
                                    else if (modelData.action === "quit") backend.quit_app()
                                    else backend.open_repository()
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
