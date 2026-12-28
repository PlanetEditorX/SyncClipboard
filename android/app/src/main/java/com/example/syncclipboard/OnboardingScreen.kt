package com.example.syncclipboard

import android.content.ComponentName
import android.content.Context
import android.os.Build
import android.os.PowerManager
import android.provider.Settings
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.ElevatedCard
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.app.NotificationManagerCompat

internal fun isAccessibilityServiceEnabled(context: Context): Boolean {
    val enabled = Settings.Secure.getString(
        context.contentResolver,
        Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES,
    ).orEmpty()
    if (enabled.isBlank()) return false
    val component = ComponentName(context, SyncAccessibilityService::class.java)
    val flattened = component.flattenToString()
    val short = component.flattenToShortString()
    return enabled.split(':').any {
        val item = it.trim()
        item.equals(flattened, ignoreCase = true) ||
            item.equals(short, ignoreCase = true) ||
            (item.contains(context.packageName, ignoreCase = true) &&
                item.contains("SyncAccessibilityService", ignoreCase = true))
    }
}

internal fun isOverlayPermissionGranted(context: Context): Boolean =
    Build.VERSION.SDK_INT < 23 || Settings.canDrawOverlays(context)

internal fun areNotificationsGranted(context: Context): Boolean =
    NotificationManagerCompat.from(context).areNotificationsEnabled()

internal fun isBatteryOptimizationIgnored(context: Context): Boolean =
    context.getSystemService(PowerManager::class.java)
        .isIgnoringBatteryOptimizations(context.packageName)

