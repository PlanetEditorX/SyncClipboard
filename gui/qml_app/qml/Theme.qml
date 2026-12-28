import QtQuick

QtObject {
    property bool dark: false

    readonly property color bg: dark ? "#070c16" : "#eef2f8"
    readonly property color sidebar: dark ? "#0b1220" : "#ffffff"
    readonly property color sidebarBorder: dark ? "#182338" : "#e4eaf3"
    readonly property color card: dark ? "#0f1728" : "#ffffff"
    readonly property color cardAlt: dark ? "#131e33" : "#f6f8fc"
    readonly property color border: dark ? "#1f2c45" : "#e2e8f0"
    readonly property color text: dark ? "#f1f5fb" : "#0f1b2d"
    readonly property color muted: dark ? "#96a6be" : "#64748b"
    readonly property color faint: dark ? "#64748b" : "#94a3b8"
    readonly property color accent: dark ? "#6aa5ff" : "#3b82f6"
    readonly property color accentStrong: dark ? "#6aa5ff" : "#2563eb"
    readonly property color accentSoft: dark ? "#10254a" : "#e8f1ff"
    readonly property color accentSoftBorder: dark ? "#1d447e" : "#cfe0ff"
    readonly property color teal: dark ? "#2dd4bf" : "#0ea5a4"
    readonly property color tealSoft: dark ? "#0b2a2c" : "#e6f8f7"
    readonly property color success: dark ? "#22c55e" : "#16a34a"
    readonly property color successSoft: dark ? "#0c2b1b" : "#e8f8ee"
    readonly property color orange: dark ? "#fbbf24" : "#f59e0b"
    readonly property color orangeSoft: dark ? "#2a2110" : "#fff6e5"
    readonly property color danger: dark ? "#f87171" : "#dc2626"
    readonly property color heroA: dark ? "#0c1930" : "#f2f8ff"
    readonly property color heroB: dark ? "#0a2429" : "#eefbfa"
    readonly property color heroGlow: dark ? "#3d3b82f6" : "#2e3b82f6"
    readonly property color scrollBar: dark ? "#334155" : "#cbd5e1"
    readonly property string fontFamily: "Microsoft YaHei UI"
}
