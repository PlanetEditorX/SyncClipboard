import QtQuick

Item {
    id: overlay
    property QtObject theme
    property var backend
    property bool open: false
    signal closeRequested()

    visible: open
    z: 50

    Rectangle {
        anchors.fill: parent
        color: "#99000000"
        MouseArea {
            anchors.fill: parent
            onClicked: overlay.closeRequested()
        }
    }

    Rectangle {
        width: Math.min(760, overlay.width - 80)
        height: Math.min(580, overlay.height - 80)
        anchors.centerIn: parent
        radius: 20
        color: theme.card
        border.width: 1
        border.color: theme.border

        Text { x: 24; y: 20; text: "连接诊断"; color: theme.text; font.pixelSize: 17; font.weight: Font.Bold; font.family: theme.fontFamily }
        Text {
            x: 24; y: 47
            text: overlay.backend ? overlay.backend.doctorSummary || "逐项检查服务端、密钥、设备与端口" : ""
            color: theme.muted
            font.pixelSize: 12
            font.family: theme.fontFamily
        }
        Rectangle {
            anchors.right: parent.right
            anchors.rightMargin: 20
            y: 18
            width: 86
            height: 32
            radius: 10
            color: runMouse.hovered ? theme.accentSoft : theme.cardAlt
            border.width: 1
            border.color: theme.border
            Text { anchors.centerIn: parent; text: "重新诊断"; color: theme.accentStrong; font.pixelSize: 12; font.weight: Font.DemiBold; font.family: theme.fontFamily }
            MouseArea { id: runMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: overlay.backend.run_doctor() }
        }
        Rectangle {
            anchors.right: parent.right
            anchors.rightMargin: 116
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

        Rectangle {
            x: 20; y: 78
            width: parent.width - 40
            height: parent.height - 98
            radius: 14
            color: theme.cardAlt
            border.width: 1
            border.color: theme.border
            clip: true

            Flickable {
                anchors.fill: parent
                contentWidth: width
                contentHeight: doctorColumn.height + 20
                clip: true
                Column {
                    id: doctorColumn
                    x: 10
                    y: 10
                    width: parent.width - 20
                    spacing: 6
                    Repeater {
                        model: overlay.backend ? overlay.backend.doctorItems : []
                        Rectangle {
                            width: doctorColumn.width
                            height: 52
                            radius: 11
                            color: theme.card
                            border.width: 1
                            border.color: theme.border
                            Rectangle {
                                x: 10
                                anchors.verticalCenter: parent.verticalCenter
                                width: 24; height: 24; radius: 12
                                color: modelData.ok ? theme.successSoft : theme.orangeSoft
                                Text { anchors.centerIn: parent; text: modelData.ok ? "✓" : "!"; color: modelData.ok ? theme.success : theme.orange; font.pixelSize: 12; font.weight: Font.Bold; font.family: theme.fontFamily }
                            }
                            Column {
                                x: 44
                                anchors.verticalCenter: parent.verticalCenter
                                width: parent.width - 58
                                spacing: 2
                                Text { text: modelData.title; color: theme.text; font.pixelSize: 12; font.weight: Font.DemiBold; font.family: theme.fontFamily }
                                Text { width: parent.width; text: modelData.detail; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily; elide: Text.ElideRight }
                            }
                        }
                    }
                    Text {
                        visible: !!(overlay.backend && overlay.backend.doctorRunning)
                        width: doctorColumn.width
                        height: 60
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                        text: "正在诊断…"
                        color: theme.muted
                        font.pixelSize: 12
                        font.family: theme.fontFamily
                    }
                    Text {
                        visible: (!overlay.backend || (!overlay.backend.doctorRunning && overlay.backend.doctorItems.length === 0))
                        width: doctorColumn.width
                        height: 100
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                        text: "点右上角「重新诊断」开始检查"
                        color: theme.muted
                        font.pixelSize: 12
                        font.family: theme.fontFamily
                    }
                }
            }
        }
    }
}