@Composable
internal fun OnboardingScreen(
    initialConfig: AppConfig,
    permissionVersion: Int,
    onScanPairing: () -> Unit,
    onOpenAccessibility: () -> Unit,
    onOpenOverlay: () -> Unit,
    onRequestNotification: () -> Unit,
    onOpenBatterySettings: () -> Unit,
    onComplete: (AppConfig) -> Unit,
    onSkip: () -> Unit,
) {
    val context = LocalContext.current
    var step by rememberSaveable { mutableStateOf(0) }
    var serverUrl by rememberSaveable { mutableStateOf(initialConfig.serverUrl) }
    var secret by rememberSaveable { mutableStateOf(initialConfig.secret) }
    var deviceName by rememberSaveable { mutableStateOf(initialConfig.deviceName) }
    var error by rememberSaveable { mutableStateOf("") }

    LaunchedEffect(initialConfig.serverUrl, initialConfig.secret) {
        serverUrl = initialConfig.serverUrl
        secret = initialConfig.secret
        deviceName = initialConfig.deviceName
    }

    val accessibilityOn = remember(permissionVersion, step) {
        isAccessibilityServiceEnabled(context)
    }
    val overlayOn = remember(permissionVersion, step) {
        isOverlayPermissionGranted(context)
    }
    val notifyOn = remember(permissionVersion, step) {
        areNotificationsGranted(context)
    }
    val batteryOn = remember(permissionVersion, step) {
        isBatteryOptimizationIgnored(context)
    }

    fun candidate(): AppConfig = initialConfig.copy(
        serverUrl = serverUrl.trim().trimEnd('/'),
        secret = secret,
        deviceName = deviceName.trim().ifBlank { AppConfig.defaultDeviceName(context) },
        onboardingCompleted = true,
    )

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(MaterialTheme.colorScheme.background)
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 18.dp, vertical = 24.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Column {
                Text(
                    text = "欢迎使用 SyncClipboard",
                    style = MaterialTheme.typography.headlineSmall,
                    fontWeight = FontWeight.Bold,
                )
                Text(
                    text = "步骤 ${step + 1} / 3 · " + when (step) {
                        0 -> "连接电脑"
                        1 -> "授予系统权限"
                        else -> "了解使用方式"
                    },
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            TextButton(onClick = onSkip) {
                Text("暂时跳过")
            }
        }

        when (step) {
            0 -> {
                ElevatedCard(
                    shape = RoundedCornerShape(18.dp),
                    colors = CardDefaults.elevatedCardColors(),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Column(
                        modifier = Modifier.padding(16.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        Text(
                            text = "连接到电脑",
                            style = MaterialTheme.typography.titleMedium,
                            fontWeight = FontWeight.SemiBold,
                        )
                        Text(
                            text = "在电脑端打开 SyncClipboard 面板，点击「扫码配对」生成二维码，用下方按钮扫码即可自动填入服务器地址与密钥；也可以手动填写。",
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                        OutlinedButton(
                            onClick = onScanPairing,
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Text("扫码配对")
                        }
                        OutlinedTextField(
                            value = serverUrl,
                            onValueChange = { serverUrl = it; error = "" },
                            modifier = Modifier.fillMaxWidth(),
                            singleLine = true,
                            label = { Text("服务器地址") },
                            supportingText = { Text("例如 http://192.168.1.10:8000") },
                        )
                        OutlinedTextField(
                            value = secret,
                            onValueChange = { secret = it; error = "" },
                            modifier = Modifier.fillMaxWidth(),
                            singleLine = true,
                            label = { Text("共享密钥") },
                        )
                        OutlinedTextField(
                            value = deviceName,
                            onValueChange = { deviceName = it },
                            modifier = Modifier.fillMaxWidth(),
                            singleLine = true,
                            label = { Text("设备名称") },
                            supportingText = { Text("默认使用手机系统设备名称") },
                        )
                        if (error.isNotBlank()) {
                            Text(
                                text = error,
                                color = MaterialTheme.colorScheme.error,
                                style = MaterialTheme.typography.bodySmall,
                            )
                        }
                    }
                }
                Button(
                    onClick = {
                        val url = serverUrl.trim().trimEnd('/')
                        if (!(url.startsWith("http://") || url.startsWith("https://"))) {
                            error = "服务器地址必须以 http:// 或 https:// 开头"
                        } else if (secret.isBlank()) {
                            error = "请填写共享密钥（或扫码配对）"
                        } else {
                            error = ""
                            step = 1
                        }
                    },
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(12.dp),
                ) {
                    Text("下一步：系统权限")
                }
            }
            1 -> {
                ElevatedCard(
                    shape = RoundedCornerShape(18.dp),
                    colors = CardDefaults.elevatedCardColors(),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Column(
                        modifier = Modifier.padding(16.dp),
                        verticalArrangement = Arrangement.spacedBy(12.dp),
                    ) {
                        Text(
                            text = "授予必要权限",
                            style = MaterialTheme.typography.titleMedium,
                            fontWeight = FontWeight.SemiBold,
                        )
                        Text(
                            text = "Android 10 及以上系统限制后台读取剪贴板。开启无障碍后才能在其它 App 里复制文字时自动同步；悬浮窗用于备用读取。",
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                        PermissionRow(
                            title = "无障碍服务（建议开启）",
                            description = "检测复制操作并触发同步，是后台自动同步的关键权限",
                            enabled = accessibilityOn,
                            onAction = onOpenAccessibility,
                        )
                        PermissionRow(
                            title = "悬浮窗权限（备用）",
                            description = "无法使用无障碍时，用透明悬浮窗取得焦点读取剪贴板",
                            enabled = overlayOn,
                            onAction = onOpenOverlay,
                        )
                        PermissionRow(
                            title = "通知权限",
                            description = "显示常驻运行通知，方便使用「同步剪贴板」按钮",
                            enabled = notifyOn,
                            onAction = onRequestNotification,
                        )
                        PermissionRow(
                            title = "忽略电池优化（建议）",
                            description = "避免系统在息屏或后台时限制服务运行",
                            enabled = batteryOn,
                            onAction = onOpenBatterySettings,
                        )
                        if (!accessibilityOn && !overlayOn) {
                            Text(
                                text = "当前无障碍与悬浮窗均未开启：手机复制的内容可能无法自动同步，只能在前台或手动点「同步剪贴板」。",
                                color = MaterialTheme.colorScheme.error,
                                style = MaterialTheme.typography.bodySmall,
                            )
                        }
                    }
                }
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    OutlinedButton(
                        onClick = { step = 0 },
                        modifier = Modifier.weight(1f),
                    ) {
                        Text("上一步")
                    }
                    Button(
                        onClick = { step = 2 },
                        modifier = Modifier.weight(1f),
                        shape = RoundedCornerShape(12.dp),
                    ) {
                        Text("下一步：使用说明")
                    }
                }
            }
            else -> {
                ElevatedCard(
                    shape = RoundedCornerShape(18.dp),
                    colors = CardDefaults.elevatedCardColors(),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Column(
                        modifier = Modifier.padding(16.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        Text(
                            text = "开始使用",
                            style = MaterialTheme.typography.titleMedium,
                            fontWeight = FontWeight.SemiBold,
                        )
                        UsageLine("1", "点击「完成并启动同步」后会常驻通知栏运行，保持该通知不被系统清理即可。")
                        UsageLine("2", "在任意 App 复制文字，会自动同步到其它设备；若没有触发，可下拉通知点击「同步剪贴板」。")
                        UsageLine("3", "在 App 的「手动发送」中可立即发送文字、当前剪贴板，或选择文件发送给在线设备。")
                        UsageLine("4", "电脑发布的文件会在通知中提示，也可在 App 中下载；后续可随时在「权限与系统设置」重新查看本引导。")
                    }
                }
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    OutlinedButton(
                        onClick = { step = 1 },
                        modifier = Modifier.weight(1f),
                    ) {
                        Text("上一步")
                    }
                    Button(
                        onClick = { onComplete(candidate()) },
                        modifier = Modifier.weight(1.4f),
                        shape = RoundedCornerShape(12.dp),
                    ) {
                        Text("完成并启动同步")
                    }
                }
            }
        }
        Spacer(Modifier.height(8.dp))
    }
}

@Composable
private fun PermissionRow(
    title: String,
    description: String,
    enabled: Boolean,
    onAction: () -> Unit,
) {
    ElevatedCard(
        shape = RoundedCornerShape(14.dp),
        colors = CardDefaults.elevatedCardColors(
            containerColor = MaterialTheme.colorScheme.surfaceVariant,
        ),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(
            modifier = Modifier.padding(12.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Text(
                    text = title,
                    style = MaterialTheme.typography.titleSmall,
                    fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.weight(1f),
                )
                Text(
                    text = if (enabled) "已开启" else "未开启",
                    color = if (enabled) Color(0xFF1B8A3C) else MaterialTheme.colorScheme.error,
                    style = MaterialTheme.typography.labelMedium,
                    fontWeight = FontWeight.SemiBold,
                )
            }
            Text(
                text = description,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            if (!enabled) {
                OutlinedButton(
                    onClick = onAction,
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Text("去开启")
                }
            }
        }
    }
}

@Composable
private fun UsageLine(index: String, text: String) {
    Row(verticalAlignment = Alignment.Top) {
        Text(
            text = "$index.",
            fontWeight = FontWeight.Bold,
            fontSize = 13.sp,
            fontFamily = FontFamily.Monospace,
            color = MaterialTheme.colorScheme.primary,
        )
        Text(
            text = " $text",
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurface,
        )
    }
}
