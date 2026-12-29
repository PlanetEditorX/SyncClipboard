package com.example.syncclipboard

import android.content.ContentResolver
import android.content.Context
import android.net.Uri
import android.provider.OpenableColumns
import android.util.Base64
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedInputStream
import java.io.BufferedOutputStream
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.nio.charset.StandardCharsets

class ProtocolClient(private val context: Context, private val config: AppConfig) {
    data class HttpResult(val code: Int, val body: String)
    data class RemoteFile(
        val filename: String,
        val downloadUrl: String,
        val clearUrl: String? = null,
        /** 目录共享里该文件相对根目录的子路径（来自 manifest 的 prefix）。 */
        val relativeDir: String = "",
    )
    data class OnlineClient(
        val name: String,
        val displayName: String,
        val ip: String,
        val port: Int,
        val os: String,
        val uploadUrl: String,
    )

    fun register(): HttpResult {
        val body = JSONObject()
            .put("file_server_port", config.localPort)
            .put("local_name", config.deviceName)
            .put("key", config.secret)
            .put("os", "Android")
        return postJson(config.endpoint("/register"), body)
    }

    fun sendText(text: String): HttpResult {
        val encoded = Base64.encodeToString(text.toByteArray(StandardCharsets.UTF_8), Base64.NO_WRAP)
        val body = JSONObject()
            .put("key", config.secret)
            .put("type", "text")
            .put("source", config.deviceName)
            .put("content", encoded)
            .put("encode", "base64")
        return postJson(config.endpoint("/text_sync"), body)
    }

    fun createSyncFolder(name: String): String {
        val body = JSONObject()
            .put("name", name)
            .put("device", config.deviceName)
        val result = postJson(
            config.endpoint("/folder_sync/create"),
            body,
            mapOf("key" to config.secret),
        )
        ensureSuccess(result)
        val json = JSONObject(result.body)
        if (json.optString("status") != "ok") {
            throw IOException(json.optString("message", "创建同步目录失败"))
        }
        val id = json.optString("folder_id")
        if (id.isBlank()) throw IOException("服务端未返回同步目录 ID")
        return id
    }

    fun folderManifest(folderId: String, since: Long? = null): JSONObject {
        val endpoint = Uri.parse(config.endpoint("/folder_sync/manifest/$folderId"))
            .buildUpon()
            .apply {
                appendQueryParameter("device", config.deviceName)
                if (since != null) appendQueryParameter("since", since.toString())
            }
            .build()
            .toString()
        val connection = open(endpoint, "GET", mapOf("key" to config.secret))
        return try {
            connection.connect()
            val result = HttpResult(connection.responseCode, readResponse(connection))
            ensureSuccess(result)
            JSONObject(result.body)
        } finally {
            connection.disconnect()
        }
    }

    fun folderCommit(
        folderId: String,
        baseRevision: Long,
        changes: JSONArray,
    ): HttpResult {
        val body = JSONObject()
            .put("folder_id", folderId)
            .put("device", config.deviceName)
            .put("base_revision", baseRevision)
            .put("changes", changes)
        return postJson(
            config.endpoint("/folder_sync/commit"),
            body,
            mapOf("key" to config.secret),
        )
    }

    fun putFolderBlob(
        folderId: String,
        sha256: String,
        length: Long,
        openInput: () -> java.io.InputStream,
    ): HttpResult {
        val url = Uri.parse(config.endpoint("/folder_sync/blob/$folderId/$sha256"))
            .buildUpon()
            .appendQueryParameter("device", config.deviceName)
            .build()
            .toString()
        val connection = open(url, "PUT", mapOf("key" to config.secret))
        connection.readTimeout = 10 * 60_000
        return try {
            connection.doOutput = true
            connection.setRequestProperty("Content-Type", "application/octet-stream")
            if (length >= 0L) connection.setFixedLengthStreamingMode(length)
            val deadline = System.currentTimeMillis() + TRANSFER_DEADLINE_MS
            openInput().use { input ->
                connection.outputStream.use { output ->
                    val buffer = ByteArray(256 * 1024)
                    while (true) {
                        if (System.currentTimeMillis() > deadline) {
                            throw IOException("上传超时：${length} 字节未能在限时内完成")
                        }
                        val read = input.read(buffer)
                        if (read < 0) break
                        output.write(buffer, 0, read)
                    }
                }
            }
            val result = HttpResult(connection.responseCode, readResponse(connection))
            ensureSuccess(result)
            result
        } finally {
            connection.disconnect()
        }
    }

