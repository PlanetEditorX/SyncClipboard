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

            Row {
                width: parent.width
                spacing: 16
                Repeater {
                    model: [
                        { label: "已登记设备", value: page.backend ? page.backend.devices.length : 0, colorKey: "accent" },
                        { label: "在线设备", value: page.backend ? page.backend.devices.filter(function (d) { return d.online === true }).length : 0, colorKey: "success" },
                        { label: "黑名单", value: page.backend ? page.backend.devices.filter(function (d) { return d.blacklisted }).length : 0, colorKey: "orange" }
                    ]
                    Rectangle {
                        width: (parent.width - 32) / 3
                        height: 78
                        radius: 18
                        color: theme.card
                        border.width: 1
                        border.color: theme.border
                        Text { x: 18; y: 16; text: modelData.label; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily }
                        Text {
                            x: 18; y: 38
                            text: String(modelData.value)
                            color: modelData.colorKey === "success" ? theme.success : (modelData.colorKey === "orange" ? theme.orange : theme.accentStrong)
                            font.pixelSize: 20
                            font.weight: Font.Bold
                            font.family: theme.fontFamily
                        }
                    }
                }
            }

            Rectangle {
                width: parent.width
                height: Math.max(200, clientColumn.height + 96)
                radius: 18
                color: theme.card
                border.width: 1
                border.color: theme.border
                Text { x: 20; y: 18; text: "客户端管理"; color: theme.text; font.pixelSize: 14; font.weight: Font.Bold; font.family: theme.fontFamily }
                Text {
                    x: 112; y: 20
                    text: page.backend ? page.backend.clientsSummary : ""
                    color: theme.muted
                    font.pixelSize: 11
                    font.family: theme.fontFamily
                }
                Text {
                    anchors.right: parent.right; anchors.rightMargin: 20; y: 20
                    text: page.backend && page.backend.canManage
                          ? "移除只是清出派发列表；黑名单持久生效"
                          : "远端服务端只读（需到服务器本机操作）"
                    color: theme.muted
                    font.pixelSize: 11
                    font.family: theme.fontFamily
                }

                Column {
                    id: clientColumn
                    x: 12
                    y: 54
                    width: parent.width - 24
                    spacing: 6
                    Repeater {
                        model: page.backend ? page.backend.devices : []
                        Rectangle {
                            width: clientColumn.width
                            height: 78
                            radius: 12
                            color: "transparent"
                            Rectangle {
                                x: 8
                                anchors.verticalCenter: parent.verticalCenter
                                width: 38
                                height: 38
                                radius: 12
                                color: modelData.blacklisted ? theme.orangeSoft : (index === 1 ? theme.tealSoft : (index === 2 ? theme.orangeSoft : theme.accentSoft))
                                Text {
                                    anchors.centerIn: parent
                                    text: modelData.avatar
                                    color: modelData.blacklisted ? theme.orange : (index === 1 ? theme.teal : (index === 2 ? theme.orange : theme.accentStrong))
                                    font.pixelSize: 13
                                    font.weight: Font.Bold
                                    font.family: theme.fontFamily
                                }
                            }
                            Column {
                                x: 58
                                anchors.verticalCenter: parent.verticalCenter
                                width: parent.width - 58 - 286
                                spacing: 2
                                Row {
                                    spacing: 6
                                    Text { text: modelData.name; color: theme.text; font.pixelSize: 13; font.weight: Font.DemiBold; font.family: theme.fontFamily }
                                    Rectangle {
                                        visible: modelData.isServer
                                        height: 18; width: 38; radius: 9
                                        color: theme.accentSoft
                                        Text { anchors.centerIn: parent; text: "服务器"; color: theme.accentStrong; font.pixelSize: 9; font.weight: Font.DemiBold; font.family: theme.fontFamily }
                                    }
                                    Rectangle {
                                        visible: modelData.blacklisted
                                        height: 18; width: 46; radius: 9
                                        color: theme.orangeSoft
                                        Text { anchors.centerIn: parent; text: "已拉黑"; color: theme.orange; font.pixelSize: 9; font.weight: Font.DemiBold; font.family: theme.fontFamily }
                                    }
                                }
                                Text { width: parent.width; text: modelData.meta; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily; elide: Text.ElideRight }
                                Text {
                                    width: parent.width
                                    text: modelData.isServer
                                          ? ("本机服务器 · 上次连接 " + modelData.lastAliveText)
                                          : ("推送 " + modelData.pushTotal + " 次 · 成功 " + modelData.pushOk
                                             + " · 推送率 " + modelData.pushRateText + " · 上次连接 " + modelData.lastAliveText)
                                    color: theme.faint
                                    font.pixelSize: 11
                                    font.family: theme.fontFamily
                                    elide: Text.ElideRight
                                }
                            }
                            Row {
                                anchors.right: parent.right
                                anchors.rightMargin: 10
                                anchors.verticalCenter: parent.verticalCenter
                                spacing: 8
                                Rectangle {
                                    height: 30
                                    width: 64
                                    radius: 9
                                    color: modelData.statusKind === "on" ? theme.successSoft : theme.cardAlt
                                    border.width: modelData.statusKind === "on" ? 0 : 1
                                    border.color: theme.border
                                    Text {
                                        anchors.centerIn: parent
                                        text: modelData.status
                                        color: modelData.statusKind === "on" ? theme.success : (modelData.statusKind === "off" ? theme.danger : theme.muted)
                                        font.pixelSize: 11
                                        font.weight: Font.DemiBold
                                        font.family: theme.fontFamily
                                    }
                                }
                                Rectangle {
                                    width: 62
                                    height: 30
                                    radius: 9
                                    color: removeMouse.hovered ? theme.cardAlt : theme.card
                                    border.width: 1
                                    border.color: theme.border
                                    opacity: page.backend && page.backend.canManage ? 1.0 : 0.45
                                    Text { anchors.centerIn: parent; text: "移除"; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily }
                                    MouseArea {
                                        id: removeMouse
                                        anchors.fill: parent
                                        enabled: page.backend && page.backend.canManage
                                        hoverEnabled: true
                                        cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                                        onClicked: page.backend.remove_client(modelData.name)
                                    }
                                }
                                Rectangle {
                                    width: 88
                                    height: 30
                                    radius: 9
                                    color: modelData.blacklisted
                                           ? (blockMouse.hovered ? theme.successSoft : theme.card)
                                           : (blockMouse.hovered ? theme.orangeSoft : theme.card)
                                    border.width: 1
                                    border.color: modelData.blacklisted ? theme.success : theme.border
                                    opacity: page.backend && page.backend.canManage ? 1.0 : 0.45
                                    Text {
                                        anchors.centerIn: parent
                                        text: modelData.actionLabel
                                        color: modelData.blacklisted ? theme.success : theme.muted
                                        font.pixelSize: 11
                                        font.family: theme.fontFamily
                                    }
                                    MouseArea {
                                        id: blockMouse
                                        anchors.fill: parent
                                        enabled: page.backend && page.backend.canManage
                                        hoverEnabled: true
                                        cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                                        onClicked: page.backend.set_blacklist(modelData.name, !modelData.blacklisted)
                                    }
                                }
                            }
                        }
                    }
                    Text {
                        visible: !page.backend || page.backend.devices.length === 0
                        width: clientColumn.width
                        height: 120
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                        text: "服务端还没有登记设备；启动客户端或手机连接后会自动出现"
                        color: theme.muted
                        font.pixelSize: 12
                        font.family: theme.fontFamily
                        wrapMode: Text.WordWrap
                    }
                }
            }

        }
    }
}
