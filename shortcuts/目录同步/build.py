# -*- coding: utf-8 -*-
"""生成「目录同步」快捷指令的 plist。

把电脑端「持续同步目录」里某个目录（fs_...）同步到手机本地：
    配置词典 → GET /folder_sync/ios/changes/<目录ID>?device=...
      （首次全量；之后按服务端记录的设备 revision 只拉新增/修改）
      → 逐条下载 /folder_sync/blob/<目录ID>/<sha256>?device=...
      → 按清单里的相对路径写入「下载」（可用「根子路径」加前缀）
      → POST /folder_sync/ios/ack 确认 revision

只做单向拉取（电脑 → 手机），同步一次后结束；不修改服务端文件清单，
也不会上传手机侧的修改/删除（iOS 快捷指令无法可靠扫描本地目录）。

配置词典（导入后可在快捷指令里直接改）
-------------------------------------
    协议 / 主机 / 端口   拼成 http://主机:端口
    密钥                请求头 key，与电脑端一致
    目录ID              电脑端持续同步目录卡片里的 fs_... ID
    设备                设备名称，用于目录黑白名单校验（与客户端管理里的名字一致）
    根子路径            落盘路径前缀。留空 = 直接存进「下载」
    通知                关 / 静默 / 开（开 = 带提示音；静默 = 仅横幅无声音）
    调试                开 = 把过程 POST 到 /ios_log；关 = 不发日志

运行开始时弹出模式下拉选择（每次运行选一次）：
    1. 拉取带删除（默认推荐/镜像）：远端新增本地新增、修改本地更新，
       远端删除本地也删除，远端未变化的文件不重复下载
    2. 增量拉取：只下载远端新增/修改，不删除本地文件
    3. 全量拉取：忽略记录重新下载全部文件，不删除本地文件

构建
----
    python 目录同步/build.py
    python lib/verify.py 目录同步/目录同步-unsigned.plist
    python lib/sign.py   目录同步/目录同步-unsigned.plist
"""

import os
import sys
import plistlib

HERE = os.path.dirname(os.path.abspath(__file__))
SHORTCUTS_ROOT = os.path.dirname(HERE)      # shortcuts/
sys.path.insert(0, SHORTCUTS_ROOT)

from lib.sc import *  # noqa: E402,F401  (SC/tok/att/act_out/pick/var/dkey)
from lib.sc import DEFAULT_META, set_icon  # noqa: E402

OUT = os.path.join(HERE, '目录同步-unsigned.plist')
REPEAT_ITEM = 'Repeat Item'

b = SC()
PROTO, HOST, PORT, KEY = '协议', '主机', '端口', '密钥'
FOLDER_ID = '目录ID'
DEVICE = '设备'
ROOT_SUB = '根子路径'
NOTIFY = '通知'
DEBUG = '调试'

MODE_MIRROR = '拉取带删除（镜像：新增/修改下载，远端删除本地也删）'
MODE_INCR = '增量拉取（只下载新增/修改，不删本地）'
MODE_FULL = '全量拉取（全部重新下载，不删本地）'

b.comment('SyncClipboard 目录同步（电脑持续同步目录 → 手机「下载」）\n'
          '配置：协议 / 主机 / 端口 / 密钥 / 目录ID / 设备 / 根子路径 / 通知 / 调试\n'
          '运行开始时从下拉列表选择模式：\n'
          f'  · {MODE_MIRROR}\n'
          f'  · {MODE_INCR}\n'
          f'  · {MODE_FULL}\n'
          '默认选第一个；只单向拉取，不上传手机侧修改')

cfg = b.dictionary([
    (PROTO, 'http'),
    (HOST, '192.168.1.24'),
    (PORT, '8000'),
    (KEY, '123456'),
    (FOLDER_ID, ''),
    (DEVICE, '我的iPhone'),
    (ROOT_SUB, ''),
    (NOTIFY, '静默'),
    (DEBUG, '关'),
], out_name='配置')

b.setvar('服务器', act_out(b.text([
    act_out(cfg, '配置', dkey(PROTO)), '://',
    act_out(cfg, '配置', dkey(HOST)), ':',
    act_out(cfg, '配置', dkey(PORT)),
]), '文本'))
b.setvar('目录ID', act_out(cfg, '配置', dkey(FOLDER_ID)))
b.setvar('设备', act_out(cfg, '配置', dkey(DEVICE)))
b.setvar('设备编码', act_out(b.urlencode(var('设备')), 'URL编码后的文本'))


def key_header():
    return [('key', act_out(cfg, '配置', dkey(KEY)))]


def notify(parts):
    """通知模式：关 = 不弹；静默 = 无声音；开 = 带提示音。"""
    mode = act_out(cfg, '配置', dkey(NOTIFY))
    g_off = b.if_(mode, IS, '关')
    b.else_(g_off)
    g_sound = b.if_(act_out(cfg, '配置', dkey(NOTIFY)), IS, '开')
    b.notify(parts, sound=True)
    b.else_(g_sound)
    b.notify(parts, sound=False)
    b.endif(g_sound)
    b.endif(g_off)


def save_confirmed(subject, label_parts, dest=None):
    saved = b.save_to_folder(subject, dest=dest)
    g_ok = b.if_(saved, 100)
    b.else_(g_ok)
    notify(['保存失败：', *label_parts, '（文件没写进「下载」）'])
    b.endif(g_ok)


b.setvar('日志', act_out(b.text(['SyncClipboard 目录同步日志\n']), '文本'))
b.setvar('日志地址', act_out(b.text([var('服务器'), '/ios_log']), '文本'))


