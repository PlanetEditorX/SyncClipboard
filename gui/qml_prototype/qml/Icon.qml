import QtQuick

Canvas {
    id: icon
    property string name: ""
    property color color: "#64748b"
    property real size: 18
    width: size
    height: size
    antialiasing: true

    onNameChanged: requestPaint()
    onColorChanged: requestPaint()
    onSizeChanged: requestPaint()
    Component.onCompleted: requestPaint()

    onPaint: {
        var ctx = getContext("2d");
        ctx.clearRect(0, 0, width, height);
        if (!name || size <= 0) return;
        var s = size / 24;
        ctx.save();
        ctx.scale(s, s);
        ctx.strokeStyle = color;
        ctx.fillStyle = color;
        ctx.lineWidth = 1.8;
        ctx.lineCap = "round";
        ctx.lineJoin = "round";

        var p = name;
        if (p === "overview") {
            ctx.strokeRect(3.5, 3.5, 7, 7);
            ctx.strokeRect(13.5, 3.5, 7, 7);
            ctx.strokeRect(3.5, 13.5, 7, 7);
            ctx.strokeRect(13.5, 13.5, 7, 7);
        } else if (p === "sync") {
            ctx.beginPath();
            ctx.moveTo(4, 8); ctx.lineTo(19, 8);
            ctx.moveTo(15, 4); ctx.lineTo(19, 8); ctx.lineTo(15, 12);
            ctx.moveTo(20, 16); ctx.lineTo(5, 16);
            ctx.moveTo(9, 12); ctx.lineTo(5, 16); ctx.lineTo(9, 20);
            ctx.stroke();
        } else if (p === "devices") {
            ctx.strokeRect(3.5, 4.5, 13, 9);
            ctx.beginPath();
            ctx.moveTo(7, 18.5); ctx.lineTo(13, 18.5);
            ctx.moveTo(10, 13.5); ctx.lineTo(10, 18.5);
            ctx.stroke();
            ctx.strokeRect(16.5, 10.5, 4.5, 10);
        } else if (p === "timeline") {
            ctx.beginPath();
            ctx.arc(12, 12, 8.5, 0, Math.PI * 2);
            ctx.moveTo(12, 7); ctx.lineTo(12, 12); ctx.lineTo(15, 14);
            ctx.stroke();
        } else if (p === "logs") {
            ctx.beginPath();
            ctx.moveTo(6, 3.5); ctx.lineTo(14, 3.5); ctx.lineTo(19, 8.5);
            ctx.lineTo(19, 20.5); ctx.lineTo(6, 20.5); ctx.closePath();
            ctx.moveTo(14, 3.5); ctx.lineTo(14, 8.5); ctx.lineTo(19, 8.5);
            ctx.moveTo(9, 12.5); ctx.lineTo(16, 12.5);
            ctx.moveTo(9, 16.5); ctx.lineTo(16, 16.5);
            ctx.stroke();
        } else if (p === "settings") {
            ctx.beginPath();
            ctx.arc(12, 12, 3.5, 0, Math.PI * 2);
            ctx.stroke();
            for (var i = 0; i < 8; i++) {
                var a = i * Math.PI / 4;
                ctx.beginPath();
                ctx.moveTo(12 + Math.cos(a) * 5.8, 12 + Math.sin(a) * 5.8);
                ctx.lineTo(12 + Math.cos(a) * 8.2, 12 + Math.sin(a) * 8.2);
                ctx.stroke();
            }
        } else if (p === "doctor") {
            ctx.beginPath();
            ctx.moveTo(3, 12); ctx.lineTo(7, 12);
            ctx.lineTo(9.5, 6.5); ctx.lineTo(13.5, 17.5);
            ctx.lineTo(16, 12); ctx.lineTo(21, 12);
            ctx.stroke();
        } else if (p === "pairing") {
            ctx.strokeRect(3.5, 3.5, 7, 7);
            ctx.strokeRect(13.5, 3.5, 7, 7);
            ctx.strokeRect(3.5, 13.5, 7, 7);
            ctx.beginPath();
            ctx.moveTo(14, 14); ctx.lineTo(20.5, 14);
            ctx.moveTo(14, 17.5); ctx.lineTo(20.5, 17.5);
            ctx.moveTo(14, 21); ctx.lineTo(17.5, 21);
            ctx.moveTo(17.5, 14); ctx.lineTo(17.5, 21);
            ctx.stroke();
        } else if (p === "downloads") {
            ctx.beginPath();
            ctx.moveTo(12, 3.5); ctx.lineTo(12, 16);
            ctx.moveTo(7.5, 11.5); ctx.lineTo(12, 16); ctx.lineTo(16.5, 11.5);
            ctx.moveTo(4, 20.5); ctx.lineTo(20, 20.5);
            ctx.stroke();
        } else if (p === "search") {
            ctx.beginPath();
            ctx.arc(11, 11, 6, 0, Math.PI * 2);
            ctx.moveTo(15.5, 15.5); ctx.lineTo(20.5, 20.5);
            ctx.stroke();
        } else if (p === "server") {
            ctx.strokeRect(3.5, 4.5, 17, 6);
            ctx.strokeRect(3.5, 13.5, 17, 6);
            ctx.beginPath(); ctx.arc(7, 7.5, 0.9, 0, Math.PI * 2); ctx.fill();
            ctx.beginPath(); ctx.arc(7, 16.5, 0.9, 0, Math.PI * 2); ctx.fill();
            ctx.beginPath();
            ctx.moveTo(11, 7.5); ctx.lineTo(17, 7.5);
            ctx.moveTo(11, 16.5); ctx.lineTo(17, 16.5);
            ctx.stroke();
        } else if (p === "file") {
            ctx.beginPath();
            ctx.moveTo(6, 3.5); ctx.lineTo(14, 3.5); ctx.lineTo(19, 8.5);
            ctx.lineTo(19, 20.5); ctx.lineTo(6, 20.5); ctx.closePath();
            ctx.moveTo(14, 3.5); ctx.lineTo(14, 8.5); ctx.lineTo(19, 8.5);
            ctx.stroke();
        } else if (p === "folder") {
            ctx.beginPath();
            ctx.moveTo(3.5, 6.5); ctx.lineTo(9, 6.5); ctx.lineTo(11, 9);
            ctx.lineTo(20.5, 9); ctx.lineTo(20.5, 19); ctx.lineTo(3.5, 19);
            ctx.closePath();
            ctx.stroke();
        } else if (p === "monitor") {
            ctx.strokeRect(3.5, 4.5, 17, 11);
            ctx.beginPath();
            ctx.moveTo(8, 20); ctx.lineTo(16, 20);
            ctx.moveTo(12, 15.5); ctx.lineTo(12, 20);
            ctx.stroke();
        } else if (p === "phone") {
            ctx.strokeRect(7.5, 2.5, 9, 19);
            ctx.beginPath();
            ctx.moveTo(10.5, 18); ctx.lineTo(13.5, 18);
            ctx.stroke();
        } else if (p === "clipboard") {
            ctx.strokeRect(8.5, 4.5, 7, 4);
            ctx.beginPath();
            ctx.moveTo(8.5, 6.5); ctx.lineTo(5.5, 6.5); ctx.lineTo(5.5, 20.5);
            ctx.lineTo(18.5, 20.5); ctx.lineTo(18.5, 6.5); ctx.lineTo(15.5, 6.5);
            ctx.moveTo(9, 12.5); ctx.lineTo(15, 12.5);
            ctx.moveTo(9, 16.5); ctx.lineTo(13.5, 16.5);
            ctx.stroke();
        } else if (p === "check") {
            ctx.beginPath();
            ctx.moveTo(5, 12.5); ctx.lineTo(10, 17.5); ctx.lineTo(19, 6.5);
            ctx.stroke();
        } else if (p === "alert") {
            ctx.beginPath();
            ctx.moveTo(12, 4); ctx.lineTo(21, 20); ctx.lineTo(3, 20); ctx.closePath();
            ctx.moveTo(12, 10); ctx.lineTo(12, 14.5);
            ctx.moveTo(12, 17.4); ctx.lineTo(12, 17.6);
            ctx.stroke();
        } else if (p === "refresh") {
            ctx.beginPath();
            ctx.arc(12, 12, 7.5, 0.6, Math.PI * 1.75);
            ctx.stroke();
            ctx.beginPath();
            ctx.moveTo(17.8, 5.2); ctx.lineTo(19.2, 9.2); ctx.lineTo(15.1, 9.6);
            ctx.stroke();
        } else if (p === "close") {
            ctx.beginPath();
            ctx.moveTo(6, 6); ctx.lineTo(18, 18);
            ctx.moveTo(18, 6); ctx.lineTo(6, 18);
            ctx.stroke();
        } else if (p === "copy") {
            ctx.strokeRect(8.5, 8.5, 11, 11);
            ctx.beginPath();
            ctx.moveTo(15.5, 8.5); ctx.lineTo(15.5, 4.5);
            ctx.lineTo(4.5, 4.5); ctx.lineTo(4.5, 15.5); ctx.lineTo(8.5, 15.5);
            ctx.stroke();
        }
        ctx.restore();
    }
}
