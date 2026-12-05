# 读书卡片实施 Plan(最终版)

> 目标:在 Quartz 博客首页"生活卡片"分区新增一张"读书数据"卡片,点进去展示微信读书数据(每日同步)。借书卡样式参考 https://hongliu.icu/2026/11/Wxread-Data/。
>
> 配套文件:`API能力清单.md`(放在本目录同级),执行 agent 必读。

---

## 一、技术路线:**Python 预渲染 HTML**(不是前端 JS 渲染)

之前打算用 "JSON + 前端 JS 读 script 标签",但 **Quartz 可能把 markdown 里的 `<script>` 过滤掉**(安全默认)。所以最终路线:

```
Python 脚本在 GitHub Actions 里跑
  ↓ 调微信读书 API 拿数据
  ↓ 直接生成完整 HTML(含卡片、SVG 柱状图、总览条)
  ↓ 塞进 读书数据.md 的占位区
  ↓ push 回仓库
Quartz 构建时
  ↓ markdown 内嵌的 HTML + CSS 原样输出(markdown 标准允许)
  ↓ 不需要任何 <script>,全靠 CSS :hover 实现翻面
  ↓
浏览器打开 = 纯静态页面,零 JS
```

**优点:**
- 不碰 `<script>`,规避 Quartz 过滤风险
- 翻面用 CSS `transform: rotateY`,悬停交互纯 CSS
- 24h 热力图用 SVG `<rect>`,也是静态
- 加载即可见,无白屏

---

## 二、完整数据流

```
GitHub Actions (Ubuntu runner, 免费)
  ↓ 定时任务 fetch-wxread.yml (每天 UTC 20:00 = 北京 04:00)
  ↓ 装 Python 3.11 + requests
  ↓ 读 Secrets 里的 WXREAD_API_KEY
  ↓ 跑 fetch_wxread.py
  ↓   → 调 /shelf/sync 拿书架
  ↓   → 对最近 8 本在读,各调 /book/getprogress + /book/info
  ↓   → 调 /readdata/detail?mode=overall 拿总览
  ↓   → 调 /user/notebooks 拿笔记统计
  ↓   → 一共约 19 次 API 调用
  ↓ 用模板拼 HTML,替换 读书数据.md 占位区内的内容
  ↓ git commit & push (若有变化)
  ↓
Basic_learning_record push → trigger-blog.yml 自动触发
  → quartz 仓库 deploy.yml 重建站点
  → GitHub Pages 更新
  ↓
https://evil0knight.github.io/quartz/读书数据/ 刷新
```

---

## 三、要改动/新增的文件清单

### 本仓库 `Basic_learning_record`(= 当前工作目录)

| 动作 | 路径 | 说明 |
|---|---|---|
| **改** | `index.md` | 第 43-51 行"生活卡片"区,保留原 GitHub 卡片,新增读书卡片 |
| **新增** | `读书数据.md` | 入口页(含占位区 + CSS + 底纹 SVG) |
| **新增** | `.github/scripts/fetch_wxread.py` | 拉取 + 预渲染 HTML + 写回脚本 |
| **新增** | `.github/scripts/README.md` | 整个流程 + token 刷新 + 排查 |
| **新增** | `.github/scripts/requirements.txt` | Python 依赖(只 requests) |
| **新增** | `.github/workflows/fetch-wxread.yml` | 定时任务 |

### 不动

- `quartz` 仓库完全不动,不用 clone、不用改
- `.github/workflows/trigger-blog.yml` 不动(它自己会被 push 触发)
- `.github/upload.ps1` 不动

### 用户已经完成的

- [x] 申请 Key(格式 `wrk-xxx`)
- [ ] 仓库 Settings → Secrets → Actions → New secret,Name `WXREAD_API_KEY`,Value 粘新 Key

### 执行 agent **必须先做**的冒烟测试

**在动任何代码前,先用 2 张假卡片验证 Quartz 对 CSS 翻面的支持:**

1. 新建 `读书数据.md`,放 2 张**完全预渲染的假卡片** HTML + 翻面 CSS
2. 让用户 push 一次,看 GitHub Pages 构建后的实际页面
3. 悬停能翻 → 继续;翻不动 → 退回到"只正面展示"降级方案,不做翻面

**半小时的工作,能挡掉全程最大的风险。**

---

## 四、API 调用约定(详见 `API能力清单.md`)

- Gateway:`POST https://i.weread.qq.com/api/agent/gateway`
- Header:`Authorization: Bearer <WEREAD_API_KEY>`
- Body:`{"api_name": "/xxx", "skill_version": "1.0.6", ...业务参数平级}`

