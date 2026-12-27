import QtQuick

Item {
    id: page
    property QtObject theme
    property var backend
    property bool edited: false
    property string draftHost: ""
    property string draftPort: ""
    property string draftName: ""
    property string draftFilePort: ""
    property string draftSecret: ""
    property string draftSavePath: ""

    function reloadDrafts() {
        if (!backend) return
        draftHost = backend.serverHost
        draftPort = String(backend.serverPort)
        draftName = backend.localName
        draftFilePort = String(backend.fileServerPort)
        draftSecret = backend.secret
        draftSavePath = backend.savePath
    }

    function saveConnection() {
        if (!backend) return
        var ok = backend.save_connection(
            draftHost, draftPort, draftName, draftFilePort,
            draftSecret, draftSavePath, backend.textMode, backend.fileMode
        )
        if (ok) {
            page.edited = false
            page.reloadDrafts()
        }
    }

    onBackendChanged: if (backend && !edited) reloadDrafts()
    Component.onCompleted: reloadDrafts()
    Connections {
        target: page.backend
        function onChanged() {
            if (!page.edited && !page.draftHost.length) page.reloadDrafts()
        }
    }

    component SettingField: Column {
        id: field
        property string label: ""
        property string placeholder: ""
        property bool password: false
        property string value: ""
        property bool missing: false
        signal editedText(string text)
        width: (page.width - 114) / 2
        spacing: 5
        Text { text: field.label; color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily }
        Rectangle {
            width: parent.width
            height: 40
            radius: 10
            color: theme.cardAlt
            border.width: 1
            border.color: input.activeFocus ? theme.accent : theme.border
            TextInput {
                id: input
                anchors.fill: parent
                anchors.leftMargin: 12
                anchors.rightMargin: 12
                verticalAlignment: TextInput.AlignVCenter
                color: theme.text
                selectionColor: theme.accent
                selectedTextColor: "#ffffff"
                font.pixelSize: 12
                font.family: theme.fontFamily
                echoMode: field.password ? TextInput.Password : TextInput.Normal
                text: field.value
                clip: true
                selectByMouse: true
                onTextChanged: {
                    if (text !== field.value) {
                        field.editedText(text)
                        page.edited = true
                    }
                }
            }
            Text {
                visible: input.text.length === 0 && !input.activeFocus
                x: 12
                anchors.verticalCenter: parent.verticalCenter
                text: field.placeholder
                color: theme.faint
                font.pixelSize: 12
                font.family: theme.fontFamily
            }
        }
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
            spacing: 16

            Rectangle {
                width: parent.width
                height: 332
                radius: 18
                color: theme.card
                border.width: 1
                border.color: theme.border
                Text { x: 20; y: 18; text: "连接设置"; color: theme.text; font.pixelSize: 14; font.weight: Font.Bold; font.family: theme.fontFamily }
                Text {
                    anchors.right: parent.right; anchors.rightMargin: 20; y: 19
                    text: page.backend && page.backend.online ? "服务端已连接 · 保存后重启服务生效" : "服务端未连接 · 保存后重启服务生效"
                    color: theme.muted; font.pixelSize: 11; font.family: theme.fontFamily
                }

                Grid {
                    x: 20
                    y: 54
                    width: parent.width - 40
                    columns: 2
                    columnSpacing: 18
                    rowSpacing: 12
                    SettingField {
                        label: "服务器地址"
                        placeholder: "例如 192.168.1.10"
                        value: page.draftHost
                        onEditedText: function (text) { page.draftHost = text }
                    }
                    SettingField {
                        label: "服务器端口"
                        placeholder: "8000"
                        value: page.draftPort
                        onEditedText: function (text) { page.draftPort = text }
                    }
                    SettingField {
                        label: "本机名称"
                        placeholder: "用于识别此设备"
                        value: page.draftName
                        onEditedText: function (text) { page.draftName = text }
                    }
                    SettingField {
                        label: "文件服务端口"
                        placeholder: "8899"
                        value: page.draftFilePort
                        onEditedText: function (text) { page.draftFilePort = text }
                    }
                    SettingField {
                        label: "共享密钥"
                        placeholder: "访问服务器所需密钥"
                        password: true
                        value: page.draftSecret
                        onEditedText: function (text) { page.draftSecret = text }
                    }
                    SettingField {
                        label: "文件保存目录"
                        placeholder: "例如 D:/Downloads"
                        value: page.draftSavePath
                        onEditedText: function (text) { page.draftSavePath = text }
                    }
                }
                Row {
                    x: 20
                    y: parent.height - 56
                    width: parent.width - 40
                    spacing: 12
                    Text {
                        width: parent.width - 156
                        anchors.verticalCenter: parent.verticalCenter
                        text: page.backend && page.backend.addressesText
                              ? "服务端局域网地址：" + page.backend.addressesText
                              : "服务端地址：" + (page.backend ? page.backend.serverHost : "—")
                        color: theme.muted
                        font.pixelSize: 11
                        font.family: theme.fontFamily
                        elide: Text.ElideRight
                    }
                    Rectangle {
                        width: 144
                        height: 38
                        radius: 11
                        gradient: Gradient {
                            GradientStop { position: 0.0; color: "#3b82f6" }
                            GradientStop { position: 1.0; color: "#2f6fe8" }
                        }
                        Text { anchors.centerIn: parent; text: "保存并应用"; color: "#ffffff"; font.pixelSize: 12; font.weight: Font.DemiBold; font.family: theme.fontFamily }
                        MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: page.saveConnection() }
                    }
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
                        text: "当前：" + (page.backend ? page.backend.appearanceMode : "System") + "（侧边栏底部切换并立即写入 gui_state.json）"
                        color: theme.muted
                        font.pixelSize: 12
                        font.family: theme.fontFamily
                        wrapMode: Text.WordWrap
                    }
                }
                Rectangle {
                    width: (parent.width - 16) / 2
                    height: 120
                    radius: 18
                    color: theme.card
                    border.width: 1
                    border.color: theme.border
                    Text { x: 20; y: 16; text: "关于此界面"; color: theme.text; font.pixelSize: 14; font.weight: Font.Bold; font.family: theme.fontFamily }
                    Text {
                        x: 20; y: 44
                        width: parent.width - 40
                        text: "Qt Quick/QML 前端 + 现有 Python 后端；连接与同步模式可直接保存到现有配置，其他设置沿用原配置值，托盘与服务进程仍由正式程序管理。"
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
