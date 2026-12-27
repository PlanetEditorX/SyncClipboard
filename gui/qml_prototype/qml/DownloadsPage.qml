import QtQuick

Item {
    id: page
    property QtObject theme
    property var backend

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
                height: 72
                radius: 18
                color: theme.card
                border.width: 1
                border.color: theme.border
                Text {
                    x: 20
                    anchors.verticalCenter: parent.verticalCenter
                    text: page.backend ? page.backend.downloadSummary : "暂无下载记录"
                    color: theme.text
                    font.pixelSize: 13
                    font.weight: Font.DemiBold
                    font.family: theme.fontFamily
                }
                Text {
                    anchors.right: refreshRect.left
                    anchors.rightMargin: 14
                    anchors.verticalCenter: parent.verticalCenter
                    text: page.backend && page.backend.fileAlive ? "本机文件服务在线 · 每 5 秒自动刷新" : "本机文件服务未运行（启动客户端后可查看）"
                    color: page.backend && page.backend.fileAlive ? theme.success : theme.muted
                    font.pixelSize: 11
                    font.family: theme.fontFamily
                }
                Rectangle {
                    id: refreshRect
                    anchors.right: parent.right
                    anchors.rightMargin: 20
                    anchors.verticalCenter: parent.verticalCenter
                    width: 88
                    height: 36
                    radius: 10
                    color: refreshMouse.hovered ? theme.accentSoft : theme.cardAlt
                    border.width: 1
                    border.color: theme.border
                    Text { anchors.centerIn: parent; text: "立即刷新"; color: theme.accentStrong; font.pixelSize: 12; font.weight: Font.DemiBold; font.family: theme.fontFamily }
                    MouseArea { id: refreshMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: page.backend.refresh() }
                }
            }

            Rectangle {
                width: parent.width
                height: Math.max(150, sessionColumn.height + 70)
                radius: 18
                color: theme.card
                border.width: 1
                border.color: theme.border
                Text { x: 20; y: 18; text: "传输会话"; color: theme.text; font.pixelSize: 14; font.weight: Font.Bold; font.family: theme.fontFamily }
                Text { anchors.right: parent.right; anchors.rightMargin: 20; y: 19; text: "已发字节 / 共享总大小 / 进度 / 状态"; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily }
                Column {
                    id: sessionColumn
                    x: 14
                    y: 52
                    width: parent.width - 28
                    spacing: 6
                    Repeater {
                        model: page.backend ? page.backend.downloadSessions : []
                        Rectangle {
                            width: sessionColumn.width
                            height: 72
                            radius: 12
                            color: theme.cardAlt
                            border.width: 1
                            border.color: theme.border
                            Rectangle {
                                x: 10
                                anchors.verticalCenter: parent.verticalCenter
                                width: 34; height: 34; radius: 10
                                color: modelData.kind === "folder" ? theme.tealSoft : theme.accentSoft
                                Text { anchors.centerIn: parent; text: modelData.kind === "folder" ? "▧" : "▤"; color: modelData.kind === "folder" ? theme.teal : theme.accentStrong; font.pixelSize: 14; font.family: theme.fontFamily }
                            }
                            Column {
                                x: 54; y: 10
                                width: parent.width - 180
                                spacing: 3
                                Row {
                                    spacing: 8
                                    Text { text: modelData.name; color: theme.text; font.pixelSize: 13; font.weight: Font.DemiBold; font.family: theme.fontFamily }
                                    Rectangle {
                                        height: 18; width: 40; radius: 9
                                        color: theme.card
                                        border.width: 1; border.color: theme.border
                                        Text { anchors.centerIn: parent; text: modelData.kindLabel; color: theme.muted; font.pixelSize: 10; font.family: theme.fontFamily }
                                    }
                                }
                                Text { width: parent.width; text: modelData.client; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily; elide: Text.ElideRight }
                                Rectangle {
                                    width: parent.width
                                    height: 6
                                    radius: 3
                                    color: theme.card
                                    border.width: 1
                                    border.color: theme.border
                                    Rectangle {
                                        width: Math.max(2, (parent.width - 2) * modelData.percent / 100)
                                        height: 4
                                        x: 1; y: 1
                                        radius: 2
                                        gradient: Gradient {
                                            orientation: Gradient.Horizontal
                                            GradientStop { position: 0.0; color: theme.accent }
                                            GradientStop { position: 1.0; color: theme.teal }
                                        }
                                    }
                                }
                            }
                            Row {
                                anchors.right: parent.right
                                anchors.rightMargin: 12
                                anchors.verticalCenter: parent.verticalCenter
                                spacing: 12
                                Column {
                                    spacing: 4
                                    Text { anchors.right: parent.right; text: modelData.percent + "%"; color: theme.text; font.pixelSize: 13; font.weight: Font.Bold; font.family: theme.fontFamily }
                                    Text { anchors.right: parent.right; text: modelData.sentText; color: theme.muted; font.pixelSize: 10; font.family: theme.fontFamily }
                                    Rectangle {
                                        anchors.right: parent.right
                                        height: 20; width: stateText.implicitWidth + 16; radius: 10
                                        color: modelData.state === "completed" ? theme.successSoft : theme.accentSoft
                                        Text { id: stateText; anchors.centerIn: parent; text: modelData.stateLabel; color: modelData.state === "completed" ? theme.success : theme.accentStrong; font.pixelSize: 10; font.weight: Font.DemiBold; font.family: theme.fontFamily }
                                    }
                                }
                                Rectangle {
                                    width: 76; height: 30; radius: 9
                                    color: cancelMouse.hovered ? theme.orangeSoft : theme.card
                                    border.width: 1
                                    border.color: cancelMouse.hovered ? theme.orange : theme.border
                                    Text {
                                        anchors.centerIn: parent
                                        text: modelData.state === "completed" ? "取消共享" : "取消传输"
                                        color: theme.muted
                                        font.pixelSize: 11
                                        font.family: theme.fontFamily
                                    }
                                    MouseArea {
                                        id: cancelMouse
                                        anchors.fill: parent
                                        hoverEnabled: true
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: page.backend.cancel_download(modelData.fileId, modelData.client)
                                    }
                                }
                            }
                        }
                    }
                    Text {
                        visible: !page.backend || page.backend.downloadSessions.length === 0
                        width: sessionColumn.width
                        height: 100
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                        text: "当前没有传输中的共享；在电脑上复制文件后，接收端开始拉取会出现在这里"
                        color: theme.muted
                        font.pixelSize: 12
                        font.family: theme.fontFamily
                        wrapMode: Text.WordWrap
                    }
                }
            }

            Rectangle {
                width: parent.width
                height: Math.max(160, eventColumn.height + 70)
                radius: 18
                color: theme.card
                border.width: 1
                border.color: theme.border
                Text { x: 20; y: 18; text: "最近事件"; color: theme.text; font.pixelSize: 14; font.weight: Font.Bold; font.family: theme.fontFamily }
                Text { anchors.right: parent.right; anchors.rightMargin: 20; y: 19; text: "记录只留在客户端内存，重启后清空，原文件不会删除"; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily }
                Column {
                    id: eventColumn
                    x: 14
                    y: 52
                    width: parent.width - 28
                    spacing: 4
                    Repeater {
                        model: page.backend ? page.backend.downloadEvents : []
                        Rectangle {
                            width: eventColumn.width
                            height: 56
                            radius: 12
                            color: eventMouse.hovered ? theme.cardAlt : "transparent"
                            Rectangle {
                                x: 10
                                anchors.verticalCenter: parent.verticalCenter
                                height: 22
                                width: 68
                                radius: 11
                                color: modelData.event === "completed" ? theme.successSoft : (modelData.event === "interrupted" || modelData.event === "blocked" || modelData.event === "manual_cancel" ? theme.orangeSoft : theme.accentSoft)
                                Text {
                                    anchors.centerIn: parent
                                    text: modelData.eventLabel
                                    color: modelData.event === "completed" ? theme.success : (modelData.event === "interrupted" || modelData.event === "blocked" || modelData.event === "manual_cancel" ? theme.orange : theme.accentStrong)
                                    font.pixelSize: 10
                                    font.weight: Font.DemiBold
                                    font.family: theme.fontFamily
                                }
                            }
                            Column {
                                x: 90
                                anchors.verticalCenter: parent.verticalCenter
                                width: parent.width - 250
                                spacing: 2
                                Text { width: parent.width; text: modelData.name; color: theme.text; font.pixelSize: 12; font.weight: Font.Medium; font.family: theme.fontFamily; elide: Text.ElideRight }
                                Text { width: parent.width; text: modelData.detail + " · " + modelData.client; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily; elide: Text.ElideRight }
                            }
                            Text {
                                anchors.right: parent.right
                                anchors.rightMargin: 12
                                anchors.verticalCenter: parent.verticalCenter
                                text: modelData.time
                                color: theme.faint
                                font.pixelSize: 11
                                font.family: theme.fontFamily
                            }
                            MouseArea { id: eventMouse; anchors.fill: parent; hoverEnabled: true }
                        }
                    }
                    Text {
                        visible: !page.backend || page.backend.downloadEvents.length === 0
                        width: eventColumn.width
                        height: 90
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                        text: "暂无下载事件"
                        color: theme.muted
                        font.pixelSize: 12
                        font.family: theme.fontFamily
                    }
                }
            }
        }
    }
}