    fun downloadFolderBlob(
        folderId: String,
        sha256: String,
        sink: java.io.OutputStream,
    ) {
        val url = Uri.parse(config.endpoint("/folder_sync/blob/$folderId/$sha256"))
            .buildUpon()
            .appendQueryParameter("device", config.deviceName)
            .build()
            .toString()
        val connection = open(url, "GET", mapOf("key" to config.secret))
        connection.readTimeout = 10 * 60_000
        try {
            connection.connect()
            val code = connection.responseCode
            if (code !in 200..299) {
                throw IOException("下载同步文件失败 HTTP $code: ${readResponse(connection)}")
            }
            val deadline = System.currentTimeMillis() + TRANSFER_DEADLINE_MS
            connection.inputStream.use { input ->
                val buffer = ByteArray(256 * 1024)
                while (true) {
                    if (System.currentTimeMillis() > deadline) {
                        throw IOException("下载超时：文件未能在限时内完成")
                    }
                    val read = input.read(buffer)
                    if (read < 0) break
                    sink.write(buffer, 0, read)
                }
            }
        } finally {
            connection.disconnect()
        }
    }

    fun getOnlineClients(): List<OnlineClient> {
        val endpoint = Uri.parse(config.endpoint("/clients/online"))
            .buildUpon()
            .appendQueryParameter("source", config.deviceName)
            .appendQueryParameter("source_port", config.localPort.toString())
            .build()
            .toString()
        val connection = open(
            endpoint,
            "GET",
            mapOf("key" to config.secret),
        )
        return try {
            connection.connect()
            val result = HttpResult(connection.responseCode, readResponse(connection))
            AppState.log(
                context,
                "[调试] 可发送客户端响应 ${result.code}: ${result.body.take(800)}",
                isDebug = true,
            )
            ensureSuccess(result)

            val root = JSONObject(result.body)
            if (!root.optString("status").equals("ok", ignoreCase = true)) {
                throw IOException(root.optString("message", "获取可发送客户端失败"))
            }

            val items = root.optJSONArray("clients")
                ?: throw IOException("服务器响应缺少 clients 数组，请同步升级服务器")

            buildList {
                for (i in 0 until items.length()) {
                    val item = items.optJSONObject(i)
                        ?: throw IOException("clients[$i] 不是有效对象")
                    val name = item.optString("name").trim()
                    val displayName = item.optString("display_name").trim()
                    val ip = item.optString("ip").trim()
                    val port = item.optInt("port", -1)
                    val osName = item.optString("os").trim()
                    val uploadUrl = item.optString("upload_url").trim()

                    if (
                        name.isEmpty() ||
                        displayName.isEmpty() ||
                        ip.isEmpty() ||
                        port <= 0 ||
                        osName.isEmpty() ||
                        uploadUrl.isEmpty()
                    ) {
                        throw IOException("clients[$i] 字段不完整")
                    }

                    // iOS 只能主动轮询拉取，不能作为文件直传目标。
                    if (osName.equals("iOS", ignoreCase = true) ||
                        osName.equals("iPadOS", ignoreCase = true)
                    ) {
                        AppState.log(context, "服务器返回了不可直传的 iOS 目标，已拒绝：$displayName")
                        continue
                    }

                    add(
                        OnlineClient(
                            name = name,
                            displayName = displayName,
                            ip = ip,
                            port = port,
                            os = osName,
                            uploadUrl = uploadUrl,
                        ),
                    )
                }
            }
        } finally {
            connection.disconnect()
        }
    }

    fun requestFiles(): List<RemoteFile> {
        val body = JSONObject()
            .put("key", config.secret)
            .put("type", "file")
            .put("source", config.deviceName)
        AppState.log(context, "[调试] 请求列表: $body", isDebug = true)
        val result = postJson(config.endpoint("/request_file"), body, mapOf("key" to config.secret))
        AppState.log(context, "[调试] 列表响应: ${result.body.take(200)}", isDebug = true)
        val root = JSONObject(result.body)
        val files = root.optJSONArray("files")
            ?: return parseRemoteFiles(root.opt("files") ?: root)

        val list = mutableListOf<RemoteFile>()
        var hasFolder = false
        for (i in 0 until files.length()) {
            val item = files.optJSONObject(i) ?: continue
            // 目录条目只有 manifest_url，没有可下载的 download_url：
            // 必须先取清单再逐文件下载，绝不能把 manifest 地址当文件存下来。
            if (item.optString("kind").equals("folder", ignoreCase = true)) {
                hasFolder = true
                continue
            }
            parseRemoteFile(item, i.toString())?.let(list::add)
        }
        if (hasFolder) list.addAll(fetchFolderFiles(root, files))
        return list
    }

