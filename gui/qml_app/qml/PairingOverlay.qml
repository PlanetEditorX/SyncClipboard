import QtQuick

Item {
    id: overlay
    property QtObject theme
    property var backend
    property bool open: false
    signal closeRequested()

    visible: open
    z: 50

    Timer {
        interval: 90000
        repeat: true
        running: overlay.open
        onTriggered: {
            if (overlay.backend) overlay.backend.refresh_pairing()
        }
    }

    Rectangle {
        anchors.fill: parent
        color: "#99000000"
        MouseArea {
            anchors.fill: parent
            onClicked: overlay.closeRequested()
        }
    }

    Rectangle {
        width: Math.min(500, overlay.width - 80)
        height: Math.min(600, overlay.height - 60)
        anchors.centerIn: parent
        radius: 22
        color: theme.card
        border.width: 1
        border.color: theme.border

        Text { x: 26; y: 22; text: "扫码配对"; color: theme.text; font.pixelSize: 17; font.weight: Font.Bold; font.family: theme.fontFamily }
        Rectangle {
            anchors.right: parent.right
            anchors.rightMargin: 20
            y: 18
            width: 64
            height: 32
            radius: 10
            color: closeMouse.hovered ? theme.cardAlt : "transparent"
            border.width: 1
            border.color: theme.border
            Text { anchors.centerIn: parent; text: "关闭"; color: theme.muted; font.pixelSize: 12; font.family: theme.fontFamily }
            MouseArea { id: closeMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: overlay.closeRequested() }
        }
        Text {
            x: 26; y: 52
            width: parent.width - 52
            text: "用手机相机扫码打开 syncclipboard://pair 链接，Android 客户端会自动领取一次性配对令牌并填入服务器地址与共享密钥（令牌 2 分钟内有效）。"
            color: theme.muted
            font.pixelSize: 12
            font.family: theme.fontFamily
            wrapMode: Text.WordWrap
        }

        Rectangle {
            anchors.horizontalCenter: parent.horizontalCenter
            y: 102
            width: 236
            height: 236
            radius: 18
            color: "#ffffff"
            border.width: 1
            border.color: theme.border
            Image {
                anchors.centerIn: parent
                width: 212
                height: 212
                source: overlay.backend ? overlay.backend.qrSource : ""
                cache: false
                fillMode: Image.PreserveAspectFit
                smooth: true
            }
            Text {
                anchors.centerIn: parent
                visible: !overlay.backend || overlay.backend.qrSource.length === 0
                text: "缺少 qrcode 依赖\n或配置读取失败"
                color: "#64748b"
                font.pixelSize: 12
                horizontalAlignment: Text.AlignHCenter
                font.family: theme.fontFamily
            }
        }

        Rectangle {
            anchors.horizontalCenter: parent.horizontalCenter
            y: 356
            width: parent.width - 52
            height: 92
            radius: 12
            color: theme.cardAlt
            border.width: 1
            border.color: theme.border
            Text {
                x: 14; y: 12
                width: parent.width - 28
                text: overlay.backend ? overlay.backend.pairLink : ""
                color: theme.muted
                font.pixelSize: 11
                font.family: theme.fontFamily
                wrapMode: Text.WrapAnywhere
                maximumLineCount: 5
                elide: Text.ElideRight
            }
        }

        Row {
            anchors.horizontalCenter: parent.horizontalCenter
            y: 472
            spacing: 10
            Rectangle {
                width: 176
                height: 42
                radius: 12
                gradient: Gradient {
                    GradientStop { position: 0.0; color: "#3b82f6" }
                    GradientStop { position: 1.0; color: "#2f6fe8" }
                }
                Text { anchors.centerIn: parent; text: "复制配对链接"; color: "#ffffff"; font.pixelSize: 12; font.weight: Font.DemiBold; font.family: theme.fontFamily }
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: overlay.backend.copy_text(overlay.backend.pairLink)
                }
            }
            Rectangle {
                width: 110
                height: 42
                radius: 12
                color: theme.cardAlt
                border.width: 1
                border.color: theme.border
                Text { anchors.centerIn: parent; text: "关闭"; color: theme.text; font.pixelSize: 12; font.family: theme.fontFamily }
                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: overlay.closeRequested() }
            }
        }

        Text {
            x: 26
            y: parent.height - 42
            width: parent.width - 52
            text: "提示：配置里的服务器地址如果是 127.0.0.1，二维码会自动换成局域网地址。"
            color: theme.faint
            font.pixelSize: 11
            font.family: theme.fontFamily
            wrapMode: Text.WordWrap
        }
    }
}
