# 线上音乐搜索接口说明

本软件不绑定单一接口站点。所有站点都实现了同一套“maicong/music”风格接口，
站点清单维护在 `app/services/music_provider.py` 的 `SOURCES` 中，**新增站点只需加一条记录**。

## 已接入的站点

| id | 地址 | 已知可用平台 |
| --- | --- | --- |
| `imfang` | `https://m.imfang.net/` | 网易云、QQ |
| `iqwq` | `https://music.iqwq.cn/` | 网易云 |

> 旧接口 `https://music.90svip.cn/` 已无法连接，已从列表中移除。
> 界面选择“自动选择”时按上表顺序尝试，某个站点失败会自动切换到其余站点。

## 数据格式
### 列表
请求方法：POST+XHR

数据类型：application/x-www-form-urlencoded; charset=UTF-8

返回类型：application/json

input: 用户输入

filter：过滤类型，如name, id等。本软件仅实现name

type：提供商。接口支持 netease（网易）、qq、kugou（酷狗）、kuwo（酷我），
但界面上只保留**网易**与**QQ**两个入口——酷狗两边都返回 404，酷我拿不到可用直链。

page： 页数

各站点对平台的覆盖并不完整（见上表），代码用 `MusicSource.supports` 标注，
搜索时自动跳过不支持该平台的站点。

### 歌曲/歌词/封面(url/lrc/pic)
请求方法：GET

数据格式：见下面请求示例-请求列表-返回数据部分

所有歌曲以mp3格式返回

歌曲和封面均会重定向

新站点返回的是各平台 CDN 直链（网易为 `http://music.163.com/song/media/outer/url?id=xxx.mp3`，
QQ 为 `.m4a`），无版权 / 需 VIP 的歌曲会返回站点错误页或 403，下载时会校验响应内容。

## 请求示例

### 请求列表

**请求代码**（以 `https://m.imfang.net/` 为例，其余站点把域名换掉即可）

```powershell
$session = New-Object Microsoft.PowerShell.Commands.WebRequestSession
$session.UserAgent = "Mozilla/5.0 (Linux; Android 6.0; Nexus 5 Build/MRA58N) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.0.0 Mobile Safari/537.36 Edg/127.0.0.0"
Invoke-WebRequest -UseBasicParsing -Uri "https://m.imfang.net/" `
-Method "POST" `
-WebSession $session `
-Headers @{
"authority"="m.imfang.net"
  "method"="POST"
  "path"="/"
  "scheme"="https"
  "accept"="application/json, text/javascript, */*; q=0.01"
  "accept-encoding"="gzip, deflate, br, zstd"
  "accept-language"="zh-CN,zh-TW;q=0.9,zh;q=0.8,en-US;q=0.7,en;q=0.6"
  "dnt"="1"
  "origin"="https://m.imfang.net" # Important
  "priority"="u=1, i"
  "referer"="https://m.imfang.net/?name=Test&type=netease" # Important
  "sec-ch-ua"="`"Not)A;Brand`";v=`"99`", `"Microsoft Edge`";v=`"127`", `"Chromium`";v=`"127`""
  "sec-ch-ua-mobile"="?1"
  "sec-ch-ua-platform"="`"Android`""
  "sec-fetch-dest"="empty"
  "sec-fetch-mode"="cors"
  "sec-fetch-site"="same-origin"
  "x-requested-with"="XMLHttpRequest" # Important
} `
-ContentType "application/x-www-form-urlencoded; charset=UTF-8" `
-Body "input=Test&filter=name&type=netease&page=1"
```

**返回数据**

```json5
{
  "data": [
    {
      "type": "netease",
      "link": "http://music.163.com/#/song?id=3336542475",
      "songid": 3336542475,
      "title": "TEST ME",              // 旧站字段名为 name
      "author": "ちゃんみな",           // 旧站字段名为 artist
      "url": "http://music.163.com/song/media/outer/url?id=3336542475.mp3", // 音频直链
      "lrc": "[00:00.000] 作曲 : ちゃんみな\n[00:01.000] 作词 : ...",       // 内嵌歌词文本；旧站为歌词 URL
      "pic": "http://p1.music.126.net/xxx/xxx.jpg?param=300x300"            // 封面；旧站字段名为 cover
    },
    {
      "type": "netease",
      "link": "http://music.163.com/#/song?id=1822070830",
      "songid": 1822070830,
      "title": "TEST",
      "author": "邓典果DDG",
      "url": "http://music.163.com/song/media/outer/url?id=1822070830.mp3",
      "lrc": "[00:00.000] 作词 : 邓典果DDG\n[00:01.000] 作曲 : 邓典果DDG",
      "pic": "http://p1.music.126.net/xxx/xxx.jpg?param=300x300"
    }
    // 以下省略
  ],
  "code": 200,
  "error": ""
}
```

