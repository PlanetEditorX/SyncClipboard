import QtQuick

Item {
    id: palette
    property QtObject theme
    property var backend
    property bool open: false
    property string queryText: ""
    property int currentIndex: 0
    property var results: buildResults()

    signal navigate(string key)
    signal openDoctor()
    signal openPairing()
    signal closeRequested()

    visible: open
    z: 90

    onOpenChanged: {
        if (open) {
            queryText = ""
            currentIndex = 0
            searchInput.text = ""
            searchInput.forceActiveFocus()
        }
    }
    onQueryTextChanged: {
        currentIndex = 0
    }

    function matches(text, keyword) {
        if (keyword.length === 0) return true
        return String(text).toLowerCase().indexOf(keyword) >= 0
    }

    function buildResults() {
        var keyword = String(queryText).trim().toLowerCase()
        var out = []
        var pages = [
            { label: "总览", icon: "overview", page: "overview", hint: "跳转页面 · 连接状态、最新同步与快速操作" },
            { label: "同步设置", icon: "sync", page: "sync", hint: "跳转页面 · 文字/文件同步方向与共享阈值" },
            { label: "设备", icon: "devices", page: "devices", hint: "跳转页面 · 客户端推送统计与黑名单管理" },
            { label: "时间线", icon: "timeline", page: "timeline", hint: "跳转页面 · 同步历史搜索与复制" },
            { label: "运行日志", icon: "logs", page: "logs", hint: "跳转页面 · 服务端与客户端日志" },
            { label: "下载记录", icon: "downloads", page: "downloads", hint: "跳转页面 · 文件传输会话与取消操作" },
            { label: "设置", icon: "settings", page: "settings", hint: "跳转页面 · 连接、更新源、外观与关于" }
        ]
        var actions = [
            { label: "连接诊断", icon: "doctor", action: "doctor", hint: "常用操作 · 检查服务端、密钥、设备与端口" },
            { label: "扫码配对", icon: "pairing", action: "pairing", hint: "常用操作 · 生成手机配对二维码" },
            { label: "获取共享文件", icon: "downloads", action: "fetchFile", hint: "常用操作 · 拉取最新共享文件或目录" },
            { label: "打开下载目录", icon: "folder", action: "openDownloadFolder", hint: "常用操作 · 打开当前保存目录" },
            { label: "重启已启用服务", icon: "refresh", action: "restartServices", hint: "常用操作 · 重启服务端与客户端" },
            { label: "打开配置目录", icon: "settings", action: "openConfigFolder", hint: "常用操作 · 打开 config 目录" },
            { label: "查看仓库", icon: "file", action: "openRepository", hint: "常用操作 · 在浏览器打开项目主页" },
            { label: "检查更新", icon: "refresh", action: "checkUpdates", hint: "常用操作 · 按当前更新源检查新版本" },
            { label: "退出程序", icon: "close", action: "quit", hint: "常用操作 · 退出 SyncClipboard" }
        ]
        var i
        for (i = 0; i < pages.length; i++) {
            var page = pages[i]
            if (matches(page.label + " " + page.hint, keyword)) {
                out.push({
                    kind: "page",
                    icon: page.icon,
                    title: page.label,
                    subtitle: page.hint,
                    page: page.page
                })
            }
        }
        for (i = 0; i < actions.length; i++) {
            var act = actions[i]
            if (matches(act.label + " " + act.hint, keyword)) {
                out.push({
                    kind: "action",
                    icon: act.icon,
                    title: act.label,
                    subtitle: act.hint,
                    action: act.action
                })
            }
        }
        if (palette.backend) {
            var devices = palette.backend.devices || []
            var deviceCount = 0
            for (i = 0; i < devices.length && deviceCount < 6; i++) {
                var device = devices[i]
                var deviceText = device.name + " " + device.meta + " " + device.status
                if (!matches(deviceText, keyword)) continue
                out.push({
                    kind: "device",
                    icon: "devices",
                    title: device.name,
                    subtitle: "设备 · " + device.meta + " · " + device.status,
                    deviceName: device.name
                })
                deviceCount++
            }
            var history = palette.backend.historyItems || []
            var historyCount = 0
            for (i = 0; i < history.length && historyCount < 6; i++) {
                var entry = history[i]
                var entryText = entry.preview + " " + entry.source + " " + entry.meta + " " + entry.content
                if (!matches(entryText, keyword)) continue
                out.push({
                    kind: "history",
                    icon: entry.type === "file" ? "file" : "clipboard",
                    title: entry.preview,
                    subtitle: "同步历史 · " + entry.source + " · " + entry.meta + " · " + entry.time + " · 回车复制",
                    content: entry.content
                })
                historyCount++
            }
        }
        return out
    }

    function moveSelection(delta) {
        if (results.length === 0) return
        currentIndex = (currentIndex + delta + results.length) % results.length
        resultList.positionViewAtIndex(currentIndex, ListView.Contain)
    }

    function activate(item) {
        if (!item) return
        closeRequested()
        if (item.kind === "page") {
            navigate(item.page)
        } else if (item.kind === "device") {
            navigate("devices")
        } else if (item.kind === "history") {
            if (backend && item.content) backend.copy_text(item.content)
        } else if (item.kind === "action") {
            if (item.action === "doctor") openDoctor()
            else if (item.action === "pairing") openPairing()
            else if (backend) {
                if (item.action === "fetchFile") backend.fetch_shared_file()
                else if (item.action === "openDownloadFolder") backend.open_download_folder()
                else if (item.action === "restartServices") backend.restart_services()
                else if (item.action === "openConfigFolder") backend.open_config_folder()
                else if (item.action === "openRepository") backend.open_repository()
                else if (item.action === "checkUpdates") {
                    navigate("settings")
                    backend.check_updates()
                } else if (item.action === "quit") backend.quit_app()
            }
        }
    }

    Rectangle {
        anchors.fill: parent
        color: "#99000000"
        MouseArea {
            anchors.fill: parent
            onClicked: palette.closeRequested()
        }
    }

    Rectangle {
        id: card
        width: Math.min(560, parent.width - 48)
        height: Math.min(480, parent.height - 80)
        anchors.horizontalCenter: parent.horizontalCenter
        y: Math.max(24, (parent.height - height) / 3)
        radius: 16
        color: theme.card
        border.width: 1
        border.color: theme.border

        Rectangle {
            id: inputRow
            x: 0
            y: 0
            width: parent.width
            height: 56
            color: "transparent"
            Icon {
                id: searchIcon
                x: 18
                anchors.verticalCenter: parent.verticalCenter
                name: "search"
                size: 18
                color: theme.muted
            }
            TextInput {
                id: searchInput
                x: 46
                anchors.verticalCenter: parent.verticalCenter
                width: parent.width - 90
                color: theme.text
                selectionColor: theme.accent
                selectedTextColor: "#ffffff"
                font.pixelSize: 14
                font.family: theme.fontFamily
                clip: true
                selectByMouse: true
                onTextChanged: palette.queryText = text
                Keys.onUpPressed: function (event) {
                    palette.moveSelection(-1)
                    event.accepted = true
                }
                Keys.onDownPressed: function (event) {
                    palette.moveSelection(1)
                    event.accepted = true
                }
                Keys.onReturnPressed: function (event) {
                    if (palette.results.length > 0) {
                        var index = palette.currentIndex
                        if (index < 0 || index >= palette.results.length) index = 0
                        palette.activate(palette.results[index])
                    }
                    event.accepted = true
                }
                Keys.onEnterPressed: function (event) {
                    if (palette.results.length > 0) {
                        var index = palette.currentIndex
                        if (index < 0 || index >= palette.results.length) index = 0
                        palette.activate(palette.results[index])
                    }
                    event.accepted = true
                }
                Keys.onEscapePressed: function (event) {
                    palette.closeRequested()
                    event.accepted = true
                }
                Text {
                    visible: searchInput.text.length === 0
                    anchors.verticalCenter: parent.verticalCenter
                    text: "搜索同步历史、设备、页面或常用操作…"
                    color: theme.faint
                    font.pixelSize: 14
                    font.family: theme.fontFamily
                }
            }
            Rectangle {
                anchors.right: parent.right
                anchors.rightMargin: 16
                anchors.verticalCenter: parent.verticalCenter
                width: 44
                height: 22
                radius: 6
                color: theme.cardAlt
                border.width: 1
                border.color: theme.border
                Text {
                    anchors.centerIn: parent
                    text: "Esc"
                    color: theme.muted
                    font.pixelSize: 10
                    font.family: theme.fontFamily
                }
            }
        }

        Rectangle {
            y: 56
            width: parent.width
            height: 1
            color: theme.border
        }

        ListView {
            id: resultList
            x: 8
            y: 63
            width: parent.width - 16
            height: card.height - 63 - 40
            clip: true
            spacing: 2
            boundsBehavior: Flickable.StopAtBounds
            model: palette.results
            delegate: Rectangle {
                id: resultRow
                width: resultList.width
                height: 52
                radius: 10
                color: index === palette.currentIndex ? theme.accentSoft : (rowMouse.hovered ? theme.cardAlt : "transparent")
                border.width: index === palette.currentIndex ? 1 : 0
                border.color: theme.accentSoftBorder

                Rectangle {
                    x: 8
                    anchors.verticalCenter: parent.verticalCenter
                    width: 34
                    height: 34
                    radius: 10
                    color: index === palette.currentIndex ? theme.card : theme.cardAlt
                    Icon {
                        anchors.centerIn: parent
                        name: modelData.icon
                        size: 17
                        color: index === palette.currentIndex ? theme.accentStrong : theme.muted
                    }
                }
                Column {
                    x: 54
                    anchors.verticalCenter: parent.verticalCenter
                    width: parent.width - 70
                    spacing: 2
                    Text {
                        width: parent.width
                        text: modelData.title
                        color: theme.text
                        font.pixelSize: 13
                        font.weight: index === palette.currentIndex ? Font.DemiBold : Font.Normal
                        font.family: theme.fontFamily
                        elide: Text.ElideRight
                    }
                    Text {
                        width: parent.width
                        text: modelData.subtitle
                        color: theme.muted
                        font.pixelSize: 11
                        font.family: theme.fontFamily
                        elide: Text.ElideRight
                    }
                }
                MouseArea {
                    id: rowMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onEntered: palette.currentIndex = index
                    onClicked: palette.activate(modelData)
                }
            }
            Text {
                visible: palette.results.length === 0
                anchors.horizontalCenter: parent.horizontalCenter
                y: 36
                text: "没有匹配的结果，试试搜索内容、设备名或「更新」「日志」"
                color: theme.muted
                font.pixelSize: 12
                font.family: theme.fontFamily
            }
        }

        Rectangle {
            anchors.bottom: parent.bottom
            width: parent.width
            height: 40
            radius: 16
            color: theme.cardAlt
            Rectangle {
                anchors.top: parent.top
                width: parent.width
                height: 1
                color: theme.border
            }
            Text {
                x: 18
                anchors.verticalCenter: parent.verticalCenter
                text: "↑↓ 选择 · Enter 执行 · Esc 关闭"
                color: theme.faint
                font.pixelSize: 11
                font.family: theme.fontFamily
            }
            Text {
                anchors.right: parent.right
                anchors.rightMargin: 18
                anchors.verticalCenter: parent.verticalCenter
                text: palette.results.length + " 项结果"
                color: theme.faint
                font.pixelSize: 11
                font.family: theme.fontFamily
            }
        }
    }
}
