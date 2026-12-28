# 持续文件夹双向同步（Synced Folders）设计

状态：草案（MVP 准备实现）
适用范围：PC 客户端 ↔ PC 客户端（MVP）；Android / iOS 留作后续阶段。
前置约定：沿用现有「局域网 + 共享密钥 `key`」模型，不引入 HTTPS/TLS。

## 1. 背景与目标

现有「复制文件夹」是一次性共享：发送端扫描目录生成清单，接收端按清单逐文件下载，服务端的记录
在 `/request_file` 返回后即清空。它适合临时传一次，但无法持续跟踪目录变化。

目标是在不破坏现有一次性共享的前提下，新增「持续同步目录」：

- 一个本地目录可绑定到一个服务端同步 ID，其他 PC 客户端输入同一 ID 即可加入；
- 任何一端的增、改在数秒~数十秒内同步到另一端，无需手动复制；
- 两端同时修改同一文件时保留两份内容，自动生成冲突副本；
- 删除默认不传播，避免误删扩散；可逐目录显式开启删除传播；
- 断网/服务端不可达时本地照常工作，恢复后自动追赶；传输内容做 SHA-256 校验。

非目标（MVP）：

- 不做文件锁/实时协作，不保证秒级冲突窗口；
- 不做历史版本库（服务端只保存当前版本 blob，覆盖后旧 blob 清理）；
- 不接入 Android / iOS；
- 不做符号链接、权限位、ACL 同步，只同步普通文件内容与由文件路径隐含的子目录结构
  （空目录 MVP 不同步）；
- 重命名按内容哈希识别（本地改名提交 `rename` 复用服务端 blob；远端改名在本地直接改名/复制，避免重复传输）；
  哈希相同但无法唯一匹配时仍按「删除旧路径 + 新增新路径」处理。

## 2. 架构总览

```
PC-A 客户端进程                          中心服务端(Flask)                        PC-B 客户端进程
┌──────────────────┐  1. 增量清单(轮询)  ┌────────────────────┐   1. 增量清单   ┌──────────────────┐
│ FolderSyncService │ ─────────────────▶ │ /folder_sync/...    │ ◀───────────── │ FolderSyncService │
│  ├ 扫描/哈希缓存   │  2. PUT blob        │ FolderSyncStore     │   2. PUT blob   │  ├ 扫描/哈希缓存   │
│  ├ 三方差分        │ ─────────────────▶ │  ├ index.json       │ ◀───────────── │  ├ 三方差分        │
│  └ 冲突副本/落盘   │  3. commit(base)    │  └ blobs/<sha256>   │   3. commit     │  └ 冲突副本/落盘   │
└──────────────────┘ ◀───────────────── └────────────────────┘ ──────────────▶ └──────────────────┘
```

- **服务端只保存元数据与内容 blob**：目录清单（相对路径 → sha256/大小/mtime/修订号/tombstone）与
  按内容哈希寻址的 blob 文件（`latest/folder_sync/blobs/<sha前2位>/<sha256>`）。
  内容放服务端而非设备间 P2P，避免掉线/地址变化/双边网络问题，并复用现有 `key` 鉴权。
- **客户端负责全部文件系统操作**：扫描、哈希、差分、下载落盘、冲突副本、上传。
- 客户端周期轮询（默认 15 秒/目录，可在配置里调整），不做服务端反向推送（MVP 简化；
  后续可复用 `notify_clients` 做尽快唤醒）。
- 进程归属：同步引擎跑在**客户端进程**（`client/run.py` 启动的进程）里，与 `SyncClient`、
  `FileServer` 同级；GUI 进程通过配置与状态文件观察它。QML 面板负责目录的创建/加入/开关/手动触发。

## 3. 服务端数据模型

存储根：`latest/folder_sync/`（测试可用环境变量/构造参数覆盖）。

`index.json`：

```json
{
  "version": 1,
  "folders": {
    "<folder_id>": {
      "folder_id": "fs_<16位随机hex>",
      "name": "项目资料",
      "created_by": "DESKTOP-A",
      "created_at": "2026-12-28T10:00:00",
      "revision": 7,
      "entries": {
        "docs/a.txt": {
          "sha256": "…64位hex…",
          "size": 1234,
          "mtime_ns": 1735000000000000000,
          "device": "DESKTOP-A",
          "updated_at": "2026-12-28T10:01:00",
          "rev": 7,
          "deleted": false
        },
        "old/b.txt": {
          "sha256": "",
          "size": 0,
          "mtime_ns": 0,
          "device": "DESKTOP-B",
          "updated_at": "2026-12-28T10:02:00",
          "rev": 8,
          "deleted": true
        }
      }
    }
  }
}
```

