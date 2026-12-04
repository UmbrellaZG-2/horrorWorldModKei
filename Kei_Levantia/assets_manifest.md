# 素材清单 — Kei / Levantia 角色mod

角色：《恐怖的世界》角色mod · 本名 **圭(Kei)** / 魔法少女名 **莱万提亚(Levantia)**
画风：**方案 A — 1-bit 黑白网点（Bayer 4×4 抖动）+ 局部点缀色（粉/红/湖蓝）+ 1px 白色外描边**
参考图：`_ref/dailyKei.png`（日常形态）、`_ref/dailyRevan.png`（魔法少女形态）

## 文件 ↔ 参考图 ↔ 尺寸 ↔ 来源 对照表

| 目标文件 (放 `character/char_kei/`) | 尺寸 | 用途 | 参考图 | 生成方式 |
|---|---|---|---|---|
| `para_portrait_a.png` | 195×164 | 第一套衣服胸像立绘（日常·圭） | dailyKei | **Gemini + 脚本网点化** |
| `para_portrait_b.png` | 195×164 | 第二套衣服胸像立绘（战服·莱万提亚） | dailyRevan | **Gemini + 脚本网点化** |
| `para_back.png` | 256×288 | 谜团界面背影（战服 3/4 背影） | dailyRevan | **Gemini + 脚本网点化** |
| `para_home.png` | 171×214 | 家中立绘（日常居家半身） | dailyKei | **Gemini + 脚本网点化** |
| `para_chibi.png` | 105×57 | 探索阶段 Q 版小人（2 头身） | dailyRevan | **Gemini + 脚本网点化** |
| `para_icon.png` | 18×18 | 选人界面图标（白底黑四角） | dailyKei | **程序派生**（从 portrait_a 裁脸缩） |
| `para_low_stamina.png` | 195×164 | 低血量 | portrait_a | **程序派生**（红网点抖动） |
| `para_low_reason.png` | 195×164 | 低san值 | portrait_a | **程序派生**（去色+暗网点） |
| `para_ritual_mask.png` | 195×164 | 邪教面具 | portrait_a | **程序派生**（像素硬边面具） |
| `para_karukosa.png` | 195×164 | 洞洞面具 | portrait_a | **程序派生**（像素硬边面具） |
| `para_crestfallen.png` | 195×164 | 颓丧面具 | portrait_a | **程序派生**（像素面具+裂痕） |
| `para_cursed_sign.png` | 195×164 | 诅咒印记 | portrait_a | **程序派生**（黑色螺旋印记） |
| `para_broken_nose.png` | 195×164 | 摔断鼻子 | portrait_a | **程序派生**（鼻部红血块） |
| `para_insumasu.png` | 195×164 | 长鱼鳃 | portrait_a | **程序派生**（颈部黑色鱼鳃） |
| `para_slit_mouth.png` | 195×164 | 裂口女剪脸 | portrait_a | **程序派生**（嘴角红色裂痕） |
| `para_hunger.png` | 195×164 | 饥饿状态 | portrait_a | **程序派生**（暗网点+眼窝阴影） |

> 说明：程序派生的 10 张状态图默认基于 **portrait_a（日常圭）** 派生。若希望基于战服派生，改 `build_assets.py` 里的 `STATUS_BASE`。

## Gemini 出图（5 张）→ 存到 `_raw_gemini/`
按 `gen_prompts.md` 生成后，把 PNG 原图存为：
- `_raw_gemini/portrait_a.png`
- `_raw_gemini/portrait_b.png`
- `_raw_gemini/back.png`
- `_raw_gemini/home.png`
- `_raw_gemini/chibi.png`

原图推荐纯绿 `#00FF00` 背景（也兼容透明底）。每生成一张即可单独处理验收：
```powershell
python build_assets.py --one portrait_a
python build_assets.py --one portrait_b
python build_assets.py --one back
python build_assets.py --one home
python build_assets.py --one chibi
```
如果系统默认 `python` 不可用，改用：
```powershell
uv run --with pillow python build_assets.py --one portrait_a
```

5 张图都准备好后，运行完整构建与验收：
```powershell
python build_assets.py
```

### 脚本处理流程与可选参数
脚本会自动执行：预检输入 → 抠底与边缘去绿边（不误伤青绿眼睛）→ 保护线稿缩放到目标尺寸 → 转 **1-bit 黑白 + Bayer 4×4 棋盘格网点 + 局部粉/红/湖蓝点缀色** → 外围加 **1px 白色描边** → 铺纯绿 `#00FF00` 背景 → 派生白底黑四角 18×18 icon 与 10 张像素风状态图 → 校验全部 16 张输出并写入 `character/char_kei/`。

- `--style woh`（默认）：黑白网点 + 局部点缀色（粉/红/湖蓝）
- `--style bw`：纯 1-bit 黑白网点（原版《恐怖的世界》风格）
- `--style raw`：原彩平滑缩放（用于对比）
- `--no-outline`：关闭人物外围 1px 白色描边