def log(parts):
    b.setvar('日志', act_out(b.text([var('日志'), *parts, '\n']), '文本'))


def _debug_on():
    return b.if_(act_out(cfg, '配置', dkey(DEBUG)), IS, '开')


def log_push():
    g = _debug_on()
    b.post_json(var('日志地址'), headers=key_header(), body=[('log', var('日志'))])
    b.endif(g)


# ---- 0 检查目录 ID ---------------------------------------------------------
g_no_id = b.if_(var('目录ID'), 101)
notify(['请先在快捷指令「配置」里填写电脑端的同步目录 ID（fs_…）'])
b.exit()
b.endif(g_no_id)

# ---- 模式下拉选择 ---------------------------------------------------------
mode_list = b.list_items([MODE_MIRROR, MODE_INCR, MODE_FULL])
b.setvar('模式选择', b.choose_from_list(mode_list, '选择目录同步模式：'))

# ---- 1 拉取目录清单（增量或全量） -----------------------------------------
b.comment('1. 获取目录清单：增量/镜像模式走 /ios/changes，全量模式走 /manifest')
log(['开始同步目录 ', var('目录ID'), ' ｜ 设备 ', var('设备'),
     ' ｜ 模式 ', var('模式选择')])
log_push()

g_full_mode = b.if_(var('模式选择'), IS, MODE_FULL)
full_url = b.text([
    var('服务器'), '/folder_sync/manifest/', var('目录ID'),
    '?device=', var('设备编码'),
])
b.setvar('清单', b.get(act_out(full_url, '文本'), headers=key_header()))
b.else_(g_full_mode)
changes_url = b.text([
    var('服务器'), '/folder_sync/ios/changes/', var('目录ID'),
    '?device=', var('设备编码'),
])
b.setvar('清单', b.get(act_out(changes_url, '文本'), headers=key_header()))
b.endif(g_full_mode)

listing = var('清单')
g_ok = b.if_(pick(listing, 'status'), IS, 'ok')
b.else_(g_ok)
notify(['目录同步失败：', pick(listing, 'message'),
        '\n请检查目录 ID、设备策略与服务器密钥'])
log(['清单失败：', pick(listing, 'message')])
log_push()
b.exit()
b.endif(g_ok)

b.setvar('目录名', pick(listing, 'name'))
b.setvar('清单条目', pick(listing, 'entries'))
b.setvar('文件数', act_out(b.count(var('清单条目')), '计数'))
b.setvar('删除数', act_out(b.count(pick(listing, 'deleted_paths')), '计数'))
notify(['开始同步目录 ', var('目录名'), '：', var('文件数'), ' 个文件'])
log(['目录 ', var('目录名'), ' ｜ 版本 ', pick(listing, 'revision'),
     ' ｜ 全量 ', pick(listing, 'full'), ' ｜ 文件数 ', var('文件数'),
     ' ｜ 远端删除 ', var('删除数')])
log_push()

g_has_entries = b.if_(var('清单条目'), 100)

g_each = b.repeat_each(var('清单条目'))
entry_path = var(REPEAT_ITEM, dkey('path'))
entry_sha = var(REPEAT_ITEM, dkey('sha256'))
log(['· 下载 ', entry_path, ' (', entry_sha, ')'])

blob_url = b.text([
    var('服务器'), '/folder_sync/blob/', var('目录ID'), '/', entry_sha,
    '?device=', var('设备编码'),
])
blob = b.get(act_out(blob_url, '文本'), headers=key_header())
save_confirmed(blob, [entry_path], dest=[
    act_out(cfg, '配置', dkey(ROOT_SUB)), entry_path,
])
log_push()
b.end_repeat(g_each, each=True)

b.endif(g_has_entries)

# ---- 1.5 镜像模式：删除远端已删除的本地文件 -------------------------------
g_mirror = b.if_(var('模式选择'), IS, MODE_MIRROR)
b.setvar('删除列表', pick(listing, 'deleted_paths'))
g_has_deletes = b.if_(var('删除列表'), 100)
g_del_each = b.repeat_each(var('删除列表'))
del_rel = var(REPEAT_ITEM)
local_del_path = b.text([
    act_out(cfg, '配置', dkey(ROOT_SUB)), del_rel,
])
b.setvar('本地删除路径', act_out(local_del_path, '文本'))
found_file = b.get_file_from_folder(var('本地删除路径'))
g_found_file = b.if_(found_file, 100)
b.delete_files(found_file)
log(['· 删除本地 ', del_rel])
b.endif(g_found_file)
b.end_repeat(g_del_each, each=True)
b.endif(g_has_deletes)
b.endif(g_mirror)

notify(['同步完成：', var('文件数'), ' 个文件已下载，', var('删除数'), ' 个本地删除'])

# ---- 2 确认 revision（下次只拉变化） --------------------------------------
ack_url = b.text([var('服务器'), '/folder_sync/ios/ack'])
b.post_json(act_out(ack_url, '文本'), headers=key_header(), body=[
    ('folder_id', var('目录ID')),
    ('device', var('设备')),
    ('revision', pick(listing, 'revision')),
])

g_dbg_file = _debug_on()
b.save_to_folder(var('日志'), dest=['SyncClipboard-目录同步-调试.log'])
b.endif(g_dbg_file)

# ------------------------------------------------------------------ 输出

meta = dict(DEFAULT_META)
set_icon(meta, 59711)
meta['WFWorkflowActions'] = b.a

with open(OUT, 'wb') as f:
    plistlib.dump(meta, f, fmt=plistlib.FMT_XML, sort_keys=False)

print('动作数:', len(b.a))
print('输出:', OUT, os.path.getsize(OUT), 'B')
