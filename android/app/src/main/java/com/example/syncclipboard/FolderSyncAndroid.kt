package com.example.syncclipboard

import android.content.Context
import android.net.Uri
import androidx.documentfile.provider.DocumentFile
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.security.MessageDigest
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

data class AndroidFolderEntry(
    val folderId: String,
    val name: String,
    val treeUri: String,
    val enabled: Boolean = true,
    val syncDeletes: Boolean = false,
    val direction: String = "both",
) {
    val directionLabel: String
        get() = when (direction) {
            "upload" -> "仅上传"
            "download" -> "仅下载"
            else -> "双向"
        }

    val modeLabel: String
        get() = when {
            direction == "both" && syncDeletes -> "双向带删除"
            direction == "both" -> "双向同步"
            direction == "upload" && syncDeletes -> "推送带删除"
            direction == "upload" -> "增量推送"
            direction == "download" && syncDeletes -> "拉取带删除"
            else -> "增量拉取"
        }
}

object AndroidFolderStore {
    private const val PREFS = "syncclipboard_folder_sync"
    private const val KEY_ENTRIES = "entries"

    fun load(context: Context): List<AndroidFolderEntry> {
        val raw = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getString(KEY_ENTRIES, "[]").orEmpty()
        val result = mutableListOf<AndroidFolderEntry>()
        runCatching {
            val array = JSONArray(raw)
            for (i in 0 until array.length()) {
                val item = array.optJSONObject(i) ?: continue
                val id = item.optString("folder_id")
                val tree = item.optString("tree_uri")
                if (id.isBlank() || tree.isBlank()) continue
                result += AndroidFolderEntry(
                    folderId = id,
                    name = item.optString("name").ifBlank { id },
                    treeUri = tree,
                    enabled = item.optBoolean("enabled", true),
                    syncDeletes = item.optBoolean("sync_deletes", false),
                    direction = item.optString("direction", "both").let {
                        if (it in listOf("both", "upload", "download")) it else "both"
                    },
                )
            }
        }
        return result
    }

    fun save(context: Context, entries: List<AndroidFolderEntry>) {
        val array = JSONArray()
        entries.forEach { entry ->
            array.put(
                JSONObject()
                    .put("folder_id", entry.folderId)
                    .put("name", entry.name)
                    .put("tree_uri", entry.treeUri)
                    .put("enabled", entry.enabled)
                    .put("sync_deletes", entry.syncDeletes)
                    .put("direction", entry.direction)
            )
        }
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .edit()
            .putString(KEY_ENTRIES, array.toString())
            .apply()
    }
}

