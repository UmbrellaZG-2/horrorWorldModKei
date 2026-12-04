# horrorWorldModKei

《恐怖的世界》（WORLD OF HORROR）的 **圭 / 莱万提亚（Kei / Levantia）** 角色 mod 工程。

仓库保留构建脚本、生成提示词、参考图、三组原始素材以及可直接使用的角色成品。现有参考角色模组也一并归档。

## 目录

```text
HorrorWorldMod/
├─ Kei_Levantia/
│  ├─ character/
│  │  ├─ character_kei.ito      # 角色定义
│  │  └─ char_kei/             # 16 张成品 PNG
│  ├─ _raw_gemini/             # 默认原图，以及可选的自定义面具图
│  ├─ _raw_gemini1/            # 第一组备选原图
│  ├─ _raw_gemini2/            # 第二组备选原图
│  ├─ _ref/                    # 日常与变身形态参考图
│  ├─ build_assets.py          # 图像处理、派生与验收脚本
│  ├─ requirements.txt         # Pillow 依赖
│  ├─ gen_prompts.md           # 图像生成提示词和流程
│  └─ assets_manifest.md       # 素材用途、尺寸与来源清单
└─ Elfdrinks_Ame/              # 保留的参考角色模组
```

## 使用现成角色

成品位于 `Kei_Levantia/character/`，包括 `character_kei.ito` 和 `char_kei/` 下的全部 PNG。使用或分发时，需要同时保留角色定义和图片目录，维持它们的相对位置。

成品可以直接使用，无需先安装 Python 或重新构建。通过游戏的角色模组加载方式安装后，检查角色选择、两套衣装和状态立绘的显示效果。

## 重新生成素材

建议使用 Python 3.10 或更新版本。在工程根目录打开 PowerShell：

```powershell
cd Kei_Levantia
python -m pip install -r requirements.txt
python build_assets.py
```

系统使用 `uv` 时，也可以运行：

```powershell
uv run --with "Pillow>=11,<13" python build_assets.py
```

构建会重新生成并覆盖 `character/char_kei/` 中对应的成品图片。仓库已保留现有成品；需要修改素材时再运行构建。

常用命令：

```powershell
# 只处理一张主体图
python build_assets.py --one portrait_a

# 使用第二组备选原图完成构建
python build_assets.py --input-dir _raw_gemini2

# 使用纯黑白风格
python build_assets.py --style bw

# 关闭人物外围白色描边
python build_assets.py --no-outline
```

- `--one` 可选：`portrait_a`、`portrait_b`、`back`、`home`、`chibi`。
- `--style woh` 为默认风格，使用黑白棋盘格网点和局部点缀色；`bw` 为纯黑白，`raw` 为原彩缩放。
- `--input-dir` 的默认值是 `_raw_gemini`；相对路径按脚本所在目录解析。
- 完整构建会读取输入目录中可选的 `ritual_mask.png`、`karukosa.png` 和 `crestfallen.png`，替换对应的程序派生面具。
- `--one portrait_a` 会同时重建图标和十张状态图，但不会执行完整构建中的自定义面具替换步骤。

## 发布到 Steam 创意工坊

从 Steam 启动游戏，在最初加载画面按住 `M`，进入游戏自带的 Mod Uploader。新建模组时选择 `CHARACTER`，主文件选择 `Kei_Levantia/character/character_kei.ito`，配套子目录选择 `Kei_Levantia/character/char_kei/`。

上传器会整理角色定义与依赖图片。填写作品标题，选择正方形封面和角色标签，再按向导上传。发布内容只需角色定义与成品素材；本仓库中的原图、脚本和提示词用于保存工程与后续制作。

更新已有创意工坊作品时，通过上传器的 `MY MODS` 选择已有条目继续上传。