### 一期用到的 5 个接口

| 接口 | 参数 | 用途 |
|---|---|---|
| `/shelf/sync` | 无 | 书架全量(books/albums/mp) |
| `/book/getprogress` | `bookId` | 单本进度、累计秒数、完成时间 |
| `/book/info` | `bookId` | 封面、字数、评分、阅读器链接 |
| `/readdata/detail` | `mode: "overall"` | 总时长、天数、偏好分类/作者、24h 分布 |
| `/user/notebooks` | `count: 20` | 笔记总数 |

**⚠️ 字段单位陷阱:**阅读时长都是**秒**,显示要转"X 小时 Y 分钟"。

---

## 五、各文件详细要求

### 1. `.github/scripts/fetch_wxread.py`

**目标:**拉数据 → 生成 HTML 片段 → 替换 `读书数据.md` 占位区。

**流程:**

1. 读 `WXREAD_API_KEY`,缺则 exit 1
2. 封装一个 `call_api(api_name, **params)` 辅助函数(统一走 gateway,retry 3 次)
3. 调 `/shelf/sync` → 得到 `books[]`,过滤掉 `albums[]`、`mp`(一期不显示)
4. 把 `books[]` 按 `readUpdateTime` 倒序,**取前 8 本**
5. 对这 8 本每本调 `/book/getprogress` + `/book/info`,合并成一个 dict
6. 调 `/readdata/detail` with `mode=overall`
7. 调 `/user/notebooks` with `count=20` 拿 `totalNoteCount`
8. 用下述模板生成 HTML 字符串
9. 读 `读书数据.md`,用正则匹配占位标记替换:
   ```
   <!-- WXREAD_START -->
   ...(任何内容)...
   <!-- WXREAD_END -->
   ```
10. 比较新旧内容:无变化就 `print("no change")` 退出 0(不触发 git commit)
11. 有变化就写回文件,exit 0

**HTML 模板(Python f-string / jinja2 风格,实现时可用 f-string 拼接):**

```html
<!-- WXREAD_START -->
<div class="wxread-container">

  <!-- 顶部总览条 -->
  <div class="wxread-overview">
    <div class="ov-item"><span class="ov-num">42</span><span class="ov-label">在读本数</span></div>
    <div class="ov-item"><span class="ov-num">205h</span><span class="ov-label">累计时长</span></div>
    <div class="ov-item"><span class="ov-num">178</span><span class="ov-label">阅读天数</span></div>
    <div class="ov-item"><span class="ov-num">1234</span><span class="ov-label">笔记条数</span></div>
    <div class="ov-item"><span class="ov-num">心理学</span><span class="ov-label">偏好分类</span></div>
    <div class="ov-sync">最后同步 2026-12-04 04:00</div>
  </div>

  <!-- 24h 阅读时段分布(SVG 柱状图) -->
  <div class="wxread-heatmap">
    <div class="hm-title">24 小时阅读习惯</div>
    <svg viewBox="0 0 480 80" class="hm-svg">
      <!-- 24 根 <rect>,高度按秒数归一化,x 从 6 点开始到次日 5 点 -->
      <rect x="0" y="40" width="18" height="40" />
      <!-- ...重复 24 次 ... -->
    </svg>
    <div class="hm-axis"><span>6:00</span><span>12:00</span><span>18:00</span><span>24:00</span><span>5:00</span></div>
  </div>

  <!-- 卡片网格 -->
  <div class="wxread-grid">

    <!-- 每本书一张卡 -->
    <div class="wxread-card">
      <div class="card-inner">

        <div class="card-face card-front">
          <img class="cover" src="https://..." alt="" referrerpolicy="no-referrer" />
          <div class="meta">
            <div class="title">深入理解计算机系统</div>
            <div class="author">Randal E. Bryant</div>
            <div class="progress"><div class="bar" style="width:73%"></div><span class="pct">73%</span></div>
          </div>
        </div>

        <div class="card-face card-back">
          <div class="back-title">深入理解计算机系统</div>
          <dl class="back-info">
            <dt>累计</dt><dd>13 小时 40 分</dd>
            <dt>字数</dt><dd>45.6 万</dd>
            <dt>评分</dt><dd>★ 8.6</dd>
            <dt>分类</dt><dd>计算机</dd>
            <dt>开始</dt><dd>2026-10-11</dd>
            <dt>最后</dt><dd>2026-12-03</dd>
          </dl>
          <a class="back-link" href="https://weread.qq.com/..." target="_blank" rel="noreferrer">打开阅读 ↗</a>
        </div>

      </div>
    </div>
    <!-- ...重复 8 次 ... -->

  </div>

</div>
<!-- WXREAD_END -->
```