    /** 取目录清单并摊平成 RemoteFile；每个文件带上相对目录以便重建层级。 */
    private fun fetchFolderFiles(root: JSONObject, files: JSONArray): List<RemoteFile> {
        val urls = mutableListOf<String>()
        // 顶层合并清单覆盖所有目录，优先用它（一层循环就能拿全）。
        root.optString("manifest_batch_url").takeIf { it.isNotBlank() }?.let(urls::add)
        if (urls.isEmpty()) {
            // 多个来源时服务端给不出合并清单，退回逐目录取各自的 manifest_url。
            for (i in 0 until files.length()) {
                val item = files.optJSONObject(i) ?: continue
                if (!item.optString("kind").equals("folder", ignoreCase = true)) continue
                item.optString("manifest_url").takeIf { it.isNotBlank() }?.let(urls::add)
            }
            if (urls.isEmpty()) {
                root.optString("manifest_url").takeIf { it.isNotBlank() }?.let(urls::add)
            }
        }
        if (urls.isEmpty()) {
            AppState.log(context, "目录共享没给清单地址，无法取文件（请升级服务端）")
            return emptyList()
        }

        val out = mutableListOf<RemoteFile>()
        for (url in urls) {
            try {
                val payload = getJson(url)
                if (!payload.optString("status").equals("ok", ignoreCase = true)) {
                    AppState.log(context, "目录清单返回异常：$url / ${payload.optString("message")}")
                    continue
                }
                val entries = payload.optJSONArray("entries") ?: continue
                for (j in 0 until entries.length()) {
                    val entry = entries.optJSONObject(j) ?: continue
                    val fileUrl = entry.optString("url").takeIf { it.isNotBlank() } ?: continue
                    val name = entry.optString("name").ifBlank { "download-$j" }
                    val prefix = entry.optString("prefix")
                        .ifBlank { entry.optString("dir") }
                        .replace('\\', '/')
                        .removePrefix("/")
                        .removeSuffix("/")
                    out.add(
                        RemoteFile(
                            filename = name,
                            downloadUrl = fileUrl,
                            relativeDir = prefix,
                        )
                    )
                }
                AppState.log(context, "目录清单 $url -> ${entries.length()} 个文件")
            } catch (e: Exception) {
                AppState.log(context, "目录清单拉取失败：$url / ${e.message}")
            }
        }
        if (out.isEmpty()) {
            root.optString("manifest_batch_error").takeIf { it.isNotBlank() }?.let {
                AppState.log(context, "目录同步失败：$it")
            }
        }
        return out
    }

    private fun getJson(url: String): JSONObject {
        val connection = open(url, "GET", mapOf("key" to config.secret))
        return try {
            connection.connect()
            val result = HttpResult(connection.responseCode, readResponse(connection))
            ensureSuccess(result)
            JSONObject(result.body)
        } finally {
            connection.disconnect()
        }
    }

    fun download(remote: RemoteFile, onProgress: ((Long, Long) -> Unit)? = null): Uri {
        val connection = open(
            remote.downloadUrl,
            "GET",
            mapOf("source" to config.deviceName, "key" to config.secret),
        )
        try {
            connection.connect()
            if (connection.responseCode !in (200..299)) {
                throw IOException("下载失败 HTTP ${connection.responseCode}: ${readResponse(connection)}")
            }
            val saved = DownloadStore.save(
                context = context,
                treeUriText = config.downloadTreeUri,
                filename = remote.filename,
                relativeDir = remote.relativeDir,
                mimeType = connection.contentType,
                source = BufferedInputStream(connection.inputStream),
                totalBytes = connection.contentLengthLong,
                onProgress = onProgress,
            )
            remote.clearUrl?.takeIf { it.isNotBlank() }?.let { clearRemote(it) }
            return saved
        } finally {
            connection.disconnect()
        }
    }

    fun clearRemote(url: String): HttpResult {
        val connection = open(url, "GET", mapOf("source" to config.deviceName, "key" to config.secret))
        return try {
            connection.connect()
            val result = HttpResult(connection.responseCode, readResponse(connection))
            result.also(::ensureSuccess)
        } finally {
            connection.disconnect()
        }
    }

