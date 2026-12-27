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
                height: 270
                radius: 18
                color: theme.card
                border.width: 1
                border.color: theme.border
                Text { x: 20; y: 18; text: "连接设置"; color: theme.text; font.pixelSize: 14; font.weight: Font.Bold; font.family: theme.fontFamily }
                Text { anchors.right: parent.right; anchors.rightMargin: 20; y: 19; text: "原型只读预览 · 正式版会保留完整编辑与保存"; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily }

                Grid {
                    x: 20
                    y: 54
                    width: parent.width - 40
                    columns: 2
                    columnSpacing: 18
                    rowSpacing: 14
                    Repeater {
                        model: [
                            { label: "服务器地址", value: page.backend ? page.backend.serverHost : "—" },
                            { label: "服务器端口", value: page.backend ? String(page.backend.serverPort) : "—" },
                            { label: "本机名称", value: page.backend ? page.backend.localName : "—" },
                            { label: "文件服务端口", value: page.backend ? String(page.backend.fileServerPort) : "—" },
                            { label: "共享密钥", value: page.backend ? page.backend.keyMasked : "—" },
                            { label: "服务端版本", value: page.backend && page.backend.serverVersion ? "v" + page.backend.serverVersion : "未连接" }
                        ]
                        Column {
                            width: (contentColumn.width - 40 - 18) / 2
                            spacing: 5
                            Text { text: modelData.label; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily }
                            Rectangle {
                                width: parent.width
                                height: 38
                                radius: 10
                                color: theme.cardAlt
                                border.width: 1
                                border.color: theme.border
                                Text {
                                    x: 12
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: parent.width - 24
                                    text: modelData.value
                                    color: theme.text
                                    font.pixelSize: 12
                                    font.family: theme.fontFamily
                                    elide: Text.ElideRight
                                }
                            }
                        }
                    }
                }
                Text {
                    x: 20; y: 236
                    width: parent.width - 40
                    text: "服务端地址：" + (page.backend && page.backend.addressesText ? page.backend.addressesText : "未发现局域网地址")
                    color: theme.muted
                    font.pixelSize: 11
                    font.family: theme.fontFamily
                    elide: Text.ElideRight
                }
            }

            Row {
                width: parent.width
                spacing: 16
                Rectangle {
                    width: (parent.width - 16) / 2
                    height: 120
                    radius: 18
                    color: theme.card
                    border.width: 1
                    border.color: theme.border
                    Text { x: 20; y: 16; text: "外观"; color: theme.text; font.pixelSize: 14; font.weight: Font.Bold; font.family: theme.fontFamily }
                    Text {
                        x: 20; y: 44
                        width: parent.width - 40
                        text: "当前：" + (page.backend ? page.backend.appearanceMode : "System") + "（可在侧边栏底部实时切换）"
                        color: theme.muted
                        font.pixelSize: 12
                        font.family: theme.fontFamily
                    }
                }
                Rectangle {
                    width: (parent.width - 16) / 2
                    height: 120
                    radius: 18
                    color: theme.card
                    border.width: 1
                    border.color: theme.border
                    Text { x: 20; y: 16; text: "关于此原型"; color: theme.text; font.pixelSize: 14; font.weight: Font.Bold; font.family: theme.fontFamily }
                    Text {
                        x: 20; y: 44
                        width: parent.width - 40
                        text: "Qt Quick/QML 前端 + 现有 Python 后端；读取真实配置与 /diagnostics、/history、/clients 接口，未改动正式 PySide6 窗口。"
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
