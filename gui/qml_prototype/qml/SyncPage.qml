import QtQuick

Item {
    id: page
    property QtObject theme
    property var backend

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
                    text: page.backend && page.backend.syncDirty ? "有未保存修改" : "修改后点「保存并应用」，重启客户端生效"
                    color: page.backend && page.backend.syncDirty ? theme.orange : theme.muted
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
                        text: "同步方向会写入 client_config.json，其余阈值与开关沿用当前配置值。"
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
                        MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: page.backend.save_sync_settings() }
                    }
                }
            }

            Row {
                width: parent.width
                spacing: 16
                Rectangle {
                    width: (parent.width - 16) / 2
                    height: 156
                    radius: 18
                    color: theme.card
                    border.width: 1
                    border.color: theme.border
                    Text { x: 20; y: 16; text: "目录与阈值"; color: theme.text; font.pixelSize: 14; font.weight: Font.Bold; font.family: theme.fontFamily }
                    Column {
                        x: 20; y: 46
                        width: parent.width - 40
                        spacing: 8
                        Repeater {
                            model: [
                                { label: "同步复制的文件夹", value: "开启" },
                                { label: "目录大小阈值", value: "10 GB" },
                                { label: "目录文件数阈值", value: "3000 个" },
                                { label: "目录超限确认时长", value: "15 秒" }
                            ]
                            Row {
                                width: parent.width
                                Text { width: 170; text: modelData.label; color: theme.muted; font.pixelSize: 12; font.family: theme.fontFamily }
                                Text { text: modelData.value; color: theme.text; font.pixelSize: 12; font.weight: Font.DemiBold; font.family: theme.fontFamily }
                            }
                        }
                    }
                }
                Rectangle {
                    width: (parent.width - 16) / 2
                    height: 156
                    radius: 18
                    color: theme.card
                    border.width: 1
                    border.color: theme.border
                    Text { x: 20; y: 16; text: "共享与安全"; color: theme.text; font.pixelSize: 14; font.weight: Font.Bold; font.family: theme.fontFamily }
                    Column {
                        x: 20; y: 46
                        width: parent.width - 40
                        spacing: 8
                        Repeater {
                            model: [
                                { label: "共享存活时间", value: "30 分钟" },
                                { label: "下载完成后自动取消共享", value: "开启（1 次）" },
                                { label: "服务器派发时也弹通知", value: "开启" },
                                { label: "上传校验 / 续传", value: "SHA-256 · Content-Range" }
                            ]
                            Row {
                                width: parent.width
                                Text { width: 190; text: modelData.label; color: theme.muted; font.pixelSize: 12; font.family: theme.fontFamily }
                                Text { text: modelData.value; color: theme.text; font.pixelSize: 12; font.weight: Font.DemiBold; font.family: theme.fontFamily }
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
