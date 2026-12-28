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
