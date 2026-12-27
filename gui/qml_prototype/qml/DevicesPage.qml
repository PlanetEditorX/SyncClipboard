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
                        { label: "本地设备名", value: page.backend ? page.backend.localName : "—", colorKey: "teal" }
                    ]
                    Rectangle {
                        width: (parent.width - 32) / 3
                        height: 78
                        radius: 18
                        color: theme.card
                        border.width: 1
                        border.color: theme.border
                        Text {
                            x: 18
                            y: 16
                            text: modelData.label
                            color: theme.muted
                            font.pixelSize: 11
                            font.family: theme.fontFamily
                        }
                        Text {
                            x: 18
                            y: 38
                            text: String(modelData.value)
                            color: modelData.colorKey === "success" ? theme.success : (modelData.colorKey === "teal" ? theme.teal : theme.accentStrong)
                            font.pixelSize: modelData.colorKey === "accent" || modelData.colorKey === "success" ? 20 : 15
                            font.weight: Font.Bold
                            font.family: theme.fontFamily
                        }
                    }
                }
            }

            Rectangle {
                width: parent.width
                height: Math.max(180, deviceColumn.height + 24)
                radius: 18
                color: theme.card
                border.width: 1
                border.color: theme.border
                Column {
                    id: deviceColumn
                    x: 12
                    y: 12
                    width: parent.width - 24
                    spacing: 6
                    Repeater {
                        model: page.backend ? page.backend.devices : []
                        Rectangle {
                            width: deviceColumn.width
                            height: 60
                            radius: 12
                            color: devMouse.hovered ? theme.cardAlt : "transparent"
                            Rectangle {
                                x: 8
                                anchors.verticalCenter: parent.verticalCenter
                                width: 38
                                height: 38
                                radius: 12
                                color: index === 1 ? theme.tealSoft : (index === 2 ? theme.orangeSoft : theme.accentSoft)
                                Text {
                                    anchors.centerIn: parent
                                    text: modelData.avatar
                                    color: index === 1 ? theme.teal : (index === 2 ? theme.orange : theme.accentStrong)
                                    font.pixelSize: 13
                                    font.weight: Font.Bold
                                    font.family: theme.fontFamily
                                }
                            }
                            Column {
                                x: 58
                                anchors.verticalCenter: parent.verticalCenter
                                spacing: 2
                                Text { text: modelData.name; color: theme.text; font.pixelSize: 13; font.weight: Font.DemiBold; font.family: theme.fontFamily }
                                Text { text: modelData.meta; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily }
                            }
                            Rectangle {
                                anchors.right: parent.right
                                anchors.rightMargin: 12
                                anchors.verticalCenter: parent.verticalCenter
                                height: 24
                                width: 64
                                radius: 12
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
                            MouseArea { id: devMouse; anchors.fill: parent; hoverEnabled: true }
                        }
                    }
                    Text {
                        visible: !page.backend || page.backend.devices.length === 0
                        width: deviceColumn.width
                        height: 130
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

            Rectangle {
                width: parent.width
                height: 86
                radius: 18
                color: theme.cardAlt
                border.width: 1
                border.color: theme.border
                Text { x: 20; y: 16; text: "设备权限与能力协商（规划中）"; color: theme.text; font.pixelSize: 13; font.weight: Font.DemiBold; font.family: theme.fontFamily }
                Text {
                    x: 20; y: 42
                    width: parent.width - 40
                    text: "参考 NectarLink 的 Capability Matrix：后续可为每台设备单独控制文字 / 文件 / 目录共享权限，并显示当前连接具备的能力。原型阶段仅展示入口。"
                    color: theme.muted
                    font.pixelSize: 12
                    font.family: theme.fontFamily
                    wrapMode: Text.WordWrap
                }
            }
        }
    }
}
