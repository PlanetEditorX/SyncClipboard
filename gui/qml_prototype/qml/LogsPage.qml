import QtQuick

Item {
    id: page
    property QtObject theme
    property var backend
    property bool autoRefresh: false
    property bool followTail: true
    property string currentLog: backend ? backend.logText : ""

    function scrollToBottom() {
        Qt.callLater(function () {
            logFlick.contentY = Math.max(0, logFlick.contentHeight - logFlick.height)
        })
    }

    onVisibleChanged: {
        if (visible && backend) backend.load_log(backend.logSource)
        if (visible && followTail) scrollToBottom()
    }
    onCurrentLogChanged: {
        if (visible && followTail) scrollToBottom()
    }

    Timer {
        id: autoTimer
        interval: 2000
        repeat: true
        running: page.visible && page.autoRefresh && !!page.backend
        onTriggered: {
            if (page.backend) page.backend.load_log(page.backend.logSource)
        }
    }

    Row {
        id: toolbar
        x: 28
        y: 20
        width: page.width - 56
        height: 40
        spacing: 10

        Rectangle {
            width: 268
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
                        width: (268 - 12) / 3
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

        Rectangle {
            width: 92
            height: 38
            radius: 10
            color: page.autoRefresh ? theme.accentSoft : theme.card
            border.width: 1
            border.color: page.autoRefresh ? theme.accentSoftBorder : theme.border
            Text {
                anchors.centerIn: parent
                text: "自动刷新"
                color: page.autoRefresh ? theme.accentStrong : theme.muted
                font.pixelSize: 12
                font.weight: page.autoRefresh ? Font.DemiBold : Font.Normal
                font.family: theme.fontFamily
            }
            MouseArea {
                anchors.fill: parent
                cursorShape: Qt.PointingHandCursor
                onClicked: page.autoRefresh = !page.autoRefresh
            }
        }

        Rectangle {
            width: 92
            height: 38
            radius: 10
            color: page.followTail ? theme.accentSoft : theme.card
            border.width: 1
            border.color: page.followTail ? theme.accentSoftBorder : theme.border
            Text {
                anchors.centerIn: parent
                text: "跟随尾部"
                color: page.followTail ? theme.accentStrong : theme.muted
                font.pixelSize: 12
                font.weight: page.followTail ? Font.DemiBold : Font.Normal
                font.family: theme.fontFamily
            }
            MouseArea {
                anchors.fill: parent
                cursorShape: Qt.PointingHandCursor
                onClicked: {
                    page.followTail = !page.followTail
                    if (page.followTail) page.scrollToBottom()
                }
            }
        }

        Rectangle {
            width: 84
            height: 38
            radius: 10
            color: copyMouse.hovered ? theme.accentSoft : theme.card
            border.width: 1
            border.color: theme.border
            Text { anchors.centerIn: parent; text: "复制全部"; color: theme.accentStrong; font.pixelSize: 12; font.weight: Font.DemiBold; font.family: theme.fontFamily }
            MouseArea {
                id: copyMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: if (page.backend) page.backend.copy_log()
            }
        }

        Rectangle {
            width: 84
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

        Text {
            anchors.verticalCenter: parent.verticalCenter
            width: Math.max(0, parent.width - 268 - 92 - 92 - 84 - 84 - 50)
            visible: width > 40
            text: page.backend ? page.backend.logSummary : ""
            color: theme.muted
            font.pixelSize: 11
            font.family: theme.fontFamily
            elide: Text.ElideRight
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
                text: page.currentLog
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