**小帮助函数(脚本内实现):**

```python
def secs_to_hm(s: int) -> str:
    """896 → '14 小时 56 分'"""
    h, m = divmod(s // 60, 60)
    return f"{h} 小时 {m} 分" if h else f"{m} 分"

def num_short(n: int) -> str:
    """456789 → '45.6 万'"""
    if n >= 10000:
        return f"{n/10000:.1f} 万"
    return str(n)

def rating_show(r: int) -> str:
    """862 → '★ 8.6'(百分制转十分制)"""
    return f"★ {r/100:.1f}" if r else "暂无评分"

def ts_date(t: int) -> str:
    """Unix 时间戳 → 'YYYY-MM-DD'"""
    from datetime import datetime, timezone, timedelta
    return datetime.fromtimestamp(t, tz=timezone(timedelta(hours=8))).strftime("%Y-%m-%d")

def escape_html(s: str) -> str:
    """必须对所有来自 API 的字符串做 HTML 转义,防 XSS"""
    import html
    return html.escape(s or "", quote=True)
```

**安全约束:**
- 所有来自 API 的文本(书名、作者、简介等)**必须** `html.escape()`,不要直接拼 HTML 字符串
- URL 字段(cover、readerLink、deepLink)只接受 `https://` 前缀,其他直接丢弃

**健壮性:**
- `call_api` retry 3 次,间隔 2 秒
- 任一关键接口失败 → `exit 1`,让 Actions 失败,保留上一次的 HTML 在 md 里
- 单本书的 `/book/info` 失败 → 这本书降级显示(只用 `/shelf/sync` 里的基础字段),不整体失败

**约束:**
- Python 3.11+
- 只用 `requests` 一个外部依赖
- 不写进 git 的临时文件(response dump 等)写在 `.scratch/读书卡片/samples/` 下

---

### 2. `.github/scripts/README.md`

**必须包含:**

1. **数据流图**(复制本 plan "二、完整数据流"那段)

2. **本地测试方法:**
   ```bash
   export WXREAD_API_KEY=wrk-xxx
   python .github/scripts/fetch_wxread.py
   # 看 读书数据.md 占位区是否被替换
   git diff 读书数据.md
   ```

3. **Token 刷新流程(重要):**
   - 什么时候会失效:API Key 绑定微信登录态,有效期以 skill 页面说明为准(可能几周到几个月不等)
   - 失效现象:Actions 跑失败,API 返回 401/403
   - GitHub **会自动邮件通知**失败
   - 刷新 3 步:
     1. 打开 `https://weread.qq.com/r/weread-skills` 重新生成 Key
     2. 仓库 Settings → Secrets → `WXREAD_API_KEY` → Update 粘新 Key
     3. 去 Actions tab 手动点 "Run workflow",立刻验证

4. **常见故障排查:**
   - Actions 成功但页面没更新 → 看 `trigger-blog.yml` 是否触发 + quartz 仓库 deploy 是否跑
   - 占位区没替换 → 检查 `读书数据.md` 里 `<!-- WXREAD_START -->` 和 `<!-- WXREAD_END -->` 标记存在
   - 书封面图裂 → 已加 `referrerpolicy="no-referrer"`,还裂就是 CDN 域名变了
   - 翻面不工作 → Quartz 可能把 `<style>` 也过滤了,去 PR 评论或 Issue 反馈

5. **手动触发:**仓库 → Actions → Fetch WxRead Data → Run workflow

6. **架构图与各文件职责表**(复制本 plan 的"三、文件清单")

---

### 3. `.github/scripts/requirements.txt`

```
requests>=2.31.0
```

---

### 4. `.github/workflows/fetch-wxread.yml`

```yaml
name: Fetch WxRead Data

on:
  schedule:
    - cron: '0 20 * * *'   # UTC 20:00 = 北京 04:00
  workflow_dispatch:

permissions:
  contents: write

jobs:
  fetch:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: '3.11'
      - run: pip install -r .github/scripts/requirements.txt
      - run: python .github/scripts/fetch_wxread.py
        env:
          WXREAD_API_KEY: ${{ secrets.WXREAD_API_KEY }}
      - name: Commit & push if changed
        run: |
          if [[ -n "$(git status --porcelain 读书数据.md)" ]]; then
            git config user.name "github-actions[bot]"
            git config user.email "github-actions[bot]@users.noreply.github.com"
            git add 读书数据.md
            git commit -m "同步微信读书数据 $(date -u +'%Y-%m-%d')"
            git push
          else
            echo "No changes."
          fi
```

