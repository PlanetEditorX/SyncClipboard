import QtQuick

Item {
    id: page
    property QtObject theme
    property var backend
    property bool singleColumn: false
    property bool edited: false
    property bool updateEdited: false
    property string connectionError: ""
    property string updateError: ""
    property bool draftLocalHost: {
        var host = draftHost.trim().toLowerCase()
        return host === "" || host === "127.0.0.1" || host === "localhost"
            || host === "::1" || host === "[::1]"
    }
    property string draftHost: ""
    property string draftPort: ""
    property string draftName: ""
    property string draftFilePort: ""
    property string draftSecret: ""
    property string draftSavePath: ""
    property string draftUpdateSource: "direct"
    property string draftMirror: ""
    property string draftProxy: ""

    function reloadDrafts() {
        if (!backend) return
        draftHost = backend.serverHost
        draftPort = String(backend.serverPort)
        draftName = backend.localName
        draftFilePort = String(backend.fileServerPort)
        draftSecret = backend.secret
        draftSavePath = backend.savePath
        connectionError = ""
    }

    function reloadUpdateDrafts() {
        if (!backend) return
        draftUpdateSource = backend.updateSource
        draftMirror = backend.updateMirrorPrefix
        draftProxy = backend.updateProxy
        updateError = ""
    }

    function saveUpdateSource() {
        if (!backend) return
        var problem = backend.validate_update_source_fields(draftUpdateSource, draftMirror, draftProxy)
        if (problem && problem.length > 0) {
            page.updateError = problem
            return
        }
        page.updateError = ""
        var ok = backend.save_update_source(draftUpdateSource, draftMirror, draftProxy)
        if (ok) {
            page.updateEdited = false
            page.reloadUpdateDrafts()
        }
    }

    function saveConnection() {
        if (!backend) return
        var problem = backend.validate_connection_fields(
            draftHost, draftPort, draftName, draftFilePort, draftSecret, draftSavePath
        )
        if (problem && problem.length > 0) {
            page.connectionError = problem
            return
        }
        page.connectionError = ""
        var ok = backend.save_connection(
            draftHost, draftPort, draftName, draftFilePort,
            draftSecret, draftSavePath, backend.textMode, backend.fileMode
        )
        if (ok) {
            page.edited = false
            page.reloadDrafts()
        }
    }

    onBackendChanged: {
        if (!backend) return
        if (!edited) reloadDrafts()
        if (!updateEdited) reloadUpdateDrafts()
    }
    Component.onCompleted: {
        reloadDrafts()
        reloadUpdateDrafts()
    }
    Connections {
        target: page.backend
        function onChanged() {
            if (!page.edited && !page.draftHost.length) page.reloadDrafts()
            if (!page.updateEdited) page.reloadUpdateDrafts()
        }
    }

    component SettingField: Column {
        id: field
        property string label: ""
        property string placeholder: ""
        property bool password: false
        property bool browse: false
        property string value: ""
        property bool missing: false
        signal editedText(string text)
        signal browseRequested()
        width: page.singleColumn ? (page.width - 96) : (page.width - 114) / 2
        spacing: 5
        Text { text: field.label; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily }
        Rectangle {
            width: parent.width
            height: 40
            radius: 10
            color: theme.cardAlt
            border.width: 1
            border.color: input.activeFocus ? theme.accent : theme.border
            TextInput {
                id: input
                anchors.fill: parent
                anchors.leftMargin: 12
                anchors.rightMargin: field.browse ? 62 : 12
                verticalAlignment: TextInput.AlignVCenter
                color: theme.text
                selectionColor: theme.accent
                selectedTextColor: "#ffffff"
                font.pixelSize: 12
                font.family: theme.fontFamily
                echoMode: field.password ? TextInput.Password : TextInput.Normal
                text: field.value
                clip: true
                selectByMouse: true
                onTextChanged: {
                    if (text !== field.value) {
                        field.editedText(text)
                        page.edited = true
                    }
                }
            }
            Text {
                visible: input.text.length === 0 && !input.activeFocus
                x: 12
                anchors.verticalCenter: parent.verticalCenter
                text: field.placeholder
                color: theme.faint
                font.pixelSize: 12
                font.family: theme.fontFamily
            }
            Rectangle {
                visible: field.browse
                anchors.right: parent.right
                anchors.rightMargin: 4
                anchors.verticalCenter: parent.verticalCenter
                width: 52
                height: 32
                radius: 8
                color: browseMouse.hovered ? theme.accentSoft : theme.card
                border.width: 1
                border.color: theme.border
                Text {
                    anchors.centerIn: parent
                    text: "选择"
                    color: theme.accentStrong
                    font.pixelSize: 11
                    font.family: theme.fontFamily
                }
                MouseArea {
                    id: browseMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: field.browseRequested()
                }
            }
        }
    }

    component ToggleRow: Item {
        id: row
        property string label: ""
        property bool checked: false
        signal toggled()
        width: parent ? parent.width : 300
        height: 30
        Text {
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            text: row.label
            color: theme.text
            font.pixelSize: 12
            font.family: theme.fontFamily
        }
        Rectangle {
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            width: 44; height: 25; radius: 13
            color: row.checked ? theme.accent : theme.faint
            Rectangle {
                x: row.checked ? parent.width - 22 : 3
                anchors.verticalCenter: parent.verticalCenter
                width: 19; height: 19; radius: 10; color: "#ffffff"
                Behavior on x { NumberAnimation { duration: 120 } }
            }
        }
        MouseArea {
            anchors.fill: parent
            cursorShape: Qt.PointingHandCursor
            onClicked: row.toggled()
        }
    }

    component OptionPills: Flow {
        id: pills
        property var options: []
        property string current: ""
        signal picked(string value)
        spacing: 6
        Repeater {
            model: pills.options
            Rectangle {
                width: optionLabel.implicitWidth + 20
                height: 28
                radius: 8
                color: pills.current === String(modelData.value) ? theme.accent : theme.cardAlt
                border.width: 1
                border.color: pills.current === String(modelData.value) ? theme.accent : theme.border
                Text {
                    id: optionLabel
                    anchors.centerIn: parent
                    text: modelData.label
                    color: pills.current === String(modelData.value)
                           ? (theme.dark ? "#0a1220" : "#ffffff")
                           : theme.muted
                    font.pixelSize: 11
                    font.weight: pills.current === String(modelData.value) ? Font.DemiBold : Font.Normal
                    font.family: theme.fontFamily
                }
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: pills.picked(String(modelData.value))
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

            Rectangle {
                width: parent.width
                height: page.singleColumn ? 560 : 372
                radius: 18
                color: theme.card
                border.width: 1
                border.color: theme.border
                Text { x: 20; y: 18; text: "连接设置"; color: theme.text; font.pixelSize: 14; font.weight: Font.Bold; font.family: theme.fontFamily }
                Text {
                    anchors.right: parent.right; anchors.rightMargin: 20; y: 19
                    text: page.backend && page.backend.online ? "服务端已连接 · 保存后重启服务生效" : "服务端未连接 · 保存后重启服务生效"
                    color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily
                }

                Grid {
                    x: 20
                    y: 54
                    width: parent.width - 40
                    columns: page.singleColumn ? 1 : 2
                    columnSpacing: 18
                    rowSpacing: 12
                    SettingField {
                        label: "服务器地址"
                        placeholder: "例如 192.168.1.10"
                        value: page.draftHost
                        onEditedText: function (text) { page.draftHost = text; page.connectionError = "" }
                    }
                    SettingField {
                        label: "服务器端口"
                        placeholder: "8000"
                        value: page.draftPort
                        onEditedText: function (text) { page.draftPort = text; page.connectionError = "" }
                    }
                    SettingField {
                        label: "本机名称"
                        placeholder: "用于识别此设备"
                        value: page.draftName
                        onEditedText: function (text) { page.draftName = text; page.connectionError = "" }
                    }
                    SettingField {
                        label: "文件服务端口"
                        placeholder: "8899"
                        value: page.draftFilePort
                        onEditedText: function (text) { page.draftFilePort = text; page.connectionError = "" }
                    }
                    SettingField {
                        label: "共享密钥"
                        placeholder: "访问服务器所需密钥"
                        password: true
                        value: page.draftSecret
                        onEditedText: function (text) { page.draftSecret = text; page.connectionError = "" }
                    }
                    SettingField {
                        label: "文件保存目录"
                        placeholder: "例如 D:/Downloads"
                        browse: true
                        value: page.draftSavePath
                        onEditedText: function (text) { page.draftSavePath = text; page.connectionError = "" }
                        onBrowseRequested: {
                            if (!page.backend) return
                            var picked = page.backend.choose_save_path()
                            if (picked && picked.length > 0) {
                                page.draftSavePath = picked
                                page.edited = true
                                page.connectionError = ""
                            }
                        }
                    }
                }
                Text {
                    x: 20
                    y: page.singleColumn ? 482 : 264
                    width: parent.width - 40
                    height: 18
                    text: page.connectionError.length > 0
                          ? "校验失败：" + page.connectionError
                          : (page.draftLocalHost
                             ? "当前连接本机服务端：修改共享密钥会同步写入 server_config.json"
                             : "仅修改客户端配置；远端服务端的共享密钥需另行修改")
                    color: page.connectionError.length > 0 ? theme.orange : theme.muted
                    font.pixelSize: 11
                    font.family: theme.fontFamily
                    elide: Text.ElideRight
                }
                Row {
                    x: 20
                    y: parent.height - 56
                    width: parent.width - 40
                    spacing: 12
                    Text {
                        width: parent.width - 156
                        anchors.verticalCenter: parent.verticalCenter
                        text: page.backend && page.backend.addressesText
                              ? "服务端局域网地址：" + page.backend.addressesText
                              : "服务端地址：" + (page.backend ? page.backend.serverHost : "—")
                        color: theme.muted
                        font.pixelSize: 11
                        font.family: theme.fontFamily
                        elide: Text.ElideRight
                    }
                    Rectangle {
                        width: 144
                        height: 38
                        radius: 11
                        gradient: Gradient {
                            GradientStop { position: 0.0; color: "#3b82f6" }
                            GradientStop { position: 1.0; color: "#2f6fe8" }
                        }
                        Text { anchors.centerIn: parent; text: "保存并应用"; color: "#ffffff"; font.pixelSize: 12; font.weight: Font.DemiBold; font.family: theme.fontFamily }
                        MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: page.saveConnection() }
                    }
                }
            }

            Rectangle {
                width: parent.width
                height: 236
                radius: 18
                color: theme.card
                border.width: 1
                border.color: theme.border
                Text { x: 20; y: 18; text: "更新源"; color: theme.text; font.pixelSize: 14; font.weight: Font.Bold; font.family: theme.fontFamily }
                Text {
                    anchors.right: parent.right; anchors.rightMargin: 20; y: 19
                    text: "只影响检查更新与下载安装包，不影响同步"
                    color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily
                }
                Rectangle {
                    x: 20; y: 50
                    width: 360; height: 34; radius: 10
                    color: theme.cardAlt
                    border.width: 1; border.color: theme.border
                    Row {
                        anchors.fill: parent
                        anchors.margins: 3
                        spacing: 3
                        Repeater {
                            model: [
                                { label: "GitHub 直连", value: "direct" },
                                { label: "镜像加速", value: "mirror" },
                                { label: "手动代理", value: "manual" }
                            ]
                            Rectangle {
                                width: (360 - 12) / 3
                                height: 28
                                radius: 7
                                color: page.draftUpdateSource === modelData.value ? theme.accent : "transparent"
                                Text {
                                    anchors.centerIn: parent
                                    text: modelData.label
                                    color: page.draftUpdateSource === modelData.value ? (theme.dark ? "#0a1220" : "#ffffff") : theme.muted
                                    font.pixelSize: 12
                                    font.weight: page.draftUpdateSource === modelData.value ? Font.DemiBold : Font.Normal
                                    font.family: theme.fontFamily
                                }
                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: {
                                        page.draftUpdateSource = modelData.value
                                        page.updateEdited = true
                                        page.updateError = ""
                                    }
                                }
                            }
                        }
                    }
                }
                Text {
                    x: 396; y: 58
                    width: parent.width - 416
                    text: "直连 GitHub 官方地址，国内网络可能很慢或超时；镜像走第三方前缀（失效会退回直连一次）；手动代理只支持 HTTP/HTTPS。"
                    color: theme.muted
                    font.pixelSize: 11
                    font.family: theme.fontFamily
                    wrapMode: Text.WordWrap
                }
                SettingField {
                    x: 20; y: 102
                    width: 430
                    visible: page.draftUpdateSource === "mirror"
                    label: "镜像地址前缀"
                    placeholder: "https://gh-proxy.com"
                    value: page.draftMirror
                    onEditedText: function (text) { page.draftMirror = text; page.updateEdited = true; page.updateError = "" }
                }
                SettingField {
                    x: 20; y: 102
                    width: 430
                    visible: page.draftUpdateSource === "manual"
                    label: "代理地址"
                    placeholder: "http://127.0.0.1:7890"
                    value: page.draftProxy
                    onEditedText: function (text) { page.draftProxy = text; page.updateEdited = true; page.updateError = "" }
                }
                Row {
                    x: 20
                    y: parent.height - 50
                    width: parent.width - 40
                    spacing: 12
                    Text {
                        width: parent.width - 156
                        anchors.verticalCenter: parent.verticalCenter
                        text: page.updateError.length > 0
                              ? "校验失败：" + page.updateError
                              : (page.updateEdited ? "有未保存的更新源修改" : "更新源设置写入 client_config.json")
                        color: page.updateError.length > 0 || page.updateEdited ? theme.orange : theme.muted
                        font.pixelSize: 11
                        font.family: theme.fontFamily
                        elide: Text.ElideRight
                    }
                    Rectangle {
                        width: 144; height: 38; radius: 11
                        gradient: Gradient {
                            GradientStop { position: 0.0; color: "#3b82f6" }
                            GradientStop { position: 1.0; color: "#2f6fe8" }
                        }
                        Text { anchors.centerIn: parent; text: "保存更新源"; color: "#ffffff"; font.pixelSize: 12; font.weight: Font.DemiBold; font.family: theme.fontFamily }
                        MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: page.saveUpdateSource() }
                    }
                }
            }

            Rectangle {
                width: parent.width
                height: notifyColumn.height + 88
                radius: 18
                color: theme.card
                border.width: 1
                border.color: theme.border
                Text { x: 20; y: 18; text: "通知管理"; color: theme.text; font.pixelSize: 14; font.weight: Font.Bold; font.family: theme.fontFamily }
                Text {
                    anchors.right: parent.right; anchors.rightMargin: 20; y: 19
                    text: "修改后立即生效，无需重启服务"
                    color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily
                }
                Column {
                    id: notifyColumn
                    x: 20; y: 52
                    width: parent.width - 40
                    spacing: 12
                    ToggleRow {
                        label: "文字同步通知"
                        checked: page.backend ? page.backend.notifyTextSync : true
                        onToggled: {
                            if (!page.backend) return
                            page.backend.save_notification_settings(
                                !page.backend.notifyTextSync,
                                page.backend.notifyFileSync,
                                page.backend.notifyClientOnline,
                                page.backend.notifyOnlineFrequency
                            )
                        }
                    }
                    ToggleRow {
                        label: "文件同步与保存通知"
                        checked: page.backend ? page.backend.notifyFileSync : true
                        onToggled: {
                            if (!page.backend) return
                            page.backend.save_notification_settings(
                                page.backend.notifyTextSync,
                                !page.backend.notifyFileSync,
                                page.backend.notifyClientOnline,
                                page.backend.notifyOnlineFrequency
                            )
                        }
                    }
                    ToggleRow {
                        label: "设备上线通知"
                        checked: page.backend ? page.backend.notifyClientOnline : true
                        onToggled: {
                            if (!page.backend) return
                            page.backend.save_notification_settings(
                                page.backend.notifyTextSync,
                                page.backend.notifyFileSync,
                                !page.backend.notifyClientOnline,
                                page.backend.notifyOnlineFrequency
                            )
                        }
                    }
                    Column {
                        width: parent.width
                        spacing: 5
                        Text {
                            text: "设备上线通知频率（锁屏断开重连时用于限流）"
                            color: theme.muted
                            font.pixelSize: 11
                            font.family: theme.fontFamily
                        }
                        OptionPills {
                            width: parent.width
                            options: [
                                { label: "每次上线都通知", value: "always" },
                                { label: "每小时最多一次", value: "hourly" },
                                { label: "每天最多一次", value: "daily" }
                            ]
                            current: page.backend ? page.backend.notifyOnlineFrequency : "always"
                            onPicked: function (value) {
                                if (!page.backend) return
                                page.backend.save_notification_settings(
                                    page.backend.notifyTextSync,
                                    page.backend.notifyFileSync,
                                    page.backend.notifyClientOnline,
                                    value
                                )
                            }
                        }
                    }
                }
            }

            Rectangle {
                width: parent.width
                height: cleanupColumn.height + 88
                radius: 18
                color: theme.card
                border.width: 1
                border.color: theme.border
                Text { x: 20; y: 18; text: "记录与日志清理"; color: theme.text; font.pixelSize: 14; font.weight: Font.Bold; font.family: theme.fontFamily }
                Text {
                    anchors.right: parent.right; anchors.rightMargin: 20; y: 19
                    text: "自动清理按条数/天数裁剪；也可立即手动清空"
                    color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily
                }
                Column {
                    id: cleanupColumn
                    x: 20; y: 52
                    width: parent.width - 40
                    spacing: 12
                    Column {
                        width: parent.width
                        spacing: 5
                        Text { text: "时间线 · 只保留最新条数"; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily }
                        OptionPills {
                            width: parent.width
                            options: [
                                { label: "不限", value: "0" },
                                { label: "10 次", value: "10" },
                                { label: "50 次", value: "50" },
                                { label: "100 次", value: "100" },
                                { label: "200 次", value: "200" },
                                { label: "500 次", value: "500" }
                            ]
                            current: page.backend ? String(page.backend.cleanupHistoryCount) : "500"
                            onPicked: function (value) {
                                if (!page.backend) return
                                page.backend.save_cleanup_settings(
                                    parseInt(value),
                                    page.backend.cleanupHistoryDays,
                                    page.backend.cleanupLogsDays,
                                    page.backend.cleanupDownloadsCount,
                                    page.backend.cleanupDownloadsDays
                                )
                            }
                        }
                    }
                    Column {
                        width: parent.width
                        spacing: 5
                        Text { text: "时间线 · 只保留最近时间"; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily }
                        OptionPills {
                            width: parent.width
                            options: [
                                { label: "不限", value: "0" },
                                { label: "1 天", value: "1" },
                                { label: "3 天", value: "3" },
                                { label: "5 天", value: "5" },
                                { label: "7 天", value: "7" },
                                { label: "15 天", value: "15" },
                                { label: "1 个月", value: "30" },
                                { label: "2 个月", value: "60" },
                                { label: "3 个月", value: "90" }
                            ]
                            current: page.backend ? String(page.backend.cleanupHistoryDays) : "0"
                            onPicked: function (value) {
                                if (!page.backend) return
                                page.backend.save_cleanup_settings(
                                    page.backend.cleanupHistoryCount,
                                    parseInt(value),
                                    page.backend.cleanupLogsDays,
                                    page.backend.cleanupDownloadsCount,
                                    page.backend.cleanupDownloadsDays
                                )
                            }
                        }
                    }
                    Column {
                        width: parent.width
                        spacing: 5
                        Text { text: "同步日志 · 只保留最近时间"; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily }
                        OptionPills {
                            width: parent.width
                            options: [
                                { label: "不限", value: "0" },
                                { label: "1 天", value: "1" },
                                { label: "3 天", value: "3" },
                                { label: "5 天", value: "5" },
                                { label: "7 天", value: "7" },
                                { label: "15 天", value: "15" },
                                { label: "1 个月", value: "30" },
                                { label: "2 个月", value: "60" },
                                { label: "3 个月", value: "90" }
                            ]
                            current: page.backend ? String(page.backend.cleanupLogsDays) : "0"
                            onPicked: function (value) {
                                if (!page.backend) return
                                page.backend.save_cleanup_settings(
                                    page.backend.cleanupHistoryCount,
                                    page.backend.cleanupHistoryDays,
                                    parseInt(value),
                                    page.backend.cleanupDownloadsCount,
                                    page.backend.cleanupDownloadsDays
                                )
                            }
                        }
                    }
                    Column {
                        width: parent.width
                        spacing: 5
                        Text { text: "下载记录 · 只保留最新条数"; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily }
                        OptionPills {
                            width: parent.width
                            options: [
                                { label: "不限", value: "0" },
                                { label: "10 次", value: "10" },
                                { label: "50 次", value: "50" },
                                { label: "100 次", value: "100" },
                                { label: "200 次", value: "200" },
                                { label: "500 次", value: "500" }
                            ]
                            current: page.backend ? String(page.backend.cleanupDownloadsCount) : "200"
                            onPicked: function (value) {
                                if (!page.backend) return
                                page.backend.save_cleanup_settings(
                                    page.backend.cleanupHistoryCount,
                                    page.backend.cleanupHistoryDays,
                                    page.backend.cleanupLogsDays,
                                    parseInt(value),
                                    page.backend.cleanupDownloadsDays
                                )
                            }
                        }
                    }
                    Column {
                        width: parent.width
                        spacing: 5
                        Text { text: "下载记录 · 只保留最近时间"; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily }
                        OptionPills {
                            width: parent.width
                            options: [
                                { label: "不限", value: "0" },
                                { label: "1 天", value: "1" },
                                { label: "3 天", value: "3" },
                                { label: "5 天", value: "5" },
                                { label: "7 天", value: "7" },
                                { label: "15 天", value: "15" },
                                { label: "1 个月", value: "30" },
                                { label: "2 个月", value: "60" },
                                { label: "3 个月", value: "90" }
                            ]
                            current: page.backend ? String(page.backend.cleanupDownloadsDays) : "0"
                            onPicked: function (value) {
                                if (!page.backend) return
                                page.backend.save_cleanup_settings(
                                    page.backend.cleanupHistoryCount,
                                    page.backend.cleanupHistoryDays,
                                    page.backend.cleanupLogsDays,
                                    page.backend.cleanupDownloadsCount,
                                    parseInt(value)
                                )
                            }
                        }
                    }
                    Row {
                        spacing: 10
                        Rectangle {
                            width: 116; height: 34; radius: 10
                            color: clearTimelineMouse.hovered ? theme.accentSoft : theme.cardAlt
                            border.width: 1; border.color: theme.border
                            Text { anchors.centerIn: parent; text: "清空时间线"; color: theme.accentStrong; font.pixelSize: 12; font.family: theme.fontFamily }
                            MouseArea { id: clearTimelineMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: if (page.backend) page.backend.clear_history() }
                        }
                        Rectangle {
                            width: 128; height: 34; radius: 10
                            color: clearLogsMouse.hovered ? theme.accentSoft : theme.cardAlt
                            border.width: 1; border.color: theme.border
                            Text { anchors.centerIn: parent; text: "清空同步日志"; color: theme.accentStrong; font.pixelSize: 12; font.family: theme.fontFamily }
                            MouseArea { id: clearLogsMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: if (page.backend) page.backend.clear_logs() }
                        }
                        Rectangle {
                            width: 128; height: 34; radius: 10
                            color: clearDownloadsMouse.hovered ? theme.accentSoft : theme.cardAlt
                            border.width: 1; border.color: theme.border
                            Text { anchors.centerIn: parent; text: "清空下载记录"; color: theme.accentStrong; font.pixelSize: 12; font.family: theme.fontFamily }
                            MouseArea { id: clearDownloadsMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: if (page.backend) page.backend.clear_downloads() }
                        }
                    }
                }
            }

            Grid {
                width: parent.width
                columns: page.singleColumn ? 1 : 2
                columnSpacing: 16
                rowSpacing: 16
                Rectangle {
                    width: page.singleColumn ? parent.width : (parent.width - 16) / 2
                    height: 150
                    radius: 18
                    color: theme.card
                    border.width: 1
                    border.color: theme.border
                    Text { x: 20; y: 16; text: "外观"; color: theme.text; font.pixelSize: 14; font.weight: Font.Bold; font.family: theme.fontFamily }
                    Text {
                        x: 20; y: 44
                        width: parent.width - 40
                        text: "当前：" + (page.backend ? page.backend.appearanceMode : "System") + "（跟随系统会实时跟随系统主题；侧边栏底部切换并立即写入 gui_state.json）"
                        color: theme.muted
                        font.pixelSize: 12
                        font.family: theme.fontFamily
                        wrapMode: Text.WordWrap
                    }
                    Item {
                        x: 20; y: 96
                        width: parent.width - 40
                        height: 30
                        Text { anchors.left: parent.left; anchors.verticalCenter: parent.verticalCenter; text: "开机后自动在后台启动"; color: theme.text; font.pixelSize: 12; font.family: theme.fontFamily }
                        Rectangle {
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            width: 44; height: 25; radius: 13
                            color: page.backend && page.backend.autoStart ? theme.accent : theme.faint
                            Rectangle {
                                x: page.backend && page.backend.autoStart ? parent.width - 22 : 3
                                anchors.verticalCenter: parent.verticalCenter
                                width: 19; height: 19; radius: 10; color: "#ffffff"
                                Behavior on x { NumberAnimation { duration: 120 } }
                            }
                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: page.backend.toggle_autostart(!(page.backend && page.backend.autoStart))
                            }
                        }
                    }
                }
                Rectangle {
                    width: page.singleColumn ? parent.width : (parent.width - 16) / 2
                    height: 150
                    radius: 18
                    color: theme.card
                    border.width: 1
                    border.color: theme.border
                    Text { x: 20; y: 16; text: "关于与更新"; color: theme.text; font.pixelSize: 14; font.weight: Font.Bold; font.family: theme.fontFamily }
                    Text {
                        x: 20; y: 44
                        width: parent.width - 40
                        text: "Qt Quick/QML 前端 + 现有 Python 后端；当前版本 v" + (page.backend ? page.backend.appVersion : "—")
                        color: theme.muted
                        font.pixelSize: 12
                        font.family: theme.fontFamily
                    }
                    Text {
                        x: 20; y: 66
                        width: parent.width - 150
                        text: page.backend ? page.backend.updateMessage : ""
                        color: page.backend && page.backend.updateHasUpdate ? theme.success : theme.muted
                        font.pixelSize: 11
                        font.family: theme.fontFamily
                        wrapMode: Text.WordWrap
                    }
                    Rectangle {
                        x: 20
                        y: 118
                        width: parent.width - 160
                        height: 7
                        radius: 4
                        color: theme.cardAlt
                        border.width: 1
                        border.color: theme.border
                        visible: page.backend && (page.backend.updateState === "downloading" || page.backend.updateState === "cancelling" || page.backend.updateState === "ready")
                        Rectangle {
                            width: Math.max(2, (parent.width - 2) * (page.backend ? page.backend.updateProgress : 0) / 100)
                            height: 5
                            x: 1; y: 1
                            radius: 3
                            gradient: Gradient {
                                orientation: Gradient.Horizontal
                                GradientStop { position: 0.0; color: theme.accent }
                                GradientStop { position: 1.0; color: theme.teal }
                            }
                        }
                    }
                    Rectangle {
                        anchors.right: parent.right
                        anchors.rightMargin: 20
                        y: parent.height - 50
                        width: 124
                        height: 34
                        radius: 10
                        color: checkMouse.hovered ? theme.accentSoft : theme.cardAlt
                        border.width: 1
                        border.color: theme.border
                        opacity: page.backend && page.backend.updateButtonEnabled ? 1.0 : 0.6
                        Text {
                            anchors.centerIn: parent
                            width: parent.width - 12
                            elide: Text.ElideRight
                            horizontalAlignment: Text.AlignHCenter
                            text: page.backend ? page.backend.updateButtonText : "检查更新"
                            color: theme.accentStrong
                            font.pixelSize: 12
                            font.weight: Font.DemiBold
                            font.family: theme.fontFamily
                        }
                        MouseArea {
                            id: checkMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            enabled: !page.backend || page.backend.updateButtonEnabled
                            cursorShape: Qt.PointingHandCursor
                            onClicked: page.backend.primary_update_action()
                        }
                    }
                }
            }
        }
    }
}