要点：

- `revision` 每成功 commit 一次 +1（单调递增，从 1 开始；创建时为 0）。
- 每条 entry 带自身 `rev`：manifest 增量查询 `?since=N` 返回 `rev > N` 的 entry（含 tombstone）。
  客户端拿着该目录的 manifest 增量即可精确追赶，无需轮询全量。
- tombstone（`deleted: true`）永久保留用于增量判定（MVP 不清理；条目体积极小）。
- 同一 `sha256` 的 blob 全局去重；commit 只接受服务端已存在的 blob（客户端必须在 commit 前上传）。
- 服务端并发：`FolderSyncStore` 用一把 `RLock` 串行化读写与 commit；`index.json` 原子替换写盘。

### 3.1 路径与安全约束（服务端与客户端共用 `common/folder_sync_utils.py`）

- 相对路径统一 `/` 分隔，禁止 `..`、`.` 段、空段、前导 `/`、盘符、`\`、NUL、Windows 保留名
  （`CON`/`PRN`/`AUX`/`NUL`/`COM1..9`/`LPT1..9`）及结尾空格/点；
- 长度限制单段 ≤ 255、总长 ≤ 1024；
- 符号链接不扫描、不上传、不落盘（防止目录穿越到同步根之外）；
- 客户端落盘前再次校验目标路径 `realpath` 必须位于同步根内（`os.path.commonpath`）；
- blob 的 sha256 必须是 64 位小写 hex；上传时边收边算哈希，不匹配则拒绝且不落盘；
- 单文件默认上限 2 GiB（`folder_sync_max_file_mb`，服务端/客户端共用同一常量，可后续配置）。
- 鉴权：所有 `/folder_sync/*` 路由走现有 `require_key()`。

### 3.2 服务端 HTTP API

所有请求带请求头 `key`。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/folder_sync/create` | body `{name, device}`，创建同步目录，返回 `{status, folder_id, revision, name}` |
| GET | `/folder_sync/folders` | 列出同步目录摘要（`folder_id/name/revision/entry_count/device`） |
| GET | `/folder_sync/manifest/<folder_id>?since=<rev>` | 全量/增量清单：`{status, folder_id, name, revision, full, entries, removed_count}` |
| PUT | `/folder_sync/blob/<folder_id>/<sha256>` | 原始字节上传，流式 SHA-256 校验，返回 `{status, sha256, size}` |
| GET | `/folder_sync/blob/<folder_id>/<sha256>` | 下载 blob（`send_file`，支持 Range/条件请求），不存在 404 |
| POST | `/folder_sync/commit` | body `{folder_id, device, base_revision, changes:[...]}`，乐观锁提交 |

`manifest` 返回的 `entries` 每项：

```json
{"path": "docs/a.txt", "sha256": "...", "size": 1234, "mtime_ns": 0,
 "device": "DESKTOP-A", "updated_at": "...", "rev": 7, "deleted": false}
```

`since` 缺省或 `since` 不合法（非整数/负数/大于当前 revision）时返回全量并置 `full=true`。
`since == revision` 返回空增量 `full=false`。

`commit`：

- 校验 `folder_id` 存在、`base_revision` 为整数；
- `base_revision != 当前 revision` → `409 {status:"conflict", revision, name, entries(增量自 base_revision)}`；
  客户端用该增量重放规划，重新生成变更后重试（见 §4.4）。
- `changes` 每项 `{op: "put"|"delete"|"rename", path, new_path?, sha256?, size?, mtime_ns?}`：
  - `put`：校验路径合法、sha256 格式、`size == blob 实际大小`、blob 存在；写入/更新 entry；
  - `delete`：写入 tombstone；若路径本来不存在则忽略（幂等）；
  - `rename`：`path` 为原路径、`new_path` 为新路径（均需合法且不同）；原 entry 必须存在且未删除，
    新 entry 复用同一 sha256/size/mtime_ns，原路径写 tombstone（同一 revision）；
    对其它客户端表现为旧路径删除 + 新路径新增；
  - 未知 `op` 或非法条目整批拒绝（400），不做部分提交（事务性）。
- 成功返回 `{status:"ok", revision: new_rev, applied: n}`。
- 提交后可选清理无引用旧 blob（MVP：commit 时按引用集合清理，出错只记日志不失败）。

## 4. 客户端同步引擎

模块划分：

- `common/folder_sync_utils.py`：路径校验/规范化、SHA-256 计算、冲突副本命名、默认排除规则、
  协议常量（`SYNC_DELETES_DEFAULT=False`、默认间隔 15s、排除模式）。
- `server/core/folder_sync.py`：`FolderSyncStore` + 精简客户端无关逻辑。
- `client/folder_sync.py`：`FolderSyncEngine`（单目录同步一轮）与 `FolderSyncService`
  （后台线程调度所有已启用目录、状态汇总、手动触发）。
- 状态文件：`latest/folder_sync/state/<folder_id>.json`（每个客户端独立）：

```json
{
  "version": 1,
  "folder_id": "fs_…",
  "server_revision": 7,
  "files": {
    "docs/a.txt": {
      "sha256": "…", "size": 1234, "mtime_ns": 1735…,
      "state": "synced",
      "local_absent": false,
      "kept_local": false
    }
  }
}
```

`files` 是「最后一次与服务端对齐的基线」：

- `state` 取值：`synced`（两端一致）；`local_absent`（本地已删、远端保留——删除不传播时使用）；
  `kept_local`（远端已删、本地保留——删除不传播时使用）；`conflict` 仅用于日志辅助，不持久为长期状态。
- `sync_deletes=true` 时基线正常移除已同步删除的条目。

### 4.1 配置

`config/client_config.json` 新增字段：

```json
"folder_sync_interval_seconds": 15,
"folder_sync_max_file_mb": 2048,
"synced_folders": [
  {
    "folder_id": "fs_ab12…",
    "name": "项目资料",
    "path": "D:\\Sync\\项目资料",
    "enabled": true,
    "sync_deletes": false,
    "interval_seconds": 15
  }
]
```

- `synced_folders` 由 `ConfigManager` 校验（路径必须存在/可建、folder_id 非空、去重）；
  QML 面板增删后写盘并触发客户端重启（与其它配置一致）或通过状态文件触发重载。
  MVP：修改后随「保存设置」重启客户端进程生效。
- 现有 `folder_sync_enabled` 仍只管一次性复制共享；新增设置独立，不改变旧语义。

### 4.2 扫描与哈希缓存

- 遍历目录跳过符号链接、隐藏临时文件与默认排除项：
  `.syncclipboard*`、`.DS_Store`、`Thumbs.db`、`desktop.ini`、`~$*`、Office 锁文件 `~*.tmp`。
- 每个文件计算 `sha256`。为降低大目录重复哈希成本，利用基线/上次扫描缓存
  （`latest/folder_sync/scan/<folder_id>.json`）按 `(size, mtime_ns)` 命中直接复用 sha256；
  命中条件不足（大小或 mtime 变化）才重算。
- 扫描失败（根目录被移走/不可读）→ 本轮跳过并置状态为错误，不产生任何提交/删除。
- 读取失败或超过单文件上限的文件记入本轮忽略集合：保留其基线不动，不会被误判成删除。

### 4.3 一轮同步（`sync_once`）

输入：本地扫描结果 `L`（path → {sha256,size,mtime_ns}）、基线 `B`、远端增量（自 `server_revision`）。

1. 先取远端增量 `GET /folder_sync/manifest?since=server_revision`。
   - 若返回全量（`full=true`，例如状态丢失），以全量为准；基线中多出的条目按远端 tombstone
     不存在处理（不擅自删除本地文件，见 §4.5）。
   - 更新内存中的 `remote` 视图（entries 合并），得到当前服务端文件集合 `R`（仅 `deleted=false`）。
2. 计算本地变化（相对基线）：
   - 新增/修改：`p ∈ L`，且 `p ∉ B` 或 `L[p].sha256 != B[p].sha256`；
   - 删除：`p ∈ B` 且 `p ∉ L` 且基线 `state == synced`。
3. 计算远端变化（相对基线，来自增量）：
   - 远端新增/修改：远端 entry `sha != B[p].sha` 或 `p ∉ B`；
   - 远端删除：远端 tombstone 且 `p ∈ B`（`state == synced`）。
4. 分类规划（同一路径的本地与远端变化合并判断）：
   - 仅本地新增/修改 → **push**；
   - 仅远端新增/修改 → **pull**；
   - 两边均修改且 `local.sha == remote.sha` → 已一致，仅更新基线；
   - 两边均修改且哈希不同 → **冲突**：
     - 原路径取服务端版本（pull 到原路径，覆盖本地）；
     - 本地版本另存为冲突副本（同目录）：
       `<stem> (冲突 来自 <device> <yyyy-MM-dd HHmm>).<ext>`（无扩展名：`<name> (冲突 …)`）；
       device 取本地设备名（本地原有版本被保留为副本，也可标注来源，MVP 标注本地设备名并
       在效率上作为新增文件 push）；
     - 若目标副本名已存在，追加 ` (2)`、` (3)`……；
     - 冲突副本作为普通新增文件进入 push，基线记录为 synced，不会再次触发冲突。
   - 本地删除：
     - `sync_deletes=true` → **delete 提交**；
     - `sync_deletes=false` → 不提交删除，基线标记 `local_absent=true`；之后远端未变则不再拉回；
       若远端内容更新（sha 变化）→ 视为远端修改，pull 回本地并清除 `local_absent`。
   - 远端删除（删除传播按**本机该目录的** `sync_deletes` 决定是否应用）：
     - `sync_deletes=true` 且本地未修改（`L[p].sha == B[p].sha`）→ 删除本地文件；
     - 本地也修改了 → 保留本地修改并 push（删除 vs 修改冲突，倾向保留数据）；
     - `sync_deletes=false` → 保留本地文件，基线标记 `kept_local=true`；之后本地内容不变则不 push，
       本地若再修改则按新文件 push（重新出现在服务端）。
   - 本地修改 + 远端删除（`sync_deletes=true`）→ 按上面保留本地并 push。
5. 执行传输：
   - **push**：先 `PUT blob`（服务端已存在同 sha 可直接跳过，因为 blob 去重；以 200/已存在为准），
     再 `POST commit`（`base_revision=本轮开始时的 revision`）。
   - **pull**：下载到同目录临时文件（`*.syncclipboard.tmp`）→ 流式校验 sha256 → `os.replace`
     原子替换；用清单里的 `mtime_ns` 还原 mtime（`os.utime(..., ns=...)`）；子目录按文件路径自动创建。
   - 先 pull 后 commit 还是先 push？顺序：上传 blob → pull 落盘 → commit（提交本地新增/修改/删除）。
     commit 若 409：用服务端返回的增量重算，进入下一轮（本轮不重复上传已完成 blob）。
   - 单轮出现冲突后，冲突副本在下一轮作为本地新增再上传（或同轮加入 push 列表），避免同一轮
     反复重算；实现上同轮直接加入 push 更简单。
6. 落盘基线：`server_revision = commit 后的 revision`（无变更时保持），`files` 更新为
   本轮对齐结果；状态文件原子写。

### 4.4 乐观锁与重试

- 每轮开始记录 `server_revision`；commit 用 `base_revision`。
- 409 时：服务端返回 `revision` 与自 `base_revision` 的增量，客户端按新远端重放 §4.3 分类，
  重新规划并重试（最多 3 次），仍冲突则下轮再试；不会丢失本地改动。
- 网络错误：本轮中止、基线不前进（已上传 blob 无害），指数退避（15s→30s→60s…上限 5 分钟），
  成功后复位；离线不阻塞其它目录。

### 4.5 边界与安全细节

- **首次加入**（本地目录已有文件，远端为空）：全部视为本地新增 → 上传；若双向目录两边都已有
  同名不同内容文件 → 冲突副本，原路径保留服务端版本（或首批加入者直接 push；后加入者按冲突处理）。
- **基线丢失**（状态文件被删）：按全量清单当基线为空处理：同路径同哈希直接对齐，不同哈希且
  本地存在 → 冲突副本，避免误覆盖；缺失的远端文件照常 pull。
- **删除安全**：`sync_deletes=true` 时建议 UI 给出二次确认；服务端 tombstone 保留。客户端收到
  远端删除时不直接物理删除，而是移入同步根内的 `.syncclipboard-trash/<时间戳>/<相对路径>`
  （重名追加 ` (2)`；该目录已被 `.syncclipboard*` 排除规则忽略，不会重新同步）；PC 端每轮扫描
  顺带清理超过 30 天或超出最近 50 个会话的回收站内容，Android SAF 同样移入该目录。
  用户可从回收站手动复制/移回原路径恢复。
- **冲突副本递归**：冲突副本名中含 `(冲突 来自`，作为普通文件同步；由于它在两端内容一致，
  不会再次冲突；不加入排除列表（需要同步到另一端）。
- **大小/数量**：单文件超过上限 → 跳过该文件并记录状态错误（不阻塞其它文件）；
  目录条目数上限沿用 `MANIFEST_MAX_ENTRIES=20000`，超出则暂停同步并提示拆小目录。
- **Windows 占用/权限**：落盘/上传遇到 `PermissionError` → 该文件本轮跳过并下轮重试；
  写入使用 `os.replace` 减少半写文件。
- 状态展示（QML 后端从 `latest/folder_sync/status.json` 读取，由客户端进程周期写入）：
  每个目录 `{folder_id, name, path, state: idle|syncing|error|paused, last_sync_at, last_error,
  pending_up, pending_down, conflicts}`。
- 安卓 SAF 客户端（`FolderSyncAndroid.kt`）同样按哈希识别本地/远端改名：本地改名提交 `rename`
  或跳过上传，远端改名通过增量清单中的 tombstone 匹配后本地复制/移动，不重复下载。
- 同步历史/审计：每个目录一份 `latest/folder_sync/history/<folder_id>.json`（最多保留最近
  200 条），每条记录 `time/folder_id/name/device/direction/revision/pushed/pulled/renamed/
  deleted_local/deleted_remote/conflicts/attempts` 以及明细 `items`（`action`: upload/download/
  rename/copy/delete_local/delete_remote/conflict，含 `path`/`new_path`/`copy_path`，单条最多
  200 项，超出 `items_truncated=true`）；失败时记录 `error`。只有实际发生变更或失败才写记录；
  QML 后端读取所有目录历史按时间倒序展示最近 100 条，同步设置卡片内显示最近 8 条。

## 5. QML 管理界面（MVP）

- `SyncPage.qml` 新增「持续同步目录」卡片：
  - 列表显示每个目录：名称、本地路径、状态（已同步/同步中/出错）、最近同步时间、
    开关（启用）、删除/断开、立即同步、打开目录；
  - 「创建同步目录」：选择本地目录（现有目录选择对话框）→ 调后端 `create_folder_sync`：
    请求服务端 `/folder_sync/create` 拿到 `folder_id` 并写入配置；
  - 「加入同步目录」：输入 `folder_id` + 选择本地目录 → 写入配置并重启客户端；
  - 仅 PC 端（QML 桌面）；移动端不展示。
- 后端（`gui/qml_app/backend.py`）新增槽：`create_folder_sync(path)`、`join_folder_sync(id, path)`、
  `remove_folder_sync(folder_id)`、`toggle_folder_sync(folder_id, enabled)`、
  `sync_folder_now(folder_id)`（写触发文件，客户端下轮立即执行）、属性 `syncedFolders`。
  状态文件由客户端写，后端轮询刷新。
- 配置持久化：`ConfigManager.synced_folders` 列表读写，白名单字段加入
  `update_client_config`。

## 6. 测试计划

单元测试（`tests/test_folder_sync.py` 等）：

- 路径校验：`..`、绝对路径、反斜杠、保留名、大小写冲突、超长、Unicode 正常；
- `FolderSyncStore`：create/manifest 全量与增量/tombstone/commit 乐观锁 409/blob 上传 sha 校验/
  非法 sha/超限/事务性（一条非法整批拒绝）/blob 清理；
- 引擎差分：本地新增→push；远端新增→pull；双方同改不同内容→冲突副本 + 原路径同步；
  双方同改相同内容→无冲突；本地删除默认不传播且不拉回；远端删除默认不传播且保留；
  `sync_deletes=true` 删除传播与「删除 vs 修改保留修改」；首轮基线丢失按冲突处理；
- 哈希缓存命中/失效；排除文件不参与；空目录重建；>上限文件跳过；
- 服务端路由鉴权 403。

集成测试（真实 Flask 服务 + 两个客户端引擎指向两个临时目录）：

- A 创建目录并放入文件 → B 加入后拉到；B 新建/修改 → A 拉到；
- 两端同时改同一文件 → 双方最终都有两份（原路径=服务端版本 + 冲突副本）；
- 断网一轮后恢复追赶；删除不传播/开启传播两种模式；
- 不触碰现有一次性共享测试。

验收（本机）：

- 启动真实服务端 + 两个客户端进程（不同 `local_name`、不同同步目录），用真实文件系统操作验证；
- 启动 QML 界面检查卡片布局与「创建/加入/立即同步」。

## 7. 阶段拆分

1. **MVP（本次）**：协议常量/工具、服务端存储与 API、客户端引擎与服务、ConfigManager 字段、
   QML 卡与管理槽、单元/集成测试、README 更新。
2. **后续**：暂无（MVP 与候选扩展均已完成）。
   （已落地：服务端 `notify_clients`/FileServer 唤醒、Android SAF 目录参与、重命名识别（按哈希）、
   仅上传/仅下载模式、回收站式删除、同步历史/审计记录、多目录配额与 blob 容量清理：
   每个目录逻辑配额默认 10 GiB（`max_folder_bytes`，`/folder_sync/folders` 返回 `total_bytes`/
   `quota_bytes`），服务端 blob 总容量默认 50 GiB（`max_total_blob_bytes`），上传时自动先清理
   未引用旧 blob（宽限期默认 24h，`prune_grace_seconds`），超配额返回 HTTP 507。）
