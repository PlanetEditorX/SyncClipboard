import QtQuick

Item {
    id: page
    property QtObject theme
    property var backend
    property bool singleColumn: false
    property bool edited: false
    property bool draftFolderEnabled: true
    property string draftFolderGb: "10"
    property string draftFolderCount: "3000"
    property string draftConfirmTimeout: "15"
    property string draftTtl: "30"
    property string draftDownloadLimit: "1"
    property bool draftNotify: true

    property bool dirty: edited || (backend ? backend.syncDirty : false)

    function reloadDrafts() {
        if (!backend) return
        draftFolderEnabled = backend.folderSyncEnabled
        draftFolderGb = backend.folderZipConfirmGb
        draftFolderCount = backend.folderFileCountConfirm
        draftConfirmTimeout = backend.folderConfirmTimeoutSeconds
        draftTtl = backend.fileShareTtlMinutes
        draftDownloadLimit = backend.shareDownloadLimit
        draftNotify = backend.notifyRemotePush
    }

    function historySummary(entry) {
        if (entry.error) return "同步失败：" + entry.error
        var parts = []
        if (entry.pushed) parts.push("上传 " + entry.pushed)
        if (entry.pulled) parts.push("下载 " + entry.pulled)
        if (entry.renamed) parts.push("重命名 " + entry.renamed)
        if (entry.deleted_local) parts.push("移入回收站 " + entry.deleted_local)
        if (entry.deleted_remote) parts.push("删除远端 " + entry.deleted_remote)
        if (entry.conflicts) parts.push("冲突 " + entry.conflicts)
        return parts.join(" / ") || "已同步"
    }

    function historyActionLabel(action) {
        var labels = {
            upload: "上传",
            download: "下载",
            rename: "重命名",
            copy: "复制改名",
            delete_local: "移入回收站",
            delete_remote: "删除远端",
            conflict: "冲突副本"
        }
        return labels[action] || action
    }

    function historyItemsText(entry) {
        var items = entry.items || []
        var parts = []
        var limit = Math.min(items.length, 3)
        for (var i = 0; i < limit; i++) {
            var it = items[i]
            var text = historyActionLabel(it.action) + " " + (it.path || "")
            if (it.new_path) text += " -> " + it.new_path
            parts.push(text)
        }
        if (items.length > limit) parts.push("等 " + items.length + " 项")
        if (entry.items_truncated) parts.push("（仅显示前 200 项）")
        return parts.join("；")
    }

    function saveSync() {
        if (!backend) return
        var ok = backend.save_sync_settings(
            backend.textMode, backend.fileMode, draftFolderEnabled,
            draftFolderGb, draftFolderCount, draftConfirmTimeout,
            draftTtl, draftDownloadLimit, draftNotify
        )
        if (ok) {
            page.edited = false
            page.reloadDrafts()
        }
    }

    onBackendChanged: if (backend && !edited) reloadDrafts()
    Component.onCompleted: reloadDrafts()
    Connections {
        target: page.backend
        function onChanged() {
            if (!page.edited) page.reloadDrafts()
        }
    }

    component ModeRow: Item {
        id: modeRow
        property string label: ""
        property string hint: ""
        property string current: "both"
        property string modeKind: "text"
        width: parent ? parent.width : 400
        height: 62
        Column {
            anchors.verticalCenter: parent.verticalCenter
            spacing: 2
            Text { text: modeRow.label; color: theme.text; font.pixelSize: 13; font.weight: Font.DemiBold; font.family: theme.fontFamily }
            Text { text: modeRow.hint; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily }
        }
        Rectangle {
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            width: 232
            height: 34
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
                        width: 73
                        height: 28
                        radius: 7
                        color: modeRow.current === modelData.value ? theme.accent : "transparent"
                        Text {
                            anchors.centerIn: parent
                            text: modelData.label
                            color: modeRow.current === modelData.value ? (theme.dark ? "#0a1220" : "#ffffff") : theme.muted
                            font.pixelSize: 12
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

    component ToggleRow: Item {
        id: toggleRow
        property string label: ""
        property string hint: ""
        property bool checked: false
        signal toggled(bool value)
        width: parent ? parent.width : 300
        height: 54
        Column {
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width - 64
            spacing: 2
            Text { text: toggleRow.label; color: theme.text; font.pixelSize: 13; font.weight: Font.DemiBold; font.family: theme.fontFamily }
            Text { text: toggleRow.hint; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily; wrapMode: Text.WordWrap }
        }
        Rectangle {
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            width: 44
            height: 25
            radius: 13
            color: toggleRow.checked ? theme.accent : theme.faint
            Rectangle {
                x: toggleRow.checked ? parent.width - 22 : 3
                anchors.verticalCenter: parent.verticalCenter
                width: 19
                height: 19
                radius: 10
                color: "#ffffff"
                Behavior on x { NumberAnimation { duration: 120 } }
            }
            MouseArea {
                anchors.fill: parent
                cursorShape: Qt.PointingHandCursor
                onClicked: {
                    page.edited = true
                    toggleRow.toggled(!toggleRow.checked)
                }
            }
        }
    }

    component NumberField: Column {
        id: numberField
        property string label: ""
        property string unit: ""
        property string value: ""
        property bool missing: false
        signal editedText(string text)
        width: parent ? parent.width : 140
        spacing: 5
        Text { text: numberField.label; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily }
        Rectangle {
            width: parent.width
            height: 38
            radius: 10
            color: theme.cardAlt
            border.width: 1
            border.color: input.activeFocus ? theme.accent : theme.border
            TextInput {
                id: input
                anchors.fill: parent
                anchors.leftMargin: 10
                anchors.rightMargin: 34
                verticalAlignment: TextInput.AlignVCenter
                color: theme.text
                selectionColor: theme.accent
                selectedTextColor: "#ffffff"
                font.pixelSize: 12
                font.family: theme.fontFamily
                text: numberField.value
                clip: true
                selectByMouse: true
                onTextChanged: {
                    if (text !== numberField.value) numberField.editedText(text)
                }
            }
            Text {
                anchors.right: parent.right
                anchors.rightMargin: 10
                anchors.verticalCenter: parent.verticalCenter
                text: numberField.unit
                color: theme.faint
                font.pixelSize: 11
                font.family: theme.fontFamily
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
                height: 248
                radius: 18
                color: theme.card
                border.width: 1
                border.color: theme.border
                Text { x: 20; y: 18; text: "同步控制"; color: theme.text; font.pixelSize: 14; font.weight: Font.Bold; font.family: theme.fontFamily }
                Text {
                    anchors.right: parent.right; anchors.rightMargin: 20; y: 19
                    text: page.dirty ? "有未保存修改" : "修改后点「保存并应用」，重启客户端生效"
                    color: page.dirty ? theme.orange : theme.muted
                    font.pixelSize: 11; font.family: theme.fontFamily
                }
                Column {
                    x: 20
                    y: 54
                    width: parent.width - 40
                    spacing: 4
                    ModeRow {
                        label: "文字同步"
                        hint: "只接收时本机不再上传剪贴板；只发送时不写回远端文字"
                        current: page.backend ? page.backend.textMode : "both"
                        modeKind: "text"
                        width: parent.width
                    }
                    Rectangle { width: parent.width; height: 1; color: theme.border }
                    ModeRow {
                        label: "文件同步"
                        hint: "只发送时不再提示远端发布的文件；只接收时不再共享本地文件"
                        current: page.backend ? page.backend.fileMode : "both"
                        modeKind: "file"
                        width: parent.width
                    }
                }
                Row {
                    x: 20
                    y: parent.height - 50
                    width: parent.width - 40
                    spacing: 12
                    Text {
                        width: parent.width - 156
                        anchors.verticalCenter: parent.verticalCenter
                        text: "同步方向与下方阈值会一起写入 client_config.json；存活时间同时写入服务端配置。"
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
                        MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: page.saveSync() }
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
                    height: 182
                    radius: 18
                    color: theme.card
                    border.width: 1
                    border.color: theme.border
                    Text { x: 20; y: 16; text: "目录与阈值"; color: theme.text; font.pixelSize: 14; font.weight: Font.Bold; font.family: theme.fontFamily }
                    ToggleRow {
                        x: 20; y: 46
                        width: parent.width - 40
                        label: "同步复制的文件夹"
                        hint: "关闭后复制文件夹不会被同步"
                        checked: page.draftFolderEnabled
                        onToggled: function (value) { page.draftFolderEnabled = value }
                    }
                    Row {
                        x: 20; y: 112
                        width: parent.width - 40
                        spacing: 12
                        NumberField {
                            width: (parent.width - 24) / 3
                            label: "目录大小阈值"; unit: "GB"
                            value: page.draftFolderGb
                            onEditedText: function (text) { page.draftFolderGb = text; page.edited = true }
                        }
                        NumberField {
                            width: (parent.width - 24) / 3
                            label: "目录文件数阈值"; unit: "个"
                            value: page.draftFolderCount
                            onEditedText: function (text) { page.draftFolderCount = text; page.edited = true }
                        }
                        NumberField {
                            width: (parent.width - 24) / 3
                            label: "确认弹窗时长"; unit: "秒"
                            value: page.draftConfirmTimeout
                            onEditedText: function (text) { page.draftConfirmTimeout = text; page.edited = true }
                        }
                    }
                }
                Rectangle {
                    width: page.singleColumn ? parent.width : (parent.width - 16) / 2
                    height: 182
                    radius: 18
                    color: theme.card
                    border.width: 1
                    border.color: theme.border
                    Text { x: 20; y: 16; text: "共享与安全"; color: theme.text; font.pixelSize: 14; font.weight: Font.Bold; font.family: theme.fontFamily }
                    ToggleRow {
                        x: 20; y: 46
                        width: parent.width - 40
                        label: "服务器派发时也弹通知"
                        hint: "关闭后仍然同步，只是不弹窗"
                        checked: page.draftNotify
                        onToggled: function (value) { page.draftNotify = value }
                    }
                    Row {
                        x: 20; y: 112
                        width: parent.width - 40
                        spacing: 12
                        NumberField {
                            width: (parent.width - 12) / 2
                            label: "共享存活时间"; unit: "分钟"
                            value: page.draftTtl
                            onEditedText: function (text) { page.draftTtl = text; page.edited = true }
                        }
                        NumberField {
                            width: (parent.width - 12) / 2
                            label: "可下载次数（0 不限制）"; unit: "次"
                            value: page.draftDownloadLimit
                            onEditedText: function (text) { page.draftDownloadLimit = text; page.edited = true }
                        }
                    }
                }
            }

            Rectangle {
                width: parent.width
                height: folderCard.height + 32
                radius: 18
                color: theme.card
                border.width: 1
                border.color: theme.border
                Column {
                    id: folderCard
                    x: 20
                    y: 16
                    width: parent.width - 40
                    spacing: 10
                    Item {
                        width: parent.width
                        height: 20
                        Text {
                            anchors.left: parent.left
                            anchors.verticalCenter: parent.verticalCenter
                            text: "持续同步目录"
                            color: theme.text
                            font.pixelSize: 14
                            font.weight: Font.Bold
                            font.family: theme.fontFamily
                        }
                        Text {
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            text: "客户端自动同步增改，同时修改生成冲突副本"
                            color: theme.muted
                            font.pixelSize: 11
                            font.family: theme.fontFamily
                        }
                    }
                    Text {
                        visible: (page.backend ? page.backend.syncedFolders.length : 0) === 0
                        width: parent.width
                        text: "还没有持续同步目录。创建后把目录 ID 告诉另一台电脑，对方选择本地目录并输入 ID 即可双向同步；删除默认不传播。"
                        color: theme.muted
                        font.pixelSize: 11
                        font.family: theme.fontFamily
                        wrapMode: Text.WordWrap
                    }
                    Repeater {
                        model: page.backend ? page.backend.syncedFolders : []
                        Rectangle {
                            width: folderCard.width
                            height: modelData.state === "syncing" ? 86 : 68
                            radius: 12
                            color: theme.cardAlt
                            border.width: 1
                            border.color: theme.border
                            Column {
                                x: 12
                                width: parent.width - 378
                                anchors.verticalCenter: parent.verticalCenter
                                spacing: 3
                                Row {
                                    spacing: 8
                                    Text {
                                        text: modelData.name || modelData.folder_id
                                        color: theme.text
                                        font.pixelSize: 12
                                        font.weight: Font.DemiBold
                                        font.family: theme.fontFamily
                                        elide: Text.ElideRight
                                        width: Math.min(implicitWidth, 240)
                                    }
                                    Text {
                                        text: {
                                            var st = modelData.state || "idle"
                                            if (st === "syncing") return "同步中…"
                                            if (st === "error") return "出错：" + (modelData.lastError || "未知")
                                            if (st === "paused") return "已暂停"
                                            if (modelData.lastSyncAt) {
                                                return "已同步 · " + modelData.lastSyncAt +
                                                    (modelData.conflicts > 0 ? " · 冲突 " + modelData.conflicts : "")
                                            }
                                            return "等待同步"
                                        }
                                        color: (modelData.state === "error") ? theme.orange
                                            : (modelData.state === "syncing" ? theme.accent : theme.muted)
                                        font.pixelSize: 11
                                        font.family: theme.fontFamily
                                    }
                                }
                                Text {
                                    width: parent.width
                                    text: modelData.path
                                    color: theme.muted
                                    font.pixelSize: 10
                                    font.family: theme.fontFamily
                                    elide: Text.ElideMiddle
                                }
                                Text {
                                    visible: modelData.state === "syncing" &&
                                        (modelData.progressText || "").length > 0
                                    width: parent.width
                                    text: modelData.progressText || ""
                                    color: theme.accentStrong
                                    font.pixelSize: 10
                                    font.family: theme.fontFamily
                                    elide: Text.ElideMiddle
                                }
                                Row {
                                    spacing: 6
                                    Text {
                                        width: Math.min(implicitWidth, parent.parent.width - copyIdButton.width - 6)
                                        text: "ID: " + modelData.folder_id
                                        color: theme.muted
                                        font.pixelSize: 10
                                        font.family: theme.fontFamily
                                        elide: Text.ElideMiddle
                                        anchors.verticalCenter: parent.verticalCenter
                                    }
                                    Rectangle {
                                        id: copyIdButton
                                        width: 54
                                        height: 20
                                        radius: 6
                                        color: theme.card
                                        border.width: 1
                                        border.color: theme.border
                                        anchors.verticalCenter: parent.verticalCenter
                                        Text {
                                            anchors.centerIn: parent
                                            text: "复制 ID"
                                            color: theme.text
                                            font.pixelSize: 10
                                            font.family: theme.fontFamily
                                        }
                                        MouseArea {
                                            anchors.fill: parent
                                            cursorShape: Qt.PointingHandCursor
                                            onClicked: if (page.backend) page.backend.copy_text(modelData.folder_id)
                                        }
                                    }
                                }
                            }
                            Row {
                                anchors.right: parent.right
                                anchors.rightMargin: 10
                                anchors.verticalCenter: parent.verticalCenter
                                spacing: 6
                                Rectangle {
                                    width: 64; height: 28; radius: 8
                                    color: theme.card
                                    border.width: 1; border.color: theme.border
                                    Text { anchors.centerIn: parent; text: "立即同步"; color: theme.text; font.pixelSize: 10; font.family: theme.fontFamily }
                                    MouseArea {
                                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                        onClicked: if (page.backend) page.backend.sync_folder_now(modelData.folder_id)
                                    }
                                }
                                Rectangle {
                                    width: 64; height: 28; radius: 8
                                    color: theme.card
                                    border.width: 1; border.color: theme.border
                                    Text { anchors.centerIn: parent; text: modelData.sync_deletes ? "删传播:开" : "删传播:关"; color: modelData.sync_deletes ? theme.orange : theme.muted; font.pixelSize: 10; font.family: theme.fontFamily }
                                    MouseArea {
                                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                        onClicked: if (page.backend) page.backend.set_folder_sync_deletes(modelData.folder_id, !modelData.sync_deletes)
                                    }
                                }
                                Rectangle {
                                    width: 72; height: 28; radius: 8
                                    color: theme.card
                                    border.width: 1; border.color: theme.border
                                    Text { anchors.centerIn: parent; text: modelData.directionLabel || "双向"; color: theme.accentStrong; font.pixelSize: 10; font.family: theme.fontFamily }
                                    MouseArea {
                                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                        onClicked: {
                                            if (!page.backend) return
                                            var next = modelData.direction === "both" ? "upload"
                                                : (modelData.direction === "upload" ? "download" : "both")
                                            page.backend.set_folder_sync_direction(modelData.folder_id, next)
                                        }
                                    }
                                }
                                Rectangle {
                                    width: 52; height: 28; radius: 8
                                    color: theme.card
                                    border.width: 1; border.color: theme.border
                                    Text { anchors.centerIn: parent; text: modelData.enabled ? "暂停" : "启用"; color: theme.text; font.pixelSize: 10; font.family: theme.fontFamily }
                                    MouseArea {
                                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                        onClicked: if (page.backend) page.backend.toggle_folder_sync(modelData.folder_id, !modelData.enabled)
                                    }
                                }
                                Rectangle {
                                    width: 52; height: 28; radius: 8
                                    color: theme.card
                                    border.width: 1; border.color: theme.border
                                    Text { anchors.centerIn: parent; text: "移除"; color: theme.danger; font.pixelSize: 10; font.family: theme.fontFamily }
                                    MouseArea {
                                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                        onClicked: if (page.backend) page.backend.remove_folder_sync(modelData.folder_id)
                                    }
                                }
                            }
                        }
                    }
                    Row {
                        width: parent.width
                        spacing: 10
                        Rectangle {
                            width: 220; height: 36; radius: 10
                            color: theme.cardAlt; border.width: 1; border.color: theme.border
                            TextInput {
                                id: newFolderName
                                anchors.fill: parent
                                anchors.leftMargin: 10
                                verticalAlignment: TextInput.AlignVCenter
                                color: theme.text
                                selectionColor: theme.accent
                                selectedTextColor: "#ffffff"
                                font.pixelSize: 11
                                font.family: theme.fontFamily
                                clip: true
                                selectByMouse: true
                                Text {
                                    anchors.verticalCenter: parent.verticalCenter
                                    visible: newFolderName.text.length === 0
                                    text: "目录名称（可选）"
                                    color: theme.faint
                                    font.pixelSize: 11
                                    font.family: theme.fontFamily
                                }
                            }
                        }
                        Rectangle {
                            width: 132; height: 36; radius: 10
                            color: theme.accent
                            Text { anchors.centerIn: parent; text: "创建并选择目录"; color: "#ffffff"; font.pixelSize: 11; font.weight: Font.DemiBold; font.family: theme.fontFamily }
                            MouseArea {
                                anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                onClicked: {
                                    if (!backend) return
                                    var path = backend.choose_folder_sync_directory()
                                    if (path) backend.create_folder_sync(newFolderName.text, path)
                                }
                            }
                        }
                    }
                    Text {
                        visible: (page.backend ? page.backend.folderSyncHistory.length : 0) > 0
                        text: "最近同步记录"
                        color: theme.text
                        font.pixelSize: 12
                        font.weight: Font.DemiBold
                        font.family: theme.fontFamily
                    }
                    Repeater {
                        model: page.backend ? page.backend.folderSyncHistory.slice(0, 8) : []
                        Rectangle {
                            width: folderCard.width
                            height: 40
                            radius: 10
                            color: theme.cardAlt
                            border.width: 1
                            border.color: theme.border
                            Column {
                                x: 12
                                width: parent.width - 24
                                anchors.verticalCenter: parent.verticalCenter
                                spacing: 2
                                Text {
                                    width: parent.width
                                    elide: Text.ElideRight
                                    text: (modelData.time || "") + " · " +
                                        (modelData.name || modelData.folder_id || "") + " · " +
                                        page.historySummary(modelData)
                                    color: modelData.error ? theme.orange : theme.text
                                    font.pixelSize: 11
                                    font.family: theme.fontFamily
                                }
                                Text {
                                    width: parent.width
                                    elide: Text.ElideRight
                                    text: page.historyItemsText(modelData)
                                    color: theme.muted
                                    font.pixelSize: 10
                                    font.family: theme.fontFamily
                                }
                            }
                        }
                    }
                    Row {
                        width: parent.width
                        spacing: 10
                        Rectangle {
                            width: 220; height: 36; radius: 10
                            color: theme.cardAlt; border.width: 1; border.color: theme.border
                            TextInput {
                                id: joinFolderId
                                anchors.fill: parent
                                anchors.leftMargin: 10
                                verticalAlignment: TextInput.AlignVCenter
                                color: theme.text
                                selectionColor: theme.accent
                                selectedTextColor: "#ffffff"
                                font.pixelSize: 11
                                font.family: theme.fontFamily
                                clip: true
                                selectByMouse: true
                                Text {
                                    anchors.verticalCenter: parent.verticalCenter
                                    visible: joinFolderId.text.length === 0
                                    text: "对方的同步目录 ID（fs_…）"
                                    color: theme.faint
                                    font.pixelSize: 11
                                    font.family: theme.fontFamily
                                }
                            }
                        }
                        Rectangle {
                            width: 132; height: 36; radius: 10
                            color: theme.cardAlt
                            border.width: 1; border.color: theme.border
                            Text { anchors.centerIn: parent; text: "加入并选择目录"; color: theme.text; font.pixelSize: 11; font.weight: Font.DemiBold; font.family: theme.fontFamily }
                            MouseArea {
                                anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                onClicked: {
                                    if (!backend) return
                                    var path = backend.choose_folder_sync_directory()
                                    if (path) backend.join_folder_sync(joinFolderId.text, path)
                                }
                            }
                        }
                    }
                }
            }

            Rectangle {
                width: parent.width
                height: 64
                radius: 18
                color: theme.cardAlt
                border.width: 1
                border.color: theme.border
                Text { x: 20; y: 14; text: "离线发送队列与同步历史"; color: theme.text; font.pixelSize: 13; font.weight: Font.DemiBold; font.family: theme.fontFamily }
                Text {
                    x: 20; y: 37
                    width: parent.width - 40
                    text: "服务器不可达时文本进入本地队列（当前 " + (page.backend ? page.backend.outboxCount : 0) + " 条），恢复后按顺序补发；验证码与密码类内容不写入历史。"
                    color: theme.muted
                    font.pixelSize: 11
                    font.family: theme.fontFamily
                    wrapMode: Text.WordWrap
                }
            }
        }
    }
}
