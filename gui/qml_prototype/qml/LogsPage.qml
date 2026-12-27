import QtQuick

Item {
    id: page
    property QtObject theme
    property var backend

    onVisibleChanged: {
        if (visible && backend) backend.load_log(backend.logSource)
    }

    Row {
        id: toolbar
        x: 28
        y: 20
        width: page.width - 56
        height: 40
        spacing: 12

        Rectangle {
            width: 300
            height: 40
            radius: 11
            color: theme.card
            border.width: 1
            border.color: theme.border
            Row {
                anchors.fill: parent
                anchors.margins: 3
                spacing: 3
                Repeater {
                    model: [
                        { key: "server", label: "服务日志" },
                        { key: "client", label: "客户端日志" },
                        { key: "gui", label: "界面日志" }
                    ]
                    Rectangle {
                        width: (300 - 12) / 3
                        height: 32
                        radius: 8
                        color: page.backend && page.backend.logSource === modelData.key ? theme.accent : "transparent"
                        Text {
                            anchors.centerIn: parent
                            text: modelData.label
                            color: page.backend && page.backend.logSource === modelData.key ? (theme.dark ? "#0a1220" : "#ffffff") : theme.muted
                            font.pixelSize: 12
                            font.weight: page.backend && page.backend.logSource === modelData.key ? Font.DemiBold : Font.Normal
                            font.family: theme.fontFamily
                        }
                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: page.backend.load_log(modelData.key)
                        }
                    }
                }
            }
        }

        Text {
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width - 300 - 16 - 96
            text: page.backend ? page.backend.logSummary : ""
            color: theme.muted
            font.pixelSize: 11
            font.family: theme.fontFamily
            elide: Text.ElideRight
        }

        Rectangle {
            width: 88
            height: 38
            radius: 10
            color: refreshMouse.hovered ? theme.accentSoft : theme.card
            border.width: 1
            border.color: theme.border
            Text { anchors.centerIn: parent; text: "刷新日志"; color: theme.accentStrong; font.pixelSize: 12; font.weight: Font.DemiBold; font.family: theme.fontFamily }
            MouseArea {
                id: refreshMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: page.backend.load_log(page.backend.logSource)
            }
        }
    }

    Rectangle {
        x: 28
        y: 72
        width: page.width - 56
        height: Math.max(200, page.height - 72 - 24)
        radius: 18
        color: theme.card
        border.width: 1
        border.color: theme.border
        clip: true

        Flickable {
            id: logFlick
            anchors.fill: parent
            anchors.margins: 10
            contentWidth: Math.max(width, logEdit.implicitWidth + 24)
            contentHeight: Math.max(height, logEdit.implicitHeight + 24)
            clip: true
            boundsBehavior: Flickable.StopAtBounds

            TextEdit {
                id: logEdit
                x: 12
                y: 12
                width: Math.max(logFlick.width - 24, implicitWidth)
                height: Math.max(logFlick.height - 24, implicitHeight)
                readOnly: true
                selectByMouse: true
                text: page.backend ? page.backend.logText : ""
                color: theme.text
                selectionColor: theme.accent
                selectedTextColor: "#ffffff"
                wrapMode: TextEdit.NoWrap
                font.family: "Consolas"
                font.pixelSize: 12
            }
        }
    }
}