    fun upload(uri: Uri, targetUrl: String, targetName: String = ""): HttpResult {
        val resolver = context.contentResolver
        val displayName = queryName(resolver, uri) ?: "upload-${System.currentTimeMillis()}"
        val mime = resolver.getType(uri) ?: "application/octet-stream"
        val length = querySize(resolver, uri)
        return uploadStream(displayName, mime, length, targetUrl, targetName) {
            resolver.openInputStream(uri) ?: throw IOException("无法读取文件：$uri")
        }
    }

    fun upload(
        file: File,
        targetUrl: String,
        targetName: String = "",
        mimeType: String = "application/octet-stream",
    ): HttpResult = uploadStream(file.name, mimeType, file.length(), targetUrl, targetName) { file.inputStream() }

    /**
     * 服务器文件上传协议：
     * - PUT 原始二进制请求体（不是 multipart/form-data）
     * - key/source/target 放在请求头
     * - filename 放在 URL 查询参数
     *
     * Android 中转地址形如：
     * /upload_file_to_download?redirect=http://android:8080/upload_file
     * 服务器会从 redirect 内层 URL 的 filename 参数读取文件名，所以这里必须把
     * filename 写入 redirect，而不是只写在外层查询参数。
     */
    private fun uploadStream(
        filename: String,
        mimeType: String,
        length: Long,
        targetUrl: String,
        targetName: String,
        input: () -> java.io.InputStream,
    ): HttpResult {
        val url = buildUploadUrl(targetUrl.trim(), filename)
        if (!(url.startsWith("http://") || url.startsWith("https://"))) {
            throw IOException("无效的客户端上传地址：$url")
        }

        val encodedSource = Uri.encode(config.deviceName)
        val encodedTarget = Uri.encode(targetName)
        AppState.log(
            context,
            "[调试] PUT 原始文件 -> $url\n文件: $filename ($length bytes)\n目标: $targetName",
            isDebug = true,
        )
        val headers = buildMap {
            put("key", config.secret)
            put("source", encodedSource)
            if (targetName.isNotBlank()) put("target", encodedTarget)
        }
        if (length <= 0L) {
            return uploadUnchunked(url, filename, mimeType, length, headers, input)
        }
        var offset = 0L
        var failures = 0
        var offsetResets = 0
        while (offset < length) {
            val chunkSize = minOf(UPLOAD_CHUNK_SIZE.toLong(), length - offset).toInt()
            val end = offset + chunkSize - 1
            val chunkHeaders = headers + mapOf("Content-Range" to "bytes $offset-$end/$length")
            val result: HttpResult
            try {
                result = uploadChunk(url, chunkHeaders, mimeType, input, offset, chunkSize)
            } catch (exc: IOException) {
                failures += 1
                if (failures > UPLOAD_MAX_RETRIES) throw exc
                AppState.log(context, "上传中断，将从 $offset 续传（第 $failures 次重试）：${exc.message}")
                Thread.sleep(300L * failures)
                continue
            }
            if (result.code == 202) {
                val next = parseNextOffset(result.body) ?: (offset + chunkSize)
                offset = next
                failures = 0
                continue
            }
            if (result.code in 200..299) {
                AppState.log(context, "[调试] 文件上传响应 ${result.code}: ${result.body.take(500)}", isDebug = true)
                return result
            }
            val next = parseNextOffset(result.body)
            if (result.code in 400..499 && next != null && next != offset) {
                if (next < offset) {
                    offsetResets += 1
                    if (offsetResets > UPLOAD_MAX_RETRIES) {
                        throw IOException("服务端续传偏移反复回退：HTTP ${result.code}: ${result.body.take(500)}")
                    }
                } else {
                    offsetResets = 0
                }
                AppState.log(context, "服务端期望偏移 $next，校准后继续上传")
                offset = next
                failures = 0
                continue
            }
            if (result.code >= 500 && failures < UPLOAD_MAX_RETRIES) {
                failures += 1
                Thread.sleep(300L * failures)
                continue
            }
            throw IOException("HTTP ${result.code}: ${result.body.take(500)}")
        }
        throw IOException("服务端未确认上传完成，停止在偏移 $offset/$length")
    }