---

### 5. `读书数据.md`

**frontmatter + 页面骨架**(占位区由 Python 填充,外壳是人写的):

```markdown
---
title: 读书数据
---

# 读书数据

[←主页](index.md)

---

<style>
:root {
  --wx-ink: #3b2a1c;
  --wx-paper: #f4e9d3;
  --wx-paper-2: #e8d8ba;
  --wx-accent: #8c5a2b;
  --wx-muted: #7a6450;
}
[saved-theme="dark"] {
  --wx-ink: #f4e9d3;
  --wx-paper: #2a1f14;
  --wx-paper-2: #3b2a1c;
  --wx-accent: #c69960;
  --wx-muted: #a89580;
}

.wxread-container,
.wxread-container * {
  border-radius: 0 !important;
  font-family: ui-serif, Georgia, "Noto Serif SC", serif;
  color: var(--wx-ink);
}

/* 几何藏书纹底纹 */
.wxread-container {
  background-color: var(--wx-paper);
  background-image:
    repeating-linear-gradient(45deg,
      transparent 0 14px,
      var(--wx-paper-2) 14px 15px),
    repeating-linear-gradient(-45deg,
      transparent 0 14px,
      var(--wx-paper-2) 14px 15px);
  padding: 24px 16px;
}

/* 顶部总览条 */
.wxread-overview {
  display: flex; flex-wrap: wrap; gap: 24px;
  padding: 16px 20px; margin-bottom: 20px;
  background: var(--wx-paper-2);
  border: 1px solid var(--wx-accent);
}
.ov-item { display: flex; flex-direction: column; min-width: 80px; }
.ov-num { font-size: 22px; font-weight: 700; color: var(--wx-accent); }
.ov-label { font-size: 12px; color: var(--wx-muted); }
.ov-sync { margin-left: auto; font-size: 12px; color: var(--wx-muted); align-self: flex-end; }

/* 24h 柱状图 */
.wxread-heatmap { padding: 12px 20px; margin-bottom: 20px; background: var(--wx-paper-2); border: 1px solid var(--wx-accent); }
.hm-title { font-size: 13px; color: var(--wx-muted); margin-bottom: 6px; }
.hm-svg { width: 100%; height: auto; display: block; }
.hm-svg rect { fill: var(--wx-accent); }
.hm-axis { display: flex; justify-content: space-between; font-size: 11px; color: var(--wx-muted); margin-top: 4px; }

/* 卡片网格 */
.wxread-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 20px;
}

/* 单张卡 */
.wxread-card {
  height: 320px;
  perspective: 1000px;
}
.card-inner {
  position: relative; width: 100%; height: 100%;
  transition: transform 0.6s;
  transform-style: preserve-3d;
}
.wxread-card:hover .card-inner { transform: rotateY(180deg); }
.card-face {
  position: absolute; inset: 0;
  backface-visibility: hidden;
  background: var(--wx-paper-2);
  border: 1px solid var(--wx-accent);
  padding: 12px;
  display: flex; flex-direction: column;
}
.card-back { transform: rotateY(180deg); }

.card-front .cover {
  width: 100%; height: 190px; object-fit: cover;
  margin-bottom: 8px;
}
.card-front .title { font-size: 14px; font-weight: 600; line-height: 1.3; }
.card-front .author { font-size: 12px; color: var(--wx-muted); margin: 4px 0 8px; }
.card-front .progress {
  position: relative; height: 6px; background: var(--wx-paper);
  border: 1px solid var(--wx-accent);
}
.card-front .progress .bar { height: 100%; background: var(--wx-accent); }
.card-front .progress .pct { position: absolute; right: 0; top: -16px; font-size: 11px; color: var(--wx-muted); }

.card-back .back-title { font-size: 16px; font-weight: 700; margin-bottom: 12px; border-bottom: 1px solid var(--wx-accent); padding-bottom: 6px; }
.card-back dl { display: grid; grid-template-columns: auto 1fr; gap: 6px 12px; margin: 0; font-size: 13px; }
.card-back dt { color: var(--wx-muted); }
.card-back dd { margin: 0; }
.back-link { margin-top: auto; font-size: 12px; color: var(--wx-accent); text-decoration: none; }

/* 窄屏 */
@media (max-width: 420px) {
  .wxread-grid { grid-template-columns: 1fr; }
  .ov-sync { margin-left: 0; width: 100%; }
}
</style>

<!-- WXREAD_START -->
<div class="wxread-container">
  <p style="color: var(--wx-muted); text-align: center; padding: 40px;">
    数据尚未同步,请等待首次 workflow 运行,或去 Actions 手动触发 Fetch WxRead Data。
  </p>
</div>
<!-- WXREAD_END -->
```

