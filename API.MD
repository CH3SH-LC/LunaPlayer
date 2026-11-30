# 线上音乐接口说明（明月浩空 myhkw.cn）

在线搜索、试听与下载统一走付费接口 **明月浩空音乐**（https://s.myhkw.cn/）。
下面的参数与返回字段都按实测整理。

## API KEY（重要）

密钥是**用户自己的付费凭证**，代码里不硬编码、仓库里也不应出现。读取顺序：

1. 环境变量 `MYHKW_API_KEY`
2. 本机配置文件 `~/.lunaplayer/config.json` 里的 `myhkw_api_key`
   （在应用内 “设置 → 在线音乐” 填写）

两者都没有时，搜索会直接提示“未配置 API KEY”，**不发出任何请求**。
错误信息与日志中的密钥会被替换成 `***`（`_redact()`），防止泄露到日志或截图。

## 接口一览

| 用途 | 地址 | 关键参数 |
| --- | --- | --- |
| 搜索 | `https://myhkw.cn/open/music/search` | `name`、`type`、`page`、`limit`、`format=1` |
| 歌曲信息 | `https://myhkw.cn/open/music/info` | `id`、`type`、`url=1`、`pic=1`、`lrc=1` |
| MP3 地址 | `https://myhkw.cn/open/music/url` | `id`、`type` |
| 歌词 | `https://myhkw.cn/open/music/lrc` | `id`、`type` |
| 封面 | `https://myhkw.cn/open/music/pic` | `id`、`type` |

请求方式 GET/POST，所有接口都要带 `key=<用户密钥>`。
统一返回 `code`（1 成功 / 0 失败）、`msg`、`data`。

平台代码 `type`：`wy`（网易，界面 id `netease`）、`qq`（QQ）。

## 搜索

```
GET https://myhkw.cn/open/music/search?key=<KEY>&name=晴天&type=qq&page=1&limit=10&format=1
```

```json
{
  "code": 1,
  "msg": "获取成功",
  "data": [
    {"type": "qq", "id": "0039MnYb0qxYhV", "name": "晴天",
     "album": "叶惠美", "artist": "周杰伦", "pic_id": "000MkMni19ClKG"}
  ]
}
```

- 搜索结果**不含** MP3 地址和歌词，只有 id。
- `artist` 可能是字符串，也可能是字符串数组（多歌手），后者代码用 `/` 拼接。

## 歌曲信息（解析地址 + 歌词）

```
GET https://myhkw.cn/open/music/info?key=<KEY>&id=0039MnYb0qxYhV&type=qq&url=1&pic=1&lrc=1
```

```json
{
  "code": 1,
  "msg": "获取成功",
  "data": {
    "name": "晴天", "album": "叶惠美", "artist": "周杰伦",
    "picid": "000MkMni19ClKG",
    "url": "https://aqqmusic.tc.qq.com/M800003Qui1q2u1Zho.mp3?guid=…&vkey=…",
    "pic": "https://y.gtimg.cn/music/photo_new/T002R800x800M000000MkMni19ClKG.jpg?max_age=2592000",
    "lrc": "[ti:晴天]\n[ar:周杰伦]\n[al:叶惠美]\n…"
  }
}
```

一次请求即可拿到 MP3 地址 + 歌词 + 封面，所以程序只在**用户真正使用某首歌时**
（加入播放列表 / 下载）才调用它，不给每条搜索结果都花一次额度。

`url` 中的 `vkey` 是临时签名（缓存约 5 小时），过期后重新解析即可。

## 程序内的调用流程

1. `search()`：只解析列表，生成 `Song(remote_ref="<type>:<id>")`，`file_path` 为空。
2. `resolve(song)`：调 `info`，填入 `file_path`（MP3 地址）与 `lyrics_text`。
3. `download(song, dir)`：未解析时先自动解析再下载；歌词由 `download_lyrics()` 写成同名 `.lrc`。

## 平台

界面只保留 **网易云** 与 **QQ**。接口本身还支持 `kw`（酷我）、`kg`（酷狗）、`mg`（咪咕）、
`qi`（千千），需要时在 `PLATFORM_TYPES` 与 `PLATFORMS` 中各加一行即可。

## 已知限制

- 额度按请求计费：搜索一次算一次，解析/下载每首再各算一次，因此列表不做实时解析。
- `code=0` 时 `msg` 是中文说明（密钥无效、可用次数不足、无版权等），界面原样展示。
- 无版权或需要 VIP 的歌曲 `url` 可能为空、或下载下来是网页；下载时会校验响应内容，
  命中网页会提示“该歌曲无版权或链接已失效”，不会把错误页存成音频文件。