    private fun uploadUnchunked(
        url: String,
        filename: String,
        mimeType: String,
        length: Long,
        headers: Map<String, String>,
        input: () -> java.io.InputStream,
    ): HttpResult {
        val connection = open(url, "PUT", headers)
        try {
            connection.doOutput = true
            connection.setRequestProperty("Content-Type", mimeType.ifBlank { "application/octet-stream" })
            if (length >= 0L) {
                connection.setFixedLengthStreamingMode(length)
            } else {
                connection.setChunkedStreamingMode(256 * 1024)
            }
            BufferedOutputStream(connection.outputStream).use { out ->
                input().use { stream -> stream.copyTo(out, 256 * 1024) }
            }
            val result = HttpResult(connection.responseCode, readResponse(connection))
            AppState.log(context, "[调试] 文件上传响应 ${result.code}: ${result.body.take(500)}", isDebug = true)
            return result.also(::ensureSuccess)
        } finally {
            connection.disconnect()
        }
    }

    private fun uploadChunk(
        url: String,
        headers: Map<String, String>,
        mimeType: String,
        input: () -> java.io.InputStream,
        offset: Long,
        chunkSize: Int,
    ): HttpResult {
        val connection = open(url, "PUT", headers)
        try {
            connection.doOutput = true
            connection.setRequestProperty("Content-Type", mimeType.ifBlank { "application/octet-stream" })
            connection.setFixedLengthStreamingMode(chunkSize)
            val buffer = ByteArray(chunkSize)
            input().use { stream ->
                skipFully(stream, offset)
                var read = 0
                while (read < chunkSize) {
                    val count = stream.read(buffer, read, chunkSize - read)
                    if (count < 0) throw IOException("文件在偏移 $offset 处提前结束")
                    read += count
                }
            }
            BufferedOutputStream(connection.outputStream).use { it.write(buffer) }
            return HttpResult(connection.responseCode, readResponse(connection))
        } finally {
            connection.disconnect()
        }
    }

    private fun skipFully(stream: java.io.InputStream, offset: Long) {
        var remaining = offset
        val scratch = ByteArray(8192)
        while (remaining > 0L) {
            val skipped = stream.skip(remaining)
            if (skipped > 0L) {
                remaining -= skipped
                continue
            }
            val read = stream.read(scratch, 0, minOf(scratch.size.toLong(), remaining).toInt())
            if (read < 0) throw IOException("无法定位到上传偏移 $offset")
            remaining -= read
        }
    }

    private fun parseNextOffset(body: String): Long? = try {
        val value = JSONObject(body).optLong("next_offset", -1L)
        if (value >= 0L) value else null
    } catch (exc: Exception) {
        null
    }

    private fun buildUploadUrl(targetUrl: String, filename: String): String {
        if (!(targetUrl.startsWith("http://") || targetUrl.startsWith("https://"))) {
            throw IOException("无效的客户端上传地址：$targetUrl")
        }

        val outer = Uri.parse(targetUrl)
        val redirect = outer.getQueryParameter("redirect")
        if (redirect.isNullOrBlank()) {
            return replaceQueryParameter(outer, "filename", filename).toString()
        }

        val redirectWithFilename = replaceQueryParameter(Uri.parse(redirect), "filename", filename).toString()
        return replaceQueryParameter(outer, "redirect", redirectWithFilename).toString()
    }

    private fun replaceQueryParameter(uri: Uri, name: String, value: String): Uri {
        val rebuilt = uri.buildUpon().clearQuery()
        uri.queryParameterNames.forEach { existingName ->
            if (existingName == name) return@forEach
            uri.getQueryParameters(existingName).forEach { existingValue ->
                rebuilt.appendQueryParameter(existingName, existingValue)
            }
        }
        rebuilt.appendQueryParameter(name, value)
        return rebuilt.build()
    }

    private fun postJson(url: String, body: JSONObject, headers: Map<String, String> = emptyMap()): HttpResult {
        AppState.log(context, "[调试] POST JSON -> $url\nBody: $body\nHeaders: $headers", isDebug = true)
        val connection = open(url, "POST", headers)
        return try {
            connection.doOutput = true
            connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
            val bytes = body.toString().toByteArray(StandardCharsets.UTF_8)
            connection.setFixedLengthStreamingMode(bytes.size)
            BufferedOutputStream(connection.outputStream).use { it.write(bytes) }
            val result = HttpResult(connection.responseCode, readResponse(connection))
            AppState.log(context, "[调试] 响应 ${result.code}: ${result.body.take(500)}", isDebug = true)
            result.also(::ensureSuccess)
        } finally {
            connection.disconnect()
        }
    }

