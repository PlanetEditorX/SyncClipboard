import QtQuick

Item {
    id: page
    property QtObject theme
    property var backend
    property string searchText: ""
    property string kindFilter: ""

    property var items: backend ? backend.historyResults : []
    property int total: backend ? backend.historyResultsTotal : 0
    property bool loading: backend ? backend.historyResultsLoading : false
    property string queryError: backend ? backend.historyError : ""

    function reload() {
        if (!backend) return
        backend.query_history(searchText, kindFilter, 0)
    }

    function loadMore() {
        if (!backend || loading || items.length >= total) return
        backend.query_history(searchText, kindFilter, items.length)
    }

    onVisibleChanged: {
        if (visible) {
            searchDebounce.stop()
            reload()
        }
    }
    onSearchTextChanged: {
        if (visible) searchDebounce.restart()
    }
    onKindFilterChanged: {
        if (visible) searchDebounce.restart()
    }
    Component.onCompleted: {
        if (visible) reload()
    }

    Timer {
        id: searchDebounce
        interval: 280
        repeat: false
        onTriggered: page.reload()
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
            spacing: 14

            Row {
                width: parent.width
                spacing: 12
                Rectangle {
                    width: parent.width - 300
                    height: 40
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
                    TextInput {
                        id: searchInput
                        x: 34
                        anchors.verticalCenter: parent.verticalCenter
                        width: parent.width - 48
                        color: theme.text
                        selectionColor: theme.accent
                        selectedTextColor: "#ffffff"
                        font.pixelSize: 12
                        font.family: theme.fontFamily
                        clip: true
                        selectByMouse: true
                        onTextChanged: page.searchText = text
                        Text {
                            visible: searchInput.text.length === 0
                            text: "搜索内容或来源…"
                            color: theme.faint
                            font.pixelSize: 12
                            font.family: theme.fontFamily
                        }
                    }
                }
                Rectangle {
                    width: 280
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
                                { label: "全部", value: "" },
                                { label: "文本", value: "text" },
                                { label: "文件", value: "file" }
                            ]
                            Rectangle {
                                width: (280 - 12) / 3
                                height: 32
                                radius: 8
                                color: page.kindFilter === modelData.value ? theme.accent : "transparent"
                                Text {
                                    anchors.centerIn: parent
                                    text: modelData.label
                                    color: page.kindFilter === modelData.value ? (theme.dark ? "#0a1220" : "#ffffff") : theme.muted
                                    font.pixelSize: 12
                                    font.weight: page.kindFilter === modelData.value ? Font.DemiBold : Font.Normal
                                    font.family: theme.fontFamily
                                }
                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: page.kindFilter = modelData.value
                                }
                            }
                        }
                    }
                }
            }

            Rectangle {
                width: parent.width
                height: 44
                radius: 12
                color: theme.cardAlt
                border.width: 1
                border.color: theme.border
                Text {
                    x: 16
                    anchors.verticalCenter: parent.verticalCenter
                    text: "同步时间线 · 共 " + page.total + " 条 · 已显示 " + page.items.length
                          + (page.loading ? " · 查询中…" : "")
                          + " · 单击一行即可复制内容"
                    color: theme.muted
                    font.pixelSize: 12
                    font.family: theme.fontFamily
                }
                Row {
                    anchors.right: parent.right
                    anchors.rightMargin: 12
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 10
                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: page.backend && page.backend.online ? "已连接服务端" : "未连接服务端"
                        color: page.backend && page.backend.online ? theme.success : theme.muted
                        font.pixelSize: 11
                        font.family: theme.fontFamily
                    }
                    Rectangle {
                        width: 80
                        height: 28
                        radius: 8
                        color: clearMouse.hovered ? theme.orangeSoft : theme.card
                        border.width: 1
                        border.color: clearMouse.hovered ? theme.orange : theme.border
                        opacity: page.backend && page.backend.online ? 1.0 : 0.5
                        Text { anchors.centerIn: parent; text: "清空历史"; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily }
                        MouseArea {
                            id: clearMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            enabled: !!(page.backend && page.backend.online)
                            cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                            onClicked: page.backend.clear_history()
                        }
                    }
                }
            }

            Rectangle {
                width: parent.width
                height: Math.max(120, itemColumn.height + 20)
                radius: 18
                color: theme.card
                border.width: 1
                border.color: theme.border

                Column {
                    id: itemColumn
                    x: 10
                    y: 10
                    width: parent.width - 20
                    spacing: 2
                    Repeater {
                        model: page.items
                        Rectangle {
                            width: itemColumn.width
                            height: 64
                            radius: 12
                            color: itemMouse.hovered ? theme.cardAlt : "transparent"
                            Rectangle {
                                x: 8
                                anchors.verticalCenter: parent.verticalCenter
                                width: 32
                                height: 32
                                radius: 10
                                color: modelData.type === "file" ? theme.tealSoft : theme.accentSoft
                                Icon {
                                    anchors.centerIn: parent
                                    name: modelData.type === "file" ? "file" : "logs"
                                    size: 15
                                    color: modelData.type === "file" ? theme.teal : theme.accentStrong
                                }
                            }
                            Column {
                                x: 52
                                anchors.verticalCenter: parent.verticalCenter
                                width: parent.width - 190
                                spacing: 3
                                Text {
                                    width: parent.width
                                    text: modelData.preview
                                    color: theme.text
                                    font.pixelSize: 13
                                    font.weight: Font.Medium
                                    font.family: theme.fontFamily
                                    elide: Text.ElideRight
                                }
                                Text {
                                    text: "来自 " + modelData.source + " · " + modelData.meta
                                    color: theme.muted
                                    font.pixelSize: 11
                                    font.family: theme.fontFamily
                                }
                            }
                            Column {
                                anchors.right: parent.right
                                anchors.rightMargin: 12
                                anchors.verticalCenter: parent.verticalCenter
                                spacing: 2
                                Text {
                                    anchors.right: parent.right
                                    text: modelData.time
                                    color: theme.faint
                                    font.pixelSize: 11
                                    font.family: theme.fontFamily
                                }
                                Text {
                                    anchors.right: parent.right
                                    text: "点击复制"
                                    color: theme.faint
                                    font.pixelSize: 10
                                    font.family: theme.fontFamily
                                }
                            }
                            MouseArea {
                                id: itemMouse
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: page.backend.copy_text(modelData.content)
                            }
                        }
                    }
                    Text {
                        visible: page.items.length === 0
                        width: itemColumn.width
                        height: 110
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                        text: page.loading
                              ? "正在查询同步历史…"
                              : (page.queryError.length > 0
                                 ? "查询失败：" + page.queryError
                                 : (page.searchText.length > 0 || page.kindFilter.length > 0
                                    ? "没有匹配的同步记录"
                                    : (page.backend && page.backend.online
                                       ? "暂无同步记录；复制一次文字或共享文件后会出现在这里"
                                       : "服务端未连接；启动服务端并复制一次文字后会出现在这里")))
                        color: page.queryError.length > 0 && !page.loading ? theme.orange : theme.muted
                        font.pixelSize: 12
                        font.family: theme.fontFamily
                        wrapMode: Text.WordWrap
                    }
                    Rectangle {
                        visible: page.items.length > 0 && page.items.length < page.total
                        width: itemColumn.width
                        height: 48
                        radius: 12
                        color: moreMouse.hovered ? theme.cardAlt : "transparent"
                        border.width: 1
                        border.color: theme.border
                        opacity: page.loading ? 0.6 : 1.0
                        Text {
                            anchors.centerIn: parent
                            text: page.loading
                                  ? "正在加载…"
                                  : "加载更多（已显示 " + page.items.length + " / " + page.total + "）"
                            color: theme.accentStrong
                            font.pixelSize: 12
                            font.weight: Font.DemiBold
                            font.family: theme.fontFamily
                        }
                        MouseArea {
                            id: moreMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            enabled: !page.loading
                            cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                            onClicked: page.loadMore()
                        }
                    }
                }
            }
        }
    }
}