**要点:**
- `<style>` 标签是 markdown 允许的,markdown 标准支持 HTML 块级元素(`<style>` 和 `<script>` 不同,前者 Quartz 过滤概率低得多)
- 占位区首次是一个"等待同步"的提示,Python 跑完一次后被替换成真实卡片
- 不要加任何 `<script>` 标签

---

### 6. `index.md` 修改

把第 43-51 行的"生活卡片"区从:

```html
<div class="card-grid">
  <a class="card" href="https://github.com/evil0knight" target="_blank">
    <div class="card-icon">🐙</div>
    <div class="card-body">
      <div class="card-title">evil0knight</div>
      <div class="card-desc">查看我的所有开源项目 →</div>
    </div>
  </a>
</div>
```

改成(**在 GitHub 卡片后面新增读书卡片**):

```html
<div class="card-grid">
  <a class="card" href="https://github.com/evil0knight" target="_blank">
    <div class="card-icon">🐙</div>
    <div class="card-body">
      <div class="card-title">evil0knight</div>
      <div class="card-desc">查看我的所有开源项目 →</div>
    </div>
  </a>
  <a class="card" href="读书数据.md">
    <div class="card-icon">📖</div>
    <div class="card-body">
      <div class="card-title">读书数据</div>
      <div class="card-desc">微信读书 · 每日同步</div>
    </div>
  </a>
</div>
```

---

## 六、开发步骤(推荐顺序)

1. **冒烟测试(第 1 步,必做):**
   - 新建 `读书数据.md`,只放 `<style>` + 2 张假卡片(完整预渲染 HTML)
   - 改 `index.md` 加卡片入口
   - 让用户 push 一次,看 GitHub Pages 构建后翻面是否工作
   - ✅ 工作 → 进入第 2 步
   - ❌ 不工作 → 回报用户,降级为"只正面展示"(去掉 `.card-back` 和翻面 CSS)

2. **骨架完善:**在 `读书数据.md` 里把全部 CSS 和占位区写完整

3. **写 Python 脚本:**用 mock 数据(内部写死几条假记录,不接 API)跑一次,生成 HTML 塞进 md,本地看效果

4. **接真实 API:**替换 mock 为 `call_api()`,用用户的 Key 本地跑一次验证

5. **写 workflow + README**

6. **交付:**让用户去 Settings → Secrets 添加 `WXREAD_API_KEY`,然后手动触发一次 workflow,验证完整链路

---

## 七、一期决策(已填默认值)

| 问题 | 决策 | 备注 |
|---|---|---|
| 要不要笔记统计? | **要** | 调 `/user/notebooks` 拿 `totalNoteCount` 放总览条 |
| 卡片显示几本? | **8 本** | 按 `readUpdateTime` 倒序取前 8 |
| 要不要有声书? | **不要** | 一期只做电子书 `books[]`,忽略 `albums[]`/`mp` |
| 要不要 24h 热力图? | **要** | SVG 柱状图,数据来自 `/readdata/detail.preferTime` |
| 几何藏书纹按书参数生成? | **不要** | 用重复 45° 斜纹底纹,所有书共用 |

---

## 八、风险点(执行 agent 要知道)

1. **Quartz 过滤 `<style>` 的概率低但不是零** → 冒烟测试挡掉
2. **微信读书 CDN 防盗链** → 已加 `referrerpolicy="no-referrer"`,还裂是另一问题
3. **Key 有效期** → GitHub 会邮件通知 Actions 失败,README 里写了刷新流程
4. **HTML 注入** → 所有 API 返回的文本**必须** `html.escape()`
5. **单本接口失败不要整体失败** → 单本 `/book/info` 挂了就只用基础字段,别让一本坏书毁了整页

---

## 九、约束(来自 CLAUDE.md)

- 中文沟通,回答简洁
- 新增依赖只有 `requests` 一个,已明确
- 执行完代码后**不要主动 push**,等用户确认(workflow 里的 push 是运行时预期,不算 agent 主动)
- 临时文件、API 响应样例统一放 `.scratch/读书卡片/samples/`
- `读书数据.md` 是功能页不是笔记,不需要加 MOC 入口,只加顶部 `[←主页](index.md)`