    private fun open(url: String, method: String, headers: Map<String, String> = emptyMap()): HttpURLConnection {
        val connection = URL(url).openConnection() as HttpURLConnection
        connection.requestMethod = method
        connection.connectTimeout = 15_000
        connection.readTimeout = 60_000
        connection.instanceFollowRedirects = true
        connection.setRequestProperty(
            "User-Agent",
            "SyncClipboardAndroid/${BuildConfig.VERSION_NAME} (Android)"
        )
        headers.forEach { (name, value) -> connection.setRequestProperty(name, value) }
        return connection
    }

    private fun parseRemoteFiles(value: Any): List<RemoteFile> {
        val result = mutableListOf<RemoteFile>()
        when (value) {
            is JSONArray -> for (i in 0 until value.length()) {
                val item = value.optJSONObject(i) ?: continue
                parseRemoteFile(item, i.toString())?.let(result::add)
            }
            is JSONObject -> {
                if (value.has("download_url")) {
                    parseRemoteFile(value, value.optString("filename", "download"))?.let(result::add)
                } else {
                    val keys = value.keys()
                    while (keys.hasNext()) {
                        val key = keys.next()
                        val item = value.optJSONObject(key) ?: continue
                        parseRemoteFile(item, key)?.let(result::add)
                    }
                }
            }
        }
        return result
    }

    private fun parseRemoteFile(item: JSONObject, fallbackName: String): RemoteFile? {
        val url = item.optString("download_url").takeIf { it.isNotBlank() } ?: return null
        val name = item.optString("filename")
            .ifBlank { item.optString("name") }
            .ifBlank { fallbackName }
        return RemoteFile(name, url, item.optString("clear_url").takeIf { it.isNotBlank() })
    }

    private fun readResponse(connection: HttpURLConnection): String {
        val input = if (connection.responseCode in (200..399)) connection.inputStream else connection.errorStream
        if (input == null) return ""
        return input.use { stream ->
            val out = ByteArrayOutputStream()
            stream.copyTo(out)
            out.toString(StandardCharsets.UTF_8.name())
        }
    }

    private fun ensureSuccess(result: HttpResult) {
        if (result.code !in (200..299)) throw IOException("HTTP ${result.code}: ${result.body.take(500)}")
    }

    private fun queryName(resolver: ContentResolver, uri: Uri): String? =
        resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { cursor ->
            if (cursor.moveToFirst()) cursor.getString(0) else null
        }

    private fun querySize(resolver: ContentResolver, uri: Uri): Long =
        resolver.query(uri, arrayOf(OpenableColumns.SIZE), null, null, null)?.use { cursor ->
            if (cursor.moveToFirst() && !cursor.isNull(0)) cursor.getLong(0) else -1L
        } ?: -1L

    companion object {
        private const val UPLOAD_CHUNK_SIZE = 1024 * 1024
        private const val UPLOAD_MAX_RETRIES = 4
        private const val TRANSFER_DEADLINE_MS = 2 * 60_000L

        fun claimPairToken(serverUrl: String, token: String): String {
            val url = serverUrl.trim().trimEnd('/') + "/pair/claim"
            val connection = URL(url).openConnection() as HttpURLConnection
            connection.requestMethod = "POST"
            connection.connectTimeout = 15_000
            connection.readTimeout = 15_000
            connection.instanceFollowRedirects = true
            connection.doOutput = true
            connection.setRequestProperty(
                "User-Agent",
                "SyncClipboardAndroid/${BuildConfig.VERSION_NAME} (Android)",
            )
            connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
            val body = JSONObject().put("token", token).toString()
            return try {
                connection.outputStream.use { it.write(body.toByteArray(StandardCharsets.UTF_8)) }
                val code = connection.responseCode
                val stream = if (code in 200..299) connection.inputStream else connection.errorStream
                val out = ByteArrayOutputStream()
                stream?.use { it.copyTo(out) }
                val text = out.toString(StandardCharsets.UTF_8.name())
                if (code !in 200..299) throw IOException("HTTP $code: ${text.take(200)}")
                val json = JSONObject(text)
                if (json.optString("status") != "ok") {
                    throw IOException(json.optString("message", "配对失败"))
                }
                json.optString("key").also {
                    if (it.isBlank()) throw IOException("服务端未返回密钥")
                }
            } finally {
                connection.disconnect()
            }
        }
    }

}
