# -*- coding: utf-8 -*-
"""生成「目录同步」快捷指令的 plist。

把电脑端「持续同步目录」里某个目录（fs_...）一次性同步到手机本地：
    配置词典 → GET /folder_sync/manifest/<目录ID>
      → 逐条下载 /folder_sync/blob/<目录ID>/<sha256>
      → 按清单里的相对路径写入「下载」（可用「根子路径」加前缀）

只做单向拉取（电脑 → 手机），同步一次后结束；不修改服务端清单。

配置词典（导入后可在快捷指令里直接改）
-------------------------------------
    协议 / 主机 / 端口   拼成 http://主机:端口
    密钥                请求头 key，与电脑端一致
    目录ID              电脑端持续同步目录卡片里的 fs_... ID
    根子路径            落盘路径前缀。留空 = 直接存进「下载」
    调试                开 = 把过程 POST 到 /ios_log；关 = 只弹进度通知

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
ROOT_SUB = '根子路径'
DEBUG = '调试'

b.comment('SyncClipboard 目录同步（电脑持续同步目录 → 手机「下载」）\n'
          '配置：协议 / 主机 / 端口 / 密钥 / 目录ID / 根子路径 / 调试\n'
          '按电脑端 /folder_sync/manifest 清单逐文件下载，保留子目录结构\n'
          '只拉取一次，结束后不常驻；文件默认存入「下载」，可在「存储到文件」动作里改目标文件夹')

cfg = b.dictionary([
    (PROTO, 'http'),
    (HOST, '192.168.1.24'),
    (PORT, '8000'),
    (KEY, '123456'),
    (FOLDER_ID, ''),
    (ROOT_SUB, ''),
    (DEBUG, '关'),
], out_name='配置')

b.setvar('服务器', act_out(b.text([
    act_out(cfg, '配置', dkey(PROTO)), '://',
    act_out(cfg, '配置', dkey(HOST)), ':',
    act_out(cfg, '配置', dkey(PORT)),
]), '文本'))
b.setvar('目录ID', act_out(cfg, '配置', dkey(FOLDER_ID)))


def key_header():
    return [('key', act_out(cfg, '配置', dkey(KEY)))]


def save_confirmed(subject, label_parts, dest=None):
    saved = b.save_to_folder(subject, dest=dest)
    g_ok = b.if_(saved, 100)
    b.notify(['已保存 ', *label_parts])
    b.else_(g_ok)
    b.notify(['保存失败：', *label_parts, '（文件没写进「下载」）'])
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
b.notify(['请先在快捷指令「配置」里填写电脑端的同步目录 ID（fs_…）'])
b.exit()
b.endif(g_no_id)

# ---- 1 拉取目录清单 -------------------------------------------------------
b.comment('1. 获取目录清单（全量，只含未删除条目）')
manifest_url = b.text([var('服务器'), '/folder_sync/manifest/', var('目录ID')])
listing = b.get(act_out(manifest_url, '文本'), headers=key_header())
b.setvar('清单', listing)
log(['获取目录清单'])
log_push()

g_ok = b.if_(pick(listing, 'status'), IS, 'ok')
b.else_(g_ok)
b.notify(['目录同步失败：', pick(listing, 'message'), '\n请检查目录 ID 与服务器密钥'])
log(['清单失败：', pick(listing, 'message')])
log_push()
b.exit()
b.endif(g_ok)

b.setvar('目录名', pick(listing, 'name'))
b.setvar('清单条目', pick(listing, 'entries'))
b.setvar('文件数', act_out(b.count(var('清单条目')), '计数'))
b.notify(['开始同步目录 ', var('目录名'), '：共 ', var('文件数'), ' 个文件'])
log(['目录 ', var('目录名'), ' ｜ 版本 ', pick(listing, 'revision'), ' ｜ 文件数 ', var('文件数')])
log_push()

g_has_entries = b.if_(var('清单条目'), 100)

g_each = b.repeat_each(var('清单条目'))
entry_path = var(REPEAT_ITEM, dkey('path'))
entry_sha = var(REPEAT_ITEM, dkey('sha256'))
log(['· 下载 ', entry_path, ' (', entry_sha, ')'])
b.notify(['正在下载：', entry_path])

blob_url = b.text([
    var('服务器'), '/folder_sync/blob/', var('目录ID'), '/', entry_sha,
])
blob = b.get(act_out(blob_url, '文本'), headers=key_header())
save_confirmed(blob, [entry_path], dest=[
    act_out(cfg, '配置', dkey(ROOT_SUB)), entry_path,
])
log_push()
b.end_repeat(g_each, each=True)

b.notify(['同步完成：', var('文件数'), ' 个文件已存入「下载」'])
b.else_(g_has_entries)
b.notify(['目录是空的：', var('目录名')])
b.endif(g_has_entries)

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
