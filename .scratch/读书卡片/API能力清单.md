# 微信读书 API 能力清单(读书卡片场景)

> 整理自 Tencent/WeChatReading skill v1.0.6
> 日期:2026-12-04

## 调用约定

- **Gateway:** `POST https://i.weread.qq.com/api/agent/gateway`
- **Header:** `Authorization: Bearer <WEREAD_API_KEY>`
- **Body:** JSON,**必须**含 `api_name`(接口路径,带斜杠) + `skill_version: "1.0.6"`,业务参数**平级**放最外层(不嵌套 params)
- **Python 示例:**
  ```python
  import os, requests
  r = requests.post(
      "https://i.weread.qq.com/api/agent/gateway",
      headers={"Authorization": f"Bearer {os.environ['WEREAD_API_KEY']}"},
      json={"api_name": "/shelf/sync", "skill_version": "1.0.6"},
      timeout=15,
  )
  r.raise_for_status()
  print(r.json())
  ```

---

## 读书卡片一定会用的接口(核心 3 个)

### 1. `/shelf/sync` — 全书架

**参数:**无

**返回要点:**
- `books[]`:电子书,字段含 `bookId`、`title`、`author`、`cover`、`category`、`secret`(0公开/1私密)、`readUpdateTime`(最后阅读时间,Unix 时间戳)
- `albums[]`:有声书
- `mp`:公众号文章收藏入口
- `archive[]`:自建书单

**用法:**首页卡片总览的"书架总数" = `books.length + albums.length + (mp非空?1:0)`

---

### 2. `/book/getprogress` — 单本书阅读进度

**参数:**`bookId`(string, 必填)

**返回要点:**
- `book.progress`:0-100 整数百分比
- `book.updateTime`:最后阅读时间
- `book.recordReadingTime`:累计阅读时长(**秒**)
- `book.finishTime`:读完的时间戳(`progress=100` 且有 `finishTime` 才算读完)
- `book.isStartReading`:是否开始读

**用法:**对 `/shelf/sync` 返回的 `books[]` 按 `readUpdateTime` 倒序,**取前 N 本**(推荐 5~8)分别调用,拿到每本的进度和累计时长

---

### 3. `/readdata/detail` — 总体阅读统计

**参数:**`mode`,取值 `weekly`/`monthly`/`annually`/`overall`(不传默认 `monthly`)

**返回要点:**
- `totalReadTime`:**秒**,总阅读时长
- `readDays`:有效阅读天数
- `dayAverageReadTime`:**秒**,日均(按日历日计算)
- `readLongest[]`:最常读的书(≤10 本)
- `preferCategory[]`:偏好分类(≤8 个,含时长和本数)
- `preferAuthor`:最常读的作者(已格式化字符串)
- `preferTime`:24 时阅读分布(从早 6 点起)
- `compare`:相对上期变化百分比

**⚠️ 重要:**`totalReadTime`、`dayAverageReadTime` **单位是秒**,显示要转"X 小时 Y 分钟"

**用法:**卡片顶部总览条——总时长/平均时长/偏好分类/偏好作者/阅读时段分布(可做小热力图)

---

## 单本详情增强接口(可选 1 个)

### 4. `/book/info` — 书籍元信息

**参数:**`bookId`(string, 必填)

**返回要点:**
- `title`、`author`、`translator`
- `cover`:封面图 URL
- `intro`:简介
- `category`:分类
- `publisher`、`publishTime`、`isbn`
- `wordCount`:全书字数
- `newRating`:0-100 评分(除以 10 显示,如 862→8.6 分)
- `newRatingCount`:评分人数
- `readerLink`:阅读器直链
- `deepLink`:详情页直链

**用法:**卡片背面显示的详细信息来源。注意:`/shelf/sync` 的 books[] 里已经有 title/author/cover 了,只在需要字数、ISBN、评分时才补调

---

## 笔记相关(卡片可选加分项)

### 5. `/user/notebooks` — 笔记概览

**参数:**`count`(默认 20)、`lastSort`(翻页)

**返回要点:**
- `totalBookCount`、`totalNoteCount`:有笔记的书数、总笔记数
- `books[].reviewCount`:想法数
- `books[].noteCount`:划线数
- `books[].bookmarkCount`:书签数

**用法:**卡片顶部总览加一项"共 XX 条笔记"

### 6. `/book/bookmarklist` — 单本书划线

**参数:**`bookId`

**用法:**卡片背面可以显示"我划过的 3 条经典句子"。中等复杂度,一期可以不做。

---

## 读书卡片场景用不上的接口(忽略)

- `/store/search`:书城搜索
- `/book/chapterinfo`:章节目录
- `/review/list`、`/review/list/mine`、`/review/single`:书评
- `/book/bestbookmarks`、`/book/underlines`、`/book/readreviews`:大众热门划线
- `/book/recommend`、`/book/similar`:推荐书

---

## 一期推荐调用计划

每天 cron 跑一次:

1. 调 `/shelf/sync` → 拿到 books[]、albums[]、mp
2. 对 books[] 按 `readUpdateTime` 倒序取**前 8 本在读**(progress < 100 或最近读过的)
3. 对这 8 本每本调 `/book/getprogress` → 拿进度和时长
4. 对这 8 本每本调 `/book/info` → 拿封面大图、字数、评分、readerLink
5. 调 `/readdata/detail` with `mode=overall` → 拿总览
6. (可选)调 `/user/notebooks` → 拿笔记总数
7. 组装成 PLAN.md 里定义的 JSON 结构,写回 `读书数据.md` 的 `<script id="wxread-data">`

**单次 API 调用总数:** 1(shelf) + 8×2(progress + info) + 1(readdata) + 1(notebooks) = **19 次**,完全在限流内。

---

## 需要考虑的坑

1. **时间单位陷阱:**阅读时长字段都是**秒**。SKILL.md 明文警告"禁止凭字段名或数值大小推断单位"。
2. **双层嵌套:**`/review/list` 返回里有 `reviews[].review.review.xxx` 双层嵌套,但读书卡片用不到这个接口,可以忽略。
3. **封面防盗链:**微信 CDN 可能限制 referer。前端 `<img>` 加 `referrerpolicy="no-referrer"`。
4. **书架总数公式:**官方明确要求 `books.length + albums.length + (mp非空?1:0)`,不是 `books.length`。
5. **链接构造:**不要手动拼 URL,用返回的 `readerLink`(优先) 或 `deepLink`。