/** 安卓 SAF 持续文件夹同步（基础双向 / 仅上传 / 仅下载）。 */
class AndroidFolderSyncManager(
    private val context: Context,
    private val clientProvider: () -> ProtocolClient?,
    private val log: (String, Boolean) -> Unit,
) {
    private val statePrefs =
        context.getSharedPreferences("syncclipboard_folder_sync_state", Context.MODE_PRIVATE)
    private val resolver get() = context.contentResolver

    private data class LocalFile(
        val rel: String,
        val doc: DocumentFile,
        val size: Long,
        val mtimeNs: Long,
        val sha: String,
    )

    private data class Push(
        val path: String,
        val sha: String,
        val size: Long,
        val mtimeNs: Long,
        val doc: DocumentFile,
        val skipUpload: Boolean = false,
    )

    private data class Pull(
        val path: String,
        val sha: String,
        val mtimeNs: Long,
        val size: Long = 0L,
    )

    private data class ConflictCopy(
        val path: String,
        val doc: DocumentFile,
    )

    private data class RenameOp(
        val path: String,
        val newPath: String,
        val sha: String,
        val size: Long,
        val mtimeNs: Long,
    )

    private data class LocalRename(
        val from: String,
        val to: String,
        val deleteSource: Boolean,
    )

    fun createFolder(name: String, treeUri: String): AndroidFolderEntry? {
        val client = clientProvider() ?: return null
        val ids = AndroidFolderStore.load(context).map { it.folderId }.toSet()
        val folderId = client.createSyncFolder(name.ifBlank { "手机同步目录" })
        if (folderId in ids) return null
        val entry = AndroidFolderEntry(
            folderId = folderId,
            name = name.ifBlank { "手机同步目录" },
            treeUri = treeUri,
        )
        AndroidFolderStore.save(context, AndroidFolderStore.load(context) + entry)
        log("已创建同步目录：$folderId", false)
        return entry
    }

    fun joinFolder(folderId: String, treeUri: String): AndroidFolderEntry? {
        val client = clientProvider() ?: return null
        val entries = AndroidFolderStore.load(context)
        if (entries.any { it.folderId == folderId }) return null
        val manifest = client.folderManifest(folderId)
        if (manifest.optString("status") != "ok") {
            throw IOException(manifest.optString("message", "同步目录不存在"))
        }
        val name = manifest.optString("name").ifBlank { folderId }
        val entry = AndroidFolderEntry(folderId = folderId, name = name, treeUri = treeUri)
        AndroidFolderStore.save(context, entries + entry)
        log("已加入同步目录：$name（$folderId）", false)
        return entry
    }

    fun syncAll() {
        val client = clientProvider() ?: return
        for (entry in AndroidFolderStore.load(context)) {
            if (!entry.enabled) continue
            runCatching { syncOne(client, entry) }
                .onFailure { log("同步目录 ${entry.name} 失败：${it.message}", false) }
        }
    }

    private fun syncOne(client: ProtocolClient, entry: AndroidFolderEntry) {
        val root = DocumentFile.fromTreeUri(context, Uri.parse(entry.treeUri))
        if (root == null || !root.exists() || !root.isDirectory) {
            throw IOException("同步目录无权限或不存在，请重新选择")
        }
        val state = loadState(entry.folderId)
        var revision = state.optLong("revision", 0L)
        val scanCache = state.optJSONObject("scan") ?: JSONObject()

        for (attempt in 1..3) {
            val local = scanFolder(root, entry.folderId, scanCache)
            val manifest = client.folderManifest(entry.folderId, null)
            if (manifest.optString("status") != "ok") {
                throw IOException(manifest.optString("message", "获取清单失败"))
            }
            val manifestRevision = manifest.optLong("revision", 0L)
            val remoteArray = manifest.optJSONArray("entries") ?: JSONArray()
            val remote = linkedMapOf<String, JSONObject>()
            for (i in 0 until remoteArray.length()) {
                val item = remoteArray.optJSONObject(i) ?: continue
                if (item.optBoolean("deleted", false)) continue
                val path = item.optString("path")
                if (path.isNotBlank()) remote[path] = item
            }
            val sinceRevision = if (attempt == 1) revision else manifestRevision
            val remoteDelta = fetchDelta(client, entry, sinceRevision, manifestRevision)
            val baseline = state.optJSONObject("files") ?: JSONObject()
            val plan = buildPlan(
                root, entry, local, baseline, remote, sinceRevision, remoteDelta,
            )
            val failed = executePlan(client, entry, root, local, plan)
            if (failed.isNotEmpty()) {
                for (path in failed) plan.newBaseline.remove(path)
                plan.pushes.removeAll { it.path in failed }
                plan.pulls.removeAll { it.path in failed }
                plan.deletesLocal.removeAll { it in failed }
                plan.deletesRemote.removeAll { it in failed }
                plan.renames.removeAll { it.path in failed || it.newPath in failed }
                plan.localRenames.removeAll { it.from in failed || it.to in failed }
            }
            val changes = JSONArray()
            plan.renames.forEach { rename ->
                changes.put(
                    JSONObject()
                        .put("op", "rename")
                        .put("path", rename.path)
                        .put("new_path", rename.newPath)
                )
            }
            plan.pushes.forEach { push ->
                changes.put(
                    JSONObject()
                        .put("op", "put")
                        .put("path", push.path)
                        .put("sha256", push.sha)
                        .put("size", push.size)
                        .put("mtime_ns", push.mtimeNs)
                )
            }
            plan.deletesRemote.forEach { path ->
                changes.put(JSONObject().put("op", "delete").put("path", path))
            }
            var newRevision = manifestRevision
            if (changes.length() > 0) {
                val result = client.folderCommit(entry.folderId, manifestRevision, changes)
                if (result.code == 409) {
                    log("同步目录 ${entry.name} 提交冲突，正在重试", false)
                    revision = manifestRevision
                    continue
                }
                if (result.code !in 200..299) {
                    throw IOException("提交失败 HTTP ${result.code}: ${result.body.take(160)}")
                }
                val json = JSONObject(result.body)
                if (json.optString("status") != "ok") {
                    throw IOException(json.optString("message", "提交失败"))
                }
                newRevision = json.optLong("revision", manifestRevision)
            }
            saveState(entry.folderId, newRevision, plan.newBaseline, scanCache)
            if (plan.pushes.isNotEmpty() || plan.pulls.isNotEmpty() ||
                plan.deletesLocal.isNotEmpty() || plan.deletesRemote.isNotEmpty() ||
                plan.renames.isNotEmpty() || plan.localRenames.isNotEmpty()
            ) {
                log(
                    "同步目录 ${entry.name}：上传 ${plan.pushes.size} / 下载 ${plan.pulls.size} / " +
                        "重命名 ${plan.renames.size + plan.localRenames.size} / " +
                        "删本地 ${plan.deletesLocal.size} / 删远端 ${plan.deletesRemote.size}（rev $newRevision）",
                    false,
                )
            }
            return
        }
        throw IOException("多次重试后仍无法提交")
    }

    private fun fetchDelta(
        client: ProtocolClient,
        entry: AndroidFolderEntry,
        sinceRevision: Long,
        manifestRevision: Long,
    ): Map<String, JSONObject> {
        if (sinceRevision <= 0L || sinceRevision >= manifestRevision) return emptyMap()
        val delta = client.folderManifest(entry.folderId, sinceRevision)
        if (delta.optString("status") != "ok") return emptyMap()
        val result = linkedMapOf<String, JSONObject>()
        val array = delta.optJSONArray("entries") ?: JSONArray()
        for (i in 0 until array.length()) {
            val item = array.optJSONObject(i) ?: continue
            val path = item.optString("path")
            if (path.isNotBlank()) result[path] = item
        }
        return result
    }

    private data class Plan(
        val pushes: MutableList<Push> = mutableListOf(),
        val pulls: MutableList<Pull> = mutableListOf(),
        val deletesLocal: MutableList<String> = mutableListOf(),
        val deletesRemote: MutableList<String> = mutableListOf(),
        val renames: MutableList<RenameOp> = mutableListOf(),
        val localRenames: MutableList<LocalRename> = mutableListOf(),
        val newBaseline: JSONObject = JSONObject(),
    )

    private fun buildPlan(
        root: DocumentFile,
        entry: AndroidFolderEntry,
        local: Map<String, LocalFile>,
        baseline: JSONObject,
        remote: Map<String, JSONObject>,
        revision: Long,
        remoteDelta: Map<String, JSONObject>,
    ): Plan {
        val plan = Plan()
        val direction = entry.direction
        if (direction == "upload") {
            val uploadPaths = (local.keys + baseline.keys().asSequence().toList()).toSet().sorted()
            for (path in uploadPaths) {
                val lf = local[path]
                val base = baseline.optJSONObject(path)
                if (lf == null) {
                    if (base != null && base.optString("state", "synced") == "synced" && entry.syncDeletes) {
                        plan.deletesRemote.add(path)
                    }
                    continue
                }
                plan.newBaseline.put(path, meta(lf.sha, lf.size, lf.mtimeNs))
                if (base == null || base.optString("sha256") != lf.sha) {
                    plan.pushes += Push(path, lf.sha, lf.size, lf.mtimeNs, lf.doc)
                }
            }
            return plan
        }

        if (direction == "download") {
            val handled = mutableSetOf<String>()
            detectRemoteRenames(entry, local, baseline, remote, remoteDelta, plan, handled)
            for ((path, item) in remote) {
                if (path in handled) continue
                val remoteSha = item.optString("sha256")
                val remoteSize = item.optLong("size", 0L)
                val remoteMtime = item.optLong("mtime_ns", 0L)
                val base = baseline.optJSONObject(path)
                val baseSha = base?.optString("sha256") ?: ""
                val lf = local[path]
                plan.newBaseline.put(path, meta(remoteSha, remoteSize, remoteMtime))
                if (baseSha == remoteSha) continue
                if (lf != null && lf.sha == remoteSha) continue
                if (lf != null && baseSha.isNotEmpty() && lf.sha != baseSha) {
                    // 本地改过且远端也改过：保留本地冲突副本，原路径取远端
                    val copy = createConflictCopy(root, path, lf.doc)
                    plan.pushes += Push(copy.path, lf.sha, lf.size, lf.mtimeNs, copy.doc)
                }
                plan.pulls += Pull(path, remoteSha, remoteMtime, remoteSize)
            }
            for (path in baseline.keys().asSequence().toList()) {
                if (path in handled) continue
                if (path in remote) continue
                val base = baseline.optJSONObject(path)
                plan.newBaseline.remove(path)
                if (entry.syncDeletes && local.containsKey(path) && base != null) {
                    plan.deletesLocal += path
                }
            }
            return plan
        }

        val handled = detectLocalRenames(entry, local, baseline, remote, plan)
        detectRemoteRenames(entry, local, baseline, remote, remoteDelta, plan, handled)
        val baselineKeys = baseline.keys().asSequence().toList()
        val allPaths = (local.keys + baselineKeys + remote.keys).toSet().sorted()
        for (path in allPaths) {
            if (path in handled) continue
            val lf = local[path]
            val base = baseline.optJSONObject(path)
            val remoteItem = remote[path]
            val baseSha = base?.optString("sha256") ?: ""
            val remoteSha = remoteItem?.optString("sha256") ?: ""
            val localChanged = lf != null && (base == null || lf.sha != baseSha)
            val remoteChanged = remoteItem != null && (base == null || remoteSha != baseSha)
            val remoteDeleted = remoteItem == null && base != null
            val localDeleted = lf == null && base != null

            if (remoteItem != null && !localChanged && !localDeleted) {
                if (lf != null && lf.sha == remoteSha) {
                    plan.newBaseline.put(path, meta(lf.sha, lf.size, lf.mtimeNs))
                    continue
                }
                plan.pulls += Pull(
                    path, remoteSha, remoteItem.optLong("mtime_ns", 0L),
                    remoteItem.optLong("size", 0L),
                )
                plan.newBaseline.put(path, meta(remoteSha, remoteItem.optLong("size", 0L), remoteItem.optLong("mtime_ns", 0L)))
                continue
            }
            if (remoteChanged && (localChanged || localDeleted)) {
                val safeRemote = remoteItem
                if (localChanged && lf != null) {
                    if (lf.sha == remoteSha) {
                        plan.newBaseline.put(path, meta(lf.sha, lf.size, lf.mtimeNs))
                    } else {
                        val copy = createConflictCopy(root, path, lf.doc)
                        plan.pushes += Push(copy.path, lf.sha, lf.size, lf.mtimeNs, copy.doc)
                        plan.pulls += Pull(
                            path, remoteSha, safeRemote?.optLong("mtime_ns", 0L) ?: 0L,
                            safeRemote?.optLong("size", 0L) ?: 0L,
                        )
                        plan.newBaseline.put(path, meta(remoteSha, safeRemote?.optLong("size", 0L) ?: 0L, safeRemote?.optLong("mtime_ns", 0L) ?: 0L))
                        plan.newBaseline.put(copy.path, meta(lf.sha, lf.size, lf.mtimeNs))
                    }
                } else if (localDeleted) {
                    if (entry.syncDeletes) {
                        plan.deletesRemote.add(path)
                        plan.newBaseline.remove(path)
                    } else {
                        plan.pulls += Pull(
                            path, remoteSha, safeRemote?.optLong("mtime_ns", 0L) ?: 0L,
                            safeRemote?.optLong("size", 0L) ?: 0L,
                        )
                        plan.newBaseline.put(path, meta(remoteSha, safeRemote?.optLong("size", 0L) ?: 0L, safeRemote?.optLong("mtime_ns", 0L) ?: 0L))
                    }
                }
                continue
            }
            if (localChanged && lf != null) {
                if (entry.syncDeletes && remoteChanged) {
                    // 远端新增了同名不同内容文件：本地保留为副本，原路径让给远端
                    val copy = createConflictCopy(root, path, lf.doc)
                    plan.pushes += Push(copy.path, lf.sha, lf.size, lf.mtimeNs, copy.doc)
                    plan.pulls += Pull(
                        path, remoteSha, remoteItem?.optLong("mtime_ns", 0L) ?: 0L,
                        remoteItem?.optLong("size", 0L) ?: 0L,
                    )
                    plan.newBaseline.put(path, meta(remoteSha, remoteItem?.optLong("size", 0L) ?: 0L, remoteItem?.optLong("mtime_ns", 0L) ?: 0L))
                    plan.newBaseline.put(copy.path, meta(lf.sha, lf.size, lf.mtimeNs))
                } else if (remoteChanged && remoteItem != null) {
                    // 远端已有不同内容：覆盖为本地（简化）
                    plan.pushes += Push(path, lf.sha, lf.size, lf.mtimeNs, lf.doc)
                    plan.newBaseline.put(path, meta(lf.sha, lf.size, lf.mtimeNs))
                } else {
                    plan.pushes += Push(path, lf.sha, lf.size, lf.mtimeNs, lf.doc)
                    plan.newBaseline.put(path, meta(lf.sha, lf.size, lf.mtimeNs))
                }
                continue
            }
            if (remoteDeleted) {
                if (entry.syncDeletes && localDeleted) {
                    plan.newBaseline.remove(path)
                } else if (localDeleted && !entry.syncDeletes) {
                    plan.newBaseline.put(path, meta(baseSha, base?.optLong("size", 0L) ?: 0L, base?.optLong("mtime_ns", 0L) ?: 0L, "local_absent"))
                } else if (!localDeleted && remoteDeleted) {
                    // 本地有文件、远端删除且本地相对基线未变化：把本地重新上传
                    if (lf != null) {
                        plan.pushes += Push(path, lf.sha, lf.size, lf.mtimeNs, lf.doc)
                        plan.newBaseline.put(path, meta(lf.sha, lf.size, lf.mtimeNs))
                    }
                }
                continue
            }
            if (localDeleted) {
                if (entry.syncDeletes) {
                    plan.deletesRemote.add(path)
                    plan.newBaseline.remove(path)
                } else if (base != null) {
                    plan.newBaseline.put(path, meta(baseSha, base.optLong("size", 0L) ?: 0L, base.optLong("mtime_ns", 0L) ?: 0L, "local_absent"))
                }
            }
        }
        return plan
    }

    private fun detectLocalRenames(
        entry: AndroidFolderEntry,
        local: Map<String, LocalFile>,
        baseline: JSONObject,
        remote: Map<String, JSONObject>,
        plan: Plan,
    ): MutableSet<String> {
        val handled = mutableSetOf<String>()
        val newBySha = mutableMapOf<String, MutableList<String>>()
        for (path in local.keys.sorted()) {
            if (baseline.has(path)) continue
            val lf = local[path] ?: continue
            newBySha.getOrPut(lf.sha) { mutableListOf() }.add(path)
        }
        for (oldPath in baseline.keys().asSequence().toList().sorted()) {
            if (oldPath in handled || local.containsKey(oldPath)) continue
            val base = baseline.optJSONObject(oldPath) ?: continue
            if (base.optString("state", "synced") != "synced") continue
            val baseSha = base.optString("sha256")
            if (baseSha.isBlank()) continue
            val remoteOld = remote[oldPath]
            if (remoteOld == null || remoteOld.optString("sha256") != baseSha) continue
            val candidates = newBySha[baseSha] ?: continue
            val newPath = candidates.firstOrNull { it !in handled } ?: continue
            val lf = local[newPath] ?: continue
            handled.add(oldPath)
            handled.add(newPath)
            if (entry.syncDeletes) {
                plan.renames += RenameOp(oldPath, newPath, lf.sha, lf.size, lf.mtimeNs)
                plan.newBaseline.put(newPath, meta(lf.sha, lf.size, lf.mtimeNs))
            } else {
                plan.pushes += Push(
                    newPath, lf.sha, lf.size, lf.mtimeNs, lf.doc, skipUpload = true,
                )
                plan.newBaseline.put(newPath, meta(lf.sha, lf.size, lf.mtimeNs))
                plan.newBaseline.put(
                    oldPath,
                    meta(
                        baseSha,
                        base.optLong("size", 0L),
                        base.optLong("mtime_ns", 0L),
                        "local_absent",
                    ),
                )
            }
        }
        return handled
    }

    private fun detectRemoteRenames(
        entry: AndroidFolderEntry,
        local: Map<String, LocalFile>,
        baseline: JSONObject,
        remote: Map<String, JSONObject>,
        remoteDelta: Map<String, JSONObject>,
        plan: Plan,
        handled: MutableSet<String>,
    ) {
        val deletedBySha = mutableMapOf<String, MutableList<String>>()
        for ((path, item) in remoteDelta) {
            if (!item.optBoolean("deleted", false)) continue
            if (path in handled) continue
            val base = baseline.optJSONObject(path) ?: continue
            if (base.optString("state", "synced") != "synced") continue
            val baseSha = base.optString("sha256")
            if (baseSha.isBlank()) continue
            deletedBySha.getOrPut(baseSha) { mutableListOf() }.add(path)
        }
        for (newPath in remote.keys.sorted()) {
            if (newPath in handled || baseline.has(newPath) || local.containsKey(newPath)) continue
            val item = remote[newPath] ?: continue
            val sha = item.optString("sha256")
            if (sha.isBlank()) continue
            val candidates = deletedBySha[sha] ?: continue
            var oldPath: String? = null
            for (old in candidates) {
                if (old in handled) continue
                val lfOld = local[old] ?: continue
                val baseOld = baseline.optJSONObject(old) ?: continue
                if (lfOld.sha == baseOld.optString("sha256")) {
                    oldPath = old
                    break
                }
            }
            if (oldPath == null) continue
            val matchedOld = oldPath
            handled.add(matchedOld)
            handled.add(newPath)
            plan.newBaseline.put(
                newPath,
                meta(sha, item.optLong("size", 0L), item.optLong("mtime_ns", 0L)),
            )
            if (entry.syncDeletes) {
                plan.localRenames += LocalRename(matchedOld, newPath, true)
            } else {
                plan.localRenames += LocalRename(matchedOld, newPath, false)
                val baseOld = baseline.optJSONObject(matchedOld)
                plan.newBaseline.put(
                    matchedOld,
                    meta(
                        baseOld?.optString("sha256") ?: "",
                        baseOld?.optLong("size", 0L) ?: 0L,
                        baseOld?.optLong("mtime_ns", 0L) ?: 0L,
                        "kept_local",
                    ),
                )
            }
        }
    }

    private fun executePlan(
        client: ProtocolClient,
        entry: AndroidFolderEntry,
        root: DocumentFile,
        local: Map<String, LocalFile>,
        plan: Plan,
    ): Set<String> {
        val failed = mutableSetOf<String>()
        for (rename in plan.localRenames) {
            try {
                moveOrCopyLocal(root, rename)
            } catch (exc: Exception) {
                failed.add(rename.to)
                log(
                    "同步目录 ${entry.name} 改名失败：${rename.from} -> ${rename.to}（${exc.message}）",
                    false,
                )
            }
        }
        for (pull in plan.pulls.sortedBy { it.size }) {
            try {
                pullFile(client, entry, root, pull)
            } catch (exc: Exception) {
                failed.add(pull.path)
                log("同步目录 ${entry.name} 下载失败：${pull.path}（${exc.message}）", false)
            }
        }
        for (path in plan.deletesLocal) {
            val doc = local[path]?.doc ?: continue
            try {
                trashLocalFile(root, doc, path)
            } catch (exc: Exception) {
                failed.add(path)
                log("同步目录 ${entry.name} 删除本地失败：${path}（${exc.message}）", false)
            }
        }
        for (push in plan.pushes.sortedBy { it.size }) {
            if (push.skipUpload) continue
            try {
                client.putFolderBlob(entry.folderId, push.sha, push.size) {
                    resolver.openInputStream(push.doc.uri)
                        ?: throw IOException("无法读取本地文件：${push.path}")
                }
            } catch (exc: Exception) {
                failed.add(push.path)
                log("同步目录 ${entry.name} 上传失败：${push.path}（${exc.message}）", false)
            }
        }
        return failed
    }

    private fun findDocument(root: DocumentFile, rel: String): DocumentFile? {
        var current = root
        for (part in rel.split("/")) {
            if (part.isEmpty()) continue
            current = current.findFile(part) ?: return null
        }
        return current
    }

    private fun moveOrCopyLocal(root: DocumentFile, rename: LocalRename) {
        val source = findDocument(root, rename.from) ?: return
        val parts = rename.to.split("/")
        var parent = root
        for (index in 0 until parts.size - 1) {
            val dirName = parts[index]
            parent = parent.findFile(dirName) ?: parent.createDirectory(dirName)
                ?: throw IOException("无法创建目录：$dirName")
        }
        val fileName = parts.last()
        val targetDoc = parent.findFile(fileName)
            ?: parent.createFile("application/octet-stream", fileName)
            ?: throw IOException("无法创建改名目标文件：${rename.to}")
        resolver.openInputStream(source.uri)?.use { input ->
            resolver.openOutputStream(targetDoc.uri, "wt")?.use { output ->
                input.copyTo(output)
            }
        } ?: throw IOException("无法读取改名源文件：${rename.from}")
        if (rename.deleteSource && !source.delete()) {
            throw IOException("无法删除改名源文件：${rename.from}")
        }
    }

    private fun trashLocalFile(root: DocumentFile, doc: DocumentFile, rel: String) {
        val stamp = SimpleDateFormat("yyyyMMdd-HHmmss", Locale.getDefault()).format(Date())
        val parts = rel.split("/")
        val dirs = listOf(".syncclipboard-trash", stamp) + parts.dropLast(1)
        var parent = root
        for (dirName in dirs) {
            parent = parent.findFile(dirName) ?: parent.createDirectory(dirName)
                ?: throw IOException("无法创建回收站目录：$dirName")
        }
        val fileName = parts.last()
        var candidate = fileName
        var index = 2
        while (parent.findFile(candidate) != null) {
            candidate = "$fileName ($index)"
            index += 1
        }
        val dest = parent.createFile("application/octet-stream", candidate)
            ?: throw IOException("无法创建回收站文件：$candidate")
        resolver.openInputStream(doc.uri)?.use { input ->
            resolver.openOutputStream(dest.uri, "wt")?.use { output ->
                input.copyTo(output)
            }
        } ?: throw IOException("无法读取待删除文件：$rel")
        if (!doc.delete()) {
            runCatching { dest.delete() }
            throw IOException("无法删除已移入回收站的文件：$rel")
        }
    }

    private fun pullFile(
        client: ProtocolClient,
        entry: AndroidFolderEntry,
        root: DocumentFile,
        pull: Pull,
    ) {
        val parts = pull.path.split("/")
        var parent = root
        for (index in 0 until parts.size - 1) {
            val dirName = parts[index]
            parent = parent.findFile(dirName) ?: parent.createDirectory(dirName)
                ?: throw IOException("无法创建目录：$dirName")
        }
        val fileName = parts.last()
        var target = parent.findFile(fileName)
        val existing = target
        if (existing != null && !existing.isFile) {
            runCatching { existing.delete() }
            target = null
        }
        if (target == null) {
            target = parent.createFile("application/octet-stream", fileName)
                ?: throw IOException("无法创建文件：${pull.path}")
        }
        val writable = target ?: throw IOException("无法创建文件：${pull.path}")
        try {
            resolver.openOutputStream(writable.uri, "wt")?.use { output ->
                client.downloadFolderBlob(entry.folderId, pull.sha, output)
            } ?: throw IOException("无法写入文件：${pull.path}")
        } catch (first: Exception) {
            runCatching { writable.delete() }
            val fresh = parent.createFile("application/octet-stream", fileName)
                ?: throw IOException("无法重建文件：${pull.path}")
            try {
                resolver.openOutputStream(fresh.uri, "wt")?.use { output ->
                    client.downloadFolderBlob(entry.folderId, pull.sha, output)
                } ?: throw first
            } catch (second: Exception) {
                runCatching { fresh.delete() }
                throw second
            }
        }
    }

    private fun createConflictCopy(
        root: DocumentFile,
        rel: String,
        source: DocumentFile,
    ): ConflictCopy {
        val parts = rel.split("/")
        val fileName = parts.last()
        val directory = parts.dropLast(1)
        var parent = root
        for (dirName in directory) {
            parent = parent.findFile(dirName) ?: parent.createDirectory(dirName)
                ?: throw IOException("无法创建目录：$dirName")
        }
        val dot = fileName.lastIndexOf('.')
        val stem = if (dot > 0) fileName.substring(0, dot) else fileName
        val ext = if (dot > 0) fileName.substring(dot) else ""
        val stamp = SimpleDateFormat("yyyyMMdd-HHmmss", Locale.getDefault()).format(Date())
        var index = 1
        var candidate: String
        while (true) {
            val suffix = if (index == 1) "" else " ($index)"
            val copyName = "$stem (冲突 来自 ${AppConfig.load(context).deviceName} $stamp$suffix)$ext"
            candidate = (directory + copyName).joinToString("/")
            if (parent.findFile(copyName) == null) {
                val copyDoc = parent.createFile("application/octet-stream", copyName)
                    ?: throw IOException("无法创建冲突副本：$copyName")
                resolver.openInputStream(source.uri)?.use { input ->
                    resolver.openOutputStream(copyDoc.uri, "wt")?.use { output ->
                        input.copyTo(output)
                    }
                } ?: throw IOException("无法读取冲突源文件：$rel")
                return ConflictCopy(candidate, copyDoc)
            }
            index += 1
        }
    }

    private fun scanFolder(
        root: DocumentFile,
        folderId: String,
        scanCache: JSONObject,
    ): Map<String, LocalFile> {
        val result = linkedMapOf<String, LocalFile>()
        val newCache = JSONObject()
        fun walk(dir: DocumentFile, prefix: String) {
            val children = dir.listFiles()
            for (child in children) {
                val name = child.name ?: continue
                if (name.startsWith(".syncclipboard-")) continue
                val rel = if (prefix.isEmpty()) name else "$prefix/$name"
                if (child.isDirectory) {
                    walk(child, rel)
                } else if (child.isFile) {
                    val size = child.length()
                    val mtimeNs = child.lastModified() * 1_000_000L
                    val cached = scanCache.optJSONObject(rel)
                    // 小文件每次重新哈希，避免编辑器保存后 size/mtime 精度相同
                    // 导致漏掉修改；大文件按 size+mtime 缓存避免反复读几十 MB。
                    val sha = if (
                        size >= 1_000_000L &&
                        cached != null &&
                        cached.optLong("size") == size &&
                        cached.optLong("mtime_ns") == mtimeNs &&
                        cached.optString("sha256").isNotBlank()
                    ) {
                        cached.optString("sha256")
                    } else {
                        sha256Of(child)
                    }
                    result[rel] = LocalFile(rel, child, size, mtimeNs, sha)
                    newCache.put(
                        rel,
                        JSONObject()
                            .put("sha256", sha)
                            .put("size", size)
                            .put("mtime_ns", mtimeNs)
                    )
                }
            }
        }
        walk(root, "")
        scanCache.keys().asSequence().toList().forEach { key ->
            scanCache.remove(key)
        }
        newCache.keys().asSequence().toList().forEach { key ->
            scanCache.put(key, newCache.getJSONObject(key))
        }
        return result
    }

    private fun sha256Of(doc: DocumentFile): String {
        val digest = MessageDigest.getInstance("SHA-256")
        resolver.openInputStream(doc.uri)?.use { input ->
            val buffer = ByteArray(1024 * 512)
            while (true) {
                val read = input.read(buffer)
                if (read < 0) break
                digest.update(buffer, 0, read)
            }
        } ?: throw IOException("无法读取文件：${doc.name}")
        return digest.digest().joinToString("") { "%02x".format(it) }
    }

    private fun meta(sha: String, size: Long, mtimeNs: Long, state: String = "synced"): JSONObject =
        JSONObject()
            .put("sha256", sha)
            .put("size", size)
            .put("mtime_ns", mtimeNs)
            .put("state", state)

    private fun loadState(folderId: String): JSONObject {
        val raw = statePrefs.getString("state_$folderId", "").orEmpty()
        if (raw.isBlank()) return JSONObject()
        return runCatching { JSONObject(raw) }.getOrElse { JSONObject() }
    }

    private fun saveState(
        folderId: String,
        revision: Long,
        baseline: JSONObject,
        scanCache: JSONObject,
    ) {
        val payload = JSONObject()
            .put("revision", revision)
            .put("files", baseline)
            .put("scan", scanCache)
        statePrefs.edit().putString("state_$folderId", payload.toString()).apply()
    }
}