### 请求歌词

当前接入的两个站点直接把歌词**内嵌在搜索结果的 `lrc` 字段**里，无需再发请求，
代码会把它写成与音频同名的 `.lrc` 文件。

下面这种「`lrc` 是 URL」的形态仍然被兼容（旧站即如此），此时用 GET 抓取：

**请求代码**（`<站点>` 与签名参数由该站点的搜索结果给出）

```powershell
$session = New-Object Microsoft.PowerShell.Commands.WebRequestSession
$session.UserAgent = "Mozilla/5.0 (Linux; Android 6.0; Nexus 5 Build/MRA58N) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.0.0 Mobile Safari/537.36 Edg/127.0.0.0"
Invoke-WebRequest -UseBasicParsing -Uri "<站点>/api.php?get=lrc&type=qq&id=004Y6ZHz2Yaj1X&sign=696fBRAN6JUZA&t=1782019544" `
-WebSession $session `
-Headers @{
"authority"="music.90svip.cn"
  "method"="GET"
  "path"="/api.php?get=lrc&type=qq&id=004Y6ZHz2Yaj1X&sign=696fBRAN6JUZA&t=1782019544"
  "scheme"="https"
  "accept"="*/*"
  "accept-encoding"="gzip, deflate, br, zstd"
  "accept-language"="zh-CN,zh-TW;q=0.9,zh;q=0.8,en-US;q=0.7,en;q=0.6"
  "dnt"="1"
  "priority"="u=1, i"
  "referer"="<站点>/?name=Test&type=qq"
  "sec-ch-ua"="`"Not)A;Brand`";v=`"99`", `"Microsoft Edge`";v=`"127`", `"Chromium`";v=`"127`""
  "sec-ch-ua-mobile"="?1"
  "sec-ch-ua-platform"="`"Android`""
  "sec-fetch-dest"="empty"
  "sec-fetch-mode"="cors"
  "sec-fetch-site"="same-origin"
}
```

**返回数据**

```
[ti:Test]
[ar:Timmies]
[al:Test]
[by:]
[offset:0]
[00:00.00]Test - timmies
[00:01.16]Lyrics by：Timmies
[00:02.32]Composed by：Timmies
[00:03.48]You know my friends tryna tell me that I drink too much
[00:07.15]I know they're right but right now it feels good
[00:11.20]Yeah everyone's tryna tell me I go out too much
[00:14.92]But they don't know that it's all about you
[00:19.19]I feel good I'm all right
[00:23.41]It's 2 AM and I wonder where you are
[00:26.64]If I could turn back time
[00:31.12]We be more than a beautiful scar
[00:34.78]Now I find myself at night out of place
[00:38.99]Looking for your eyes in the crowd
[00:42.41]I'ma break my plans tonight go to space
[00:46.71]Leaving all my troubles behind
[00:49.87]You know my friends tryna tell me that I drink too much
[00:53.55]I know they're right but right now it feels good
[00:57.59]Yeah everyone's tryna tell me I go out too much
[01:01.30]But they don't know that it's all about you
[01:22.89]I saw you on my mind
[01:27.16]You pull me back when I try to move on
[01:30.50]Fallen through a thousand times
[01:34.98]Been drinking about you since you've been gone
[01:38.59]Now I find myself at night out of place
[01:42.78]Looking for your eyes in the crowd
[01:46.05]I'ma break my plans tonight go to space
[01:50.61]Leaving all my troubles behind
[01:53.76]You know my friends tryna tell me that I drink too much
[01:57.43]I know they're right but right now it feels good
# 以下省略
```

## 已知限制

- 各站点对平台的覆盖不完整（如 `imfang` 搜不到酷我、`iqwq` 不支持 QQ），
  搜索时会跳过不支持该平台的站点。
- 酷狗（两个站点都 404）与酷我（无可用直链）已从平台入口中移除。
- 音频直链由各平台 CDN 给出，无版权 / 需 VIP 的歌曲会返回错误页或 403。
  下载时会校验响应内容，命中错误页会提示“该歌曲无版权或链接已失效”，
  不会把网页存成音频文件。