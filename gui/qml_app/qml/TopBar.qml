import QtQuick

Rectangle {
    id: topbar
    property QtObject theme
    property var backend
    property string pageTitle: "总览"
    signal openPairing()
    signal openPalette()

    color: theme.bg
    Rectangle {
        anchors.bottom: parent.bottom
        width: parent.width
        height: 1
        color: theme.border
    }

    Text {
        x: 28
        y: 18
        text: topbar.pageTitle
        color: theme.text
        font.pixelSize: 19
        font.weight: Font.Bold
        font.family: theme.fontFamily
    }
    Text {
        x: 28
        y: 45
        text: "跨设备剪贴板同步中心"
        color: theme.muted
        font.pixelSize: 11
        font.family: theme.fontFamily
    }

    Row {
        anchors.right: parent.right
        anchors.rightMargin: 28
        anchors.verticalCenter: parent.verticalCenter
        spacing: 12

        Rectangle {
            width: 230
            height: 38
            radius: 11
            color: theme.card
            border.width: 1
            border.color: theme.border
            Icon {
                x: 12
                anchors.verticalCenter: parent.verticalCenter
                name: "search"
                size: 16
                color: theme.faint
            }
            Text {
                x: 34
                anchors.verticalCenter: parent.verticalCenter
                text: "搜索历史、设备或操作"
                color: theme.faint
                font.pixelSize: 12
                font.family: theme.fontFamily
            }
            Rectangle {
                anchors.right: parent.right
                anchors.rightMargin: 10
                anchors.verticalCenter: parent.verticalCenter
                width: 40
                height: 20
                radius: 5
                color: theme.cardAlt
                border.width: 1
                border.color: theme.border
                Text {
                    anchors.centerIn: parent
                    text: "Ctrl K"
                    color: theme.muted
                    font.pixelSize: 9
                    font.family: theme.fontFamily
                }
            }
            MouseArea {
                anchors.fill: parent
                cursorShape: Qt.PointingHandCursor
                onClicked: topbar.openPalette()
            }
        }

        Rectangle {
            height: 38
            width: statusText.implicitWidth + 44
            radius: 11
            color: topbar.backend && topbar.backend.online ? theme.successSoft : theme.cardAlt
            border.width: 1
            border.color: topbar.backend && topbar.backend.online ? theme.success : theme.border
            Rectangle {
                x: 13
                anchors.verticalCenter: parent.verticalCenter
                width: 7
                height: 7
                radius: 4
                color: topbar.backend && topbar.backend.online ? theme.success : theme.faint
            }
            Text {
                id: statusText
                x: 27
                anchors.verticalCenter: parent.verticalCenter
                text: topbar.backend ? topbar.backend.statusText : "未连接"
                color: topbar.backend && topbar.backend.online ? theme.success : theme.muted
                font.pixelSize: 12
                font.weight: Font.DemiBold
                font.family: theme.fontFamily
            }
        }

        Rectangle {
            height: 38
            width: 102
            radius: 11
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0.0; color: "#3b82f6" }
                GradientStop { position: 1.0; color: "#2f6fe8" }
            }
            Row {
                anchors.centerIn: parent
                spacing: 6
                Icon { name: "pairing"; size: 16; color: "#ffffff"; anchors.verticalCenter: parent.verticalCenter }
                Text {
                    text: "扫码配对"
                    color: "#ffffff"
                    font.pixelSize: 12
                    font.weight: Font.DemiBold
                    font.family: theme.fontFamily
                    anchors.verticalCenter: parent.verticalCenter
                }
            }
            MouseArea {
                anchors.fill: parent
                cursorShape: Qt.PointingHandCursor
                onClicked: topbar.openPairing()
            }
        }
    }
}
