# 微信读书同步

[←主页](../../index.md) | [微信读书页面](../../微信读书.md)

---

## 第一次启用

1. 将 `.github/scripts/fetch_wxread.py`、`.github/workflows/fetch-wxread.yml` 和修改后的 `微信读书.md` 上传到 `Basic_learning_record` 的 `main` 分支。
2. 打开 [微信读书官方 Key 页面](https://weread.qq.com/r/weread-skills)，登录自己的账号，生成并复制 `wrk-` 开头的 API Key。
3. 打开 `Basic_learning_record` 仓库 → **Settings → Secrets and variables → Actions → Secrets → New repository secret**：
   - Name：`WXREAD_API_KEY`
   - Secret：粘贴 API Key。
4. 同一 Secrets 页面应已存在 `BLOG_TRIGGER_TOKEN`，原来的 `trigger-blog.yml` 正在使用它。此令牌还需有权限向 `evil0knight/quartz` 发送 `repository_dispatch`。普通 PAT 需要目标私有仓库的 `repo` 权限，fine-grained PAT 需要选择目标仓库并授予 **Contents: Read and write**。如果现有博客通知正常，先复用原值，无需新建。
5. 仓库 → **Actions → Fetch WxRead Data → Run workflow → Branch: main → Run workflow**。
6. 等任务成功后，确认 `微信读书.md` 出现机器人提交，页面状态从“设计预览”变为“已同步”。然后到 `evil0knight/quartz` 的 **Actions** 检查博客构建，完成后刷新博客的 `/quartz/微信读书/` 页面。

脚本不需要在你的电脑上常驻。GitHub 每天 UTC 20:17，即北京时间次日 04:17 自动运行；定时任务可能排队延迟，需要时可以手动运行。

## 所有公开书籍评论

按用户要求默认开启个人评论展示，无需再配置变量。脚本先遍历 `/user/notebooks` 的所有 `lastSort` 分页，再对当前书架中明确标记 `secret=0` 的书籍调用 `/review/list/mine`，沿 `synckey` 获取全部分页。此处包括自己的划线想法、章节点评和整本书评，不抓取其他读者的评论。

评论按书籍折叠、按时间倒序展示，保留全文、换行、相关原文和章节。不受首页 `--book-limit` 候选数量限制，也不截断到 240 字。私密、未明确公开、已不在当前书架且无法核实隐私状态的书籍不公开；本接口也不用于获取你在别人的想法下发表的回复。

分页失败、游标缺失或重复时，本次任务失败并保留旧页面，不会把不完整结果当作“全部评论”发布。若需要关闭，添加仓库 **Variable** `WXREAD_PUBLISH_REVIEWS=false`，再同步一次。

## 可选：公开近期划线

个人评论按上一节默认公开；独立划线摘录仍默认关闭。

需要开启时：仓库 → **Settings → Secrets and variables → Actions → Variables → New repository variable**：

- Name：`WXREAD_PUBLISH_NOTES`
- Value：`true`

保存后重新运行任务。脚本会检查最近笔记列表前 20 项中、最近 3 本公开书籍的划线，选取其中最新一条，最多 240 字。标题明确标注为“近期公开书籍中的最新划线”，不代表全账户所有笔记中的最新一条；此开关只控制独立划线，个人想法和点评由上一节的评论区展示。删除变量或改为 `false`，再次同步即可移除当前页面中的划线正文；已经提交到 Git 的内容仍会留在历史记录中。

## 同步范围与数据口径

| 模块 | 来源及行为 |
|---|---|
| 本月时长、自然日均 | `/readdata/detail` 的 `monthly`；单位为秒。日均按自然日计算 |
| 本月读完 | 月度 `readStat` 中 `stat=读完` 的 `counts`；缺失时显示 `—`，不靠局部书架估算 |
| 累计时长、有效天数 | `overall.totalReadTime`、`overall.readDays`；时长包含阅读和听书 |
| 笔记总数 | `/user/notebooks.totalNoteCount`，包含划线、想法/点评、书签 |
| 年度热力图 | `annually.dailyReadTimes`；缺失时只显示有明确日级数据的月份，未知日期显示空心，不当作零 |
| 近 30 天 | 本月和必要时上个月的 `monthly.readTimes`；跨年也会查上年 12 月 |
| 最近在读、最近读完 | 按最近阅读时间扫描前 24 本公开候选电子书，分别最多展示 6 本；进度为 100% 且存在完成时间才算读完 |
| 单本阅读时长 | 优先用 `overall.readLongest[].readTime`，其次年度、月度同名字段，并分别标记累计、本年、本月；进度记录字段仅在大于零时作为单独口径的后备。进度接口返回 0 不直接解释为零阅读，无法可靠获取时显示暂无数据 |
| 我的评论 | 遍历所有笔记本页和每本公开书的 `/review/list/mine` 分页，全文展示，不受首页候选扫描数量限制 |
| 真实封面、评分、链接 | `/book/info`，兼容 `bookInfo` / `book` 包装，缺失字段回退到同一本书的统计排行元数据和书架字段，不用空值覆盖已有值；评分是百分制，除以 10 显示为十分制 |
| 阅读分类 | `overall.preferCategory`，按已返回分类的阅读时长计算占比，不使用相对偏好权重 `val` |
| 开始阅读日期、累计字数 | 不生成：没有可靠的首次阅读日期字段，部分书架也不能推算账户累计字数 |

只公开 `secret=0` 的电子书详情，不展示私密或未明确公开的书籍；总时长、天数、笔记数量、分类图等仍是账户整体统计。封面和跳转地址只允许 HTTPS；书名、作者和划线都会先做 HTML 转义。

## 文件职责

| 文件 | 职责 |
|---|---|
| `fetch_wxread.py` | 调用官方 Gateway，生成 HTML 和 SVG，原子替换页面标记区 |
| `test_fetch_wxread.py` | 离线测试：口径、跨年、私密过滤、转义、失败不覆盖及请求格式 |
| `../workflows/fetch-wxread.yml` | 安装 Python、运行脚本、仅提交页面、直接通知 Quartz 重建 |
| `../../微信读书.md` | 样式与页面外壳；`WXREAD_START` 到 `WXREAD_END` 之间由脚本管理 |

```text
GitHub 定时 / 手动运行
  → Python 从 Secrets 读取 Key
  → 微信读书 API
  → 更新 微信读书.md
  → GITHUB_TOKEN 提交并推送到 main
  → BLOG_TRIGGER_TOKEN 通知 quartz
  → Quartz 构建并发布博客
```

`GITHUB_TOKEN` 产生的 push 不会再次触发原来的 push 工作流，因此同步任务会自行发送 `notes-updated` 通知，不依赖工作流连锁触发。即使页面无变化，也会发送通知，便于恢复上次通知失败的情况。原有 `trigger-blog.yml` 无需修改。

## 本地检查

要求 Python 3.11 或更新版本，只用标准库，不需要 `pip install`。

离线测试，不需要 Key，也不访问微信读书：

```powershell
python -m unittest discover -s .github/scripts -p "test_*.py" -v
```

需要本地真实同步时，PowerShell 可安全输入 Key，不把实际值写进命令历史：

```powershell
$wxreadSecret = Read-Host "微信读书 API Key" -AsSecureString
$env:WXREAD_API_KEY = [System.Net.NetworkCredential]::new('', $wxreadSecret).Password
try {
    python .github/scripts/fetch_wxread.py
} finally {
    Remove-Item Env:WXREAD_API_KEY
    Remove-Variable wxreadSecret
}
```

默认更新仓库根目录的 `微信读书.md`。`--output` 可以指定另一个包含同样标记的 Markdown 文件。`--book-limit 48` 可扩大候选书扫描范围，但会增加调用次数和执行时间。GitHub 任务默认使用 24；没有安装 `requests` 等第三方依赖。

API Key 只存在于环境变量，不写入页面、JSON 缓存或日志。不要上传真实 API 响应；本地 `.scratch` 目录不是忽略目录。

## 失败处理

| 现象 | 处理 |
|---|---|
| `缺少 WXREAD_API_KEY` | 检查是否添加为仓库 **Secret**，名称必须一致，不是 Variable |
| HTTP 401 / 403 | 去官方 Key 页面重新生成，在 Secrets 中更新，然后重新运行任务 |
| 业务错误 | 可能是 Key、权限或接口变化；日志不输出完整响应，以免暴露凭据 |
| 网络失败 | 自动重试临时网络、429、5xx 错误，最多 3 次；关键接口仍失败则任务失败，原页面保留 |
| 个人评论分页报错 | 检查任务日志中的接口名称；脚本不发布半份评论列表。修复 Key、网络或接口变动后重新运行 |
| 单本时长显示暂无 | 该书不在统计接口返回的时长排行中且进度记录无有效值；排行通常只返回最多 10 项，不能据此补造时长 |
| 热力图有空心格、笔记显示暂无 | 可选字段或接口未提供，其他模块仍正常同步，不用假数据补齐 |
| 页面有机器人提交，但博客未更新 | 检查同步任务的 `Trigger Quartz rebuild` 步骤和 quartz 的构建日志；修复 `BLOG_TRIGGER_TOKEN` 后再运行 |
| 推送被拒绝 | 检查 Actions 工作流写入权限、main 分支保护。任务不会强制推送；仓库策略若禁止机器人直推，需要调整为允许或另改 PR 流程 |
| 定时任务没运行 | 确认 workflow 在默认分支 main、Actions 已启用；长期无活动的公开仓库可能自动暂停 schedule，需要在 Actions 中重新启用 |

任务日志会输出时长、字数、评分的实际覆盖本数和公开评论条数，不输出原始响应或评论正文。关键请求（书架、本月、累计、启用时的评论全量分页）失败时，不覆盖旧页面；可选详情失败只影响对应模块。脚本在首次调用前检查页面标记，生成完成后才原子替换文件。

## 接口依据

按腾讯官方 [WeChatReading](https://github.com/Tencent/WeChatReading) 的 `skills/SKILL.md`、`book.md`、`readdata.md`、`notes.md`、`shelf.md` 实现，核对日期：2026-12-05，版本号 `1.0.6`。请求参数平铺在 body，年度 `readTimes` 是月桶，不能当作逐日数据。
