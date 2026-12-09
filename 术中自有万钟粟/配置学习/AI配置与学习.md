## AI基础知识记录

[← 返回 MOC](MOC.md) | [← 主页](../../index.md)

## 基础知识记录

**API** 的全称是 Application Programming Interface（应用程序编程接口）。

[api价格换算与API中转站挑选](api价格换算.md)

[Claude Code封号机制深度调查报告](https://bytedance.sg.larkoffice.com/docx/QNsIdi8VFoKm00xY8SRlkXxygve),[claude账号防封博客文章(未实验)](https://www.neomelt.cloud/posts/claude-sign-up-guide)

> [!warning] ⚠️ 注意
> **底下的都过时了,直接装CCSWITCH:[下载链接](https://github.com/farion1231/cc-switch/releases/tag/v3.16.2)**
>
> **有两个版本的,选安装版的,移动版的对于有些可以自动导入CCS的网站不方便**
>
> ---------2026/6/18

## 如何接入API:

本人只用过VScode

如果有过购买CC的经历,因为各家的设置不同,可能会出现覆盖现象,我们要统一设置把旧的删掉!

### 1删环境变量:

设置进入"高级系统设置",因为删除要管理员权限--->环境变量---->在系统变量里删除 `ANTHROPIC_AUTH_TOKEN`和 `ANTHROPIC_BASE_URL`

### 2删掉Claude Code 的 settings.json

"C:\Users\17443\.claude\settings.json"大概在这里

这里的17443是我的系统名,根据自己的改,粘贴进去,从这里设置太麻烦

```
{
  "includeCoAuthoredBy": false,
  "permissions": {
    "allow": [
      "Bash(python:*)"
    ]
  },
  "model": "sonnet[1m]"
}
```

### 3使用 VS Code 官方的终端环境变量注入字段

打开C:\Users\17443\AppData\Roaming\Code\User\settings.json,也就是ctrl+shift+p--->选择:打开用户设置(josn)--->

![1775711525596](image/AI配置与学习/1775711525596.png)

没有就在末尾添加上

```
"terminal.integrated.env.windows": {
    "ANTHROPIC_API_KEY": "sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxf",
    "ANTHROPIC_BASE_URL": "https://xxx.xxx",
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"
  },
```

有的人根据官方设置长这样的,是因为他们用的Claude Code 的 settings.json,如果按照我的设置,要改掉,如果还是不行,那就是有其他问题,就改回去吧

![1775711790920](image/AI配置与学习/1775711790920.png)

## 如何选择API中转站:

https://llmtest.cn/leaderboard
这个网站是CC的中转站榜单,还有测试CCapi的功能,跟着里面选就好了

最推荐https://spatialai.vip/

[API聚合导航](https://api.daheiai.com/)//某个收集癖的宝库哈哈,虽然我也有点

## codex设置:

[Codex设置](./Codex设置.md)

VS设置
